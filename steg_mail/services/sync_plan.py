"""Pure, bounded planning for independent UID scans and persistent fetch gaps."""
from collections import deque

MAX_UID = 4294967295
MAX_RETRIES = 2000
# Weighted round robin: new mail takes priority without starving old mail or gaps.
LANES = ("recent", "recent", "recent", "history", "retry")


def retry_queue(value):
    """Normalize legacy/corrupt JSON without accepting bools or invalid UIDs."""
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(uid for uid in value
                              if type(uid) is int and 0 < uid <= MAX_UID))[:MAX_RETRIES]


def scan_end(cursor, upper, batch):
    """Bound SEARCH responses by UID span while allowing sparse ranges."""
    if upper is None:
        return None
    return min(MAX_UID, upper, cursor + max(5000, batch * 20))


def allocate(recent, history, retries, batch, turn=0):
    """Choose sorted scan prefixes and FIFO retries, at most batch items."""
    reserved = set(retries)
    queues = {
        "recent": deque(sorted(set(recent) - reserved)),
        "history": deque(sorted(set(history) - reserved)),
        "retry": deque(retries),
    }
    chosen = {key: [] for key in queues}
    position = turn % len(LANES)
    remaining = max(0, batch)
    while remaining and any(queues.values()):
        lane = LANES[position]
        position = (position + 1) % len(LANES)
        if queues[lane]:
            chosen[lane].append(queues[lane].popleft())
            remaining -= 1
    return chosen, position


def advance(cursor, candidates, chosen, resolved, gaps, end=None):
    """Advance only past indexed UIDs or UIDs retained in the durable gap list.

    An empty complete SEARCH window is safe to advance through: UIDs cannot
    be allocated retroactively within a generation. If the bounded gap queue
    is full we stop at the first untracked missing UID.
    """
    tracked = set(gaps)
    for uid in chosen:
        if uid not in resolved and uid not in tracked:
            if len(gaps) >= MAX_RETRIES:
                break
            gaps.append(uid)
            tracked.add(uid)
        cursor = max(cursor, uid)
    if end is not None and all(uid <= cursor for uid in candidates):
        cursor = max(cursor, end)
    return cursor


def rotate_retries(retries, attempted, complete):
    """Failed retries go to the tail; confirmed absent/indexed UIDs leave."""
    attempted = set(attempted)
    complete = set(complete)
    return [uid for uid in retries if uid not in attempted and uid not in complete] + [
        uid for uid in retries if uid in attempted and uid not in complete]
