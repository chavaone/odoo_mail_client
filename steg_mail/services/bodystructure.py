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
    return {str(value[i]).lower(): str(value[i+1]) for i in range(0, len(value), 2)}


def _disposition(value):
    if value is None:
        return "", {}
    if not isinstance(value, list) or len(value) < 2:
        raise ValueError
    return str(value[0]).lower(), _params(value[1])


def _name(value):
    try:
        return str(make_header(decode_header(value))).replace("\x00", "")[:255]
    except (ValueError, UnicodeError, LookupError):
        return value.replace("\x00", "")[:255]


def parse_hints(data):
    """Return list of (filename, MIME type), or None if indeterminate."""
    if not isinstance(data, bytes) or len(data) > MAX_BYTES:
        return None
    match = re.search(rb"\bBODYSTRUCTURE\s*(?=\()", data, re.I)
    if not match:
        return None
    try:
        tree, _end = _tree(data, match.end())
        found = []

        def walk(node, depth=0):
            if not isinstance(node, list) or not node or depth > 30:
                raise ValueError
            if isinstance(node[0], list):
                n = 0
                while n < len(node) and isinstance(node[n], list):
                    n += 1
                if n + 2 >= len(node):  # extended disposition not supplied
                    raise ValueError
                params = _params(node[n+1])
                disp, dp = _disposition(node[n+2])
                filename = dp.get("filename") or params.get("name")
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
            filename = dp.get("filename") or params.get("name")
            if any(k.startswith(("filename*", "name*")) for k in (*dp, *params)):
                # RFC2231 continuation/charset requires a MIME parser; count still
                # unknown rather than incorrectly claiming the filename is absent.
                raise ValueError
            if filename or disp == "attachment" or major not in ("text", "multipart"):
                found.append((_name(filename or ""), major + "/" + minor))
        walk(tree)
        if len(found) > 200:
            return None
        return found
    except (ValueError, IndexError, TypeError, UnicodeError, RecursionError):
        return None

def fetch_hint(data):
    """Match only a top-level UID, never UID-shaped text inside MIME parameters."""
    if not isinstance(data, bytes) or len(data) > MAX_BYTES:
        return None
    prefix = re.match(rb"^\d+\s+\(\s*(?:UID\s+(\d+)\s+)?BODYSTRUCTURE\s*(?=\()", data, re.I)
    if not prefix:
        return None
    try:
        _tree_value, end = _tree(data, prefix.end())
        trailing = re.fullmatch(rb"\s*UID\s+(\d+)\s*\)\s*", data[end:], re.I) if not prefix.group(1) else None
        uid = int(prefix.group(1) or (trailing.group(1) if trailing else b"0"))
        if not 0 < uid <= 4294967295:
            return None
        hints = parse_hints(data)
        return (uid, hints) if hints is not None else None
    except (ValueError, TypeError, RecursionError, UnicodeError):
        return None
