"""Bounded BODYSTRUCTURE hints, never downloadable part identifiers.

Unsupported or incomplete syntax yields unknown, not a false 'no attachments'.
"""
import re
from email.header import decode_header, make_header

MAX_BYTES = 256 * 1024
TOKEN = re.compile(rb'\s*(\(|\)|"(?:\\.|[^"\\])*"|[^\s()"]+)')


def _tree(data, start):
    count = 0

    def parse(pos, depth):
        nonlocal count
        count += 1
        if depth > 40 or count > 10000:
            raise ValueError
        m = TOKEN.match(data, pos)
        if not m:
            raise ValueError
        token, end = m.group(1), m.end()
        if token == b"(":
            result = []
            while True:
                close = TOKEN.match(data, end)
                if close and close.group(1) == b")":
                    return result, close.end()
                child, end = parse(end, depth + 1)
                result.append(child)
        if token == b")" or token.startswith(b"{"):
            raise ValueError
        if token.startswith(b'"'):
            return re.sub(rb'\\(.)', rb'\1', token[1:-1]).decode("utf-8", "replace"), end
        return (None if token.upper() == b"NIL" else token.decode("ascii")), end

    return parse(start, 0)


def _params(value):
    if value is None:
        return {}
    if not isinstance(value, list) or len(value) % 2:
        raise ValueError
    result = {}
    for key, item in zip(value[::2], value[1::2]):
        if not isinstance(key, str) or (item is not None and not isinstance(item, str)) or key.lower() in result:
            raise ValueError
        if item is not None:
            result[key.lower()] = item
    return result


def _disposition(value):
    if value is None:
        return "", {}
    if not isinstance(value, list) or len(value) < 2:
        raise ValueError
    return str(value[0]).lower(), _params(value[1])


def _name(value):
    try:
        value = str(make_header(decode_header(value)))
    except (ValueError, UnicodeError, LookupError):
        pass
    value = value.replace("\\", "/").rsplit("/", 1)[-1]
    return "".join(c for c in value if ord(c) >= 32 and ord(c) != 127).strip(" .")[:180]


def _hints_from_tree(tree):
    found = []

    def walk(node, depth=0):
        if not isinstance(node, list) or not node or depth > 30:
            raise ValueError
        if isinstance(node[0], list):
            n = 0
            while n < len(node) and isinstance(node[n], list):
                n += 1
            if n + 2 >= len(node):
                raise ValueError
            params = _params(node[n+1])
            disp, dp = _disposition(node[n+2])
            filename = _filename(dp, params)
            if filename or disp == "attachment":
                found.append((_name(filename or ""), "multipart/" + str(node[n]).lower()))
            else:
                for part in node[:n]:
                    walk(part, depth + 1)
            return
        if len(node) < 8 or not isinstance(node[0], str) or not isinstance(node[1], str):
            raise ValueError
        major, minor = node[0].lower(), node[1].lower()
        offset = 9 if major == "text" else 11 if (major, minor) == ("message", "rfc822") else 8
        if len(node) <= offset:
            raise ValueError
        params = _params(node[2])
        disp, dp = _disposition(node[offset])
        filename = _filename(dp, params)
        if filename or disp == "attachment" or major not in ("text", "multipart"):
            found.append((_name(filename or ""), major + "/" + minor))
    walk(tree)
    return found if len(found) <= 200 else None


def _filename(disposition, params):
    # Decode common RFC2231 single extended values and contiguous segments.
    # Gaps/ambiguous forms remain unknown rather than claiming no filename.
    from urllib.parse import unquote_to_bytes
    for values, name in ((disposition, "filename"), (params, "name")):
        extended = {k: v for k, v in values.items() if k.startswith(name + "*")}
        if not extended:
            if values.get(name):
                return values[name]
            continue
        if name + "*" in extended:
            if len(extended) != 1:
                raise ValueError
            charset, _language, payload = extended[name + "*"].split("'", 2)
            return unquote_to_bytes(payload).decode(charset or "utf-8")
        segments = {}
        for key, value in extended.items():
            match = re.fullmatch(re.escape(name) + r"\*(\d+)($|\*)", key)
            if not match or len(match.group(1)) > 2:
                raise ValueError
            idx = int(match.group(1))
            if idx in segments:
                raise ValueError
            segments[idx] = (value, bool(match.group(2)))
        if set(segments) != set(range(len(segments))):
            raise ValueError
        first, encoded = segments[0]
        if encoded:
            charset, _language, first = first.split("'", 2)
            parts = [unquote_to_bytes(first)]
            for idx in range(1, len(segments)):
                value, is_encoded = segments[idx]
                parts.append(unquote_to_bytes(value) if is_encoded else value.encode("ascii"))
            return b"".join(parts).decode(charset or "utf-8")
        if any(is_encoded for _, is_encoded in segments.values()):
            raise ValueError
        return "".join(segments[idx][0] for idx in range(len(segments)))
    return ""


def parse_hints(data):
    """Return list of (filename, MIME type), or None if indeterminate."""
    if not isinstance(data, bytes) or len(data) > MAX_BYTES:
        return None
    match = re.search(rb"\bBODYSTRUCTURE\s*(?=\()", data, re.I)
    if not match:
        return None
    try:
        tree, _end = _tree(data, match.end())
        return _hints_from_tree(tree)
    except (ValueError, IndexError, TypeError, UnicodeError, LookupError, RecursionError):
        return None


def fetch_hint(data):
    """Match only a top-level UID, never UID-shaped text inside MIME parameters."""
    if not isinstance(data, bytes) or len(data) > MAX_BYTES:
        return None
    prefix = re.match(rb"^\d+\s+\(\s*(?:UID\s+(\d+)\s+)?BODYSTRUCTURE\s*(?=\()", data, re.I)
    if not prefix:
        return None
    try:
        tree, end = _tree(data, prefix.end())
        if prefix.group(1):
            if not re.fullmatch(rb"\s*\)\s*", data[end:]):
                return None
            uid = int(prefix.group(1))
        else:
            trailing = re.fullmatch(rb"\s*UID\s+(\d+)\s*\)\s*", data[end:], re.I)
            uid = int(trailing.group(1)) if trailing else 0
        if not 0 < uid <= 4294967295:
            return None
        hints = _hints_from_tree(tree)
        return (uid, hints) if hints is not None else None
    except (ValueError, TypeError, IndexError, RecursionError, UnicodeError, LookupError):
        return None


def fetch_entries(data):
    """Reassemble imaplib FETCH literals as safe quoted syntax.

    Literal lengths are checked before joining. Unsupported/truncated entries
    remain unknown; one malformed entry does not invalidate later entries.
    """
    current = None
    invalid = False
    for item in data:
        if isinstance(item, tuple) and len(item) == 2:
            prefix, literal = item
        elif isinstance(item, bytes):
            prefix, literal = item, None
        else:
            continue
        if not isinstance(prefix, bytes):
            continue
        if re.match(rb"^\d+\s+\(", prefix):
            if current is not None and not invalid:
                yield bytes(current)
            current = bytearray()
            invalid = False
        if current is None or invalid:
            continue
        if literal is not None:
            marker = re.search(rb"\{(\d{1,9})\}$", prefix)
            if (not marker or not isinstance(literal, bytes) or int(marker.group(1)) != len(literal)
                    or len(literal) > MAX_BYTES or any(c in literal for c in (b"\r", b"\n", b"\0"))):
                invalid = True
                continue
            prefix = prefix[:marker.start()] + b'"' + literal.replace(b"\\", b"\\\\").replace(b'"', b'\\"') + b'"'
        if len(current) + len(prefix) + 1 > MAX_BYTES:
            invalid = True
            continue
        if current:
            current.extend(b" ")
        current.extend(prefix)
    if current is not None and not invalid:
        yield bytes(current)
