"""Small, standard-library-only read-only IMAP transport. No STORE/APPEND/EXPUNGE."""
import base64
import hashlib
import imaplib
import os
import re
import ssl
from contextlib import contextmanager
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

MAX_UID = 4294967295
MAX_HEADER_BYTES = 1024 * 1024
SECRET_RE = re.compile(r"^STEG_MAIL_SECRET_[A-Z0-9_]+$")
HEADER_FIELDS = "DATE FROM TO CC REPLY-TO SUBJECT MESSAGE-ID IN-REPLY-TO REFERENCES CONTENT-TYPE"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class MailError(Exception):
    """Fixed diagnostic strings only; never raw provider responses."""


def assert_allowed_db(dbname):
    if not dbname or os.environ.get("STEG_MAIL_ALLOWED_DB") != dbname:
        raise MailError("Mail disabled: STEG_MAIL_ALLOWED_DB does not match this database.")


def get_secret(dbname, name):
    assert_allowed_db(dbname)
    if not name or not SECRET_RE.fullmatch(name):
        raise MailError("Invalid secret variable name.")
    password = os.environ.get(name)
    if not password:
        raise MailError("IMAP secret is not configured in the environment.")
    return password


@contextmanager
def connect(dbname, host, port, security, login, secret_name=None, timeout=15, *, password=None):
    assert_allowed_db(dbname)
    if password is None:
        password = get_secret(dbname, secret_name)
    if not isinstance(password, str) or not password:
        raise MailError("IMAP password is not configured.")
    conn = None
    ctx = ssl.create_default_context()
    try:
        if security == "ssl":
            conn = imaplib.IMAP4_SSL(host, port, ssl_context=ctx, timeout=timeout)
        elif security == "starttls":
            conn = imaplib.IMAP4(host, port, timeout=timeout)
            conn.starttls(ssl_context=ctx)
        else:
            raise MailError("TLS is required.")
        conn.login(login, password)
        yield ReadOnlyIMAP(conn)
    except (OSError, imaplib.IMAP4.error, UnicodeError) as exc:
        raise MailError("IMAP network, TLS, authentication or protocol error.") from exc
    finally:
        if conn is not None:
            try:
                # LOGOUT, never CLOSE: CLOSE may expunge in a writable session.
                conn.logout()
            except (OSError, imaplib.IMAP4.error):
                pass


def _check(response):
    status, data = response
    if status != "OK":
        raise MailError("IMAP command was rejected by the server.")
    return data or []


def _unquote(value):
    if value.startswith(b'"') and value.endswith(b'"'):
        return re.sub(rb'\\(.)', rb'\1', value[1:-1])
    return value


def decode_name(raw):
    """IMAP modified UTF-7; tolerate UTF-8 servers without losing the wire name."""
    def decode_match(match):
        if not match.group(1):
            return "&"
        value = match.group(1).replace(b",", b"/")
        try:
            return base64.b64decode(value + b"=" * (-len(value) % 4), validate=True).decode("utf-16-be")
        except (ValueError, UnicodeError):
            return match.group(0).decode("ascii", "replace")
    chunks = re.split(rb"(&[A-Za-z0-9+,/]*-)", raw)
    return "".join(decode_match(re.match(rb"&([A-Za-z0-9+,/]*)-", chunk))
                   if re.fullmatch(rb"&[A-Za-z0-9+,/]*-", chunk)
                   else chunk.decode("utf-8", "replace") for chunk in chunks)


def wire_key(raw):
    return base64.b64encode(raw).decode("ascii")


def mailbox_arg(key):
    try:
        raw = base64.b64decode(key, validate=True)
    except (ValueError, TypeError):
        raise MailError("Unsupported IMAP folder name.") from None
    if not raw or any(c in raw for c in (b"\r", b"\n", b"\0")):
        raise MailError("Unsupported IMAP folder name.")
    return b'"' + raw.replace(b"\\", b"\\\\").replace(b'"', b'\\"') + b'"'


_LIST_RE = re.compile(rb'^\(([^)]*)\) (NIL|"(?:\\.|[^"])*") (.*)$', re.I)


def parse_list(data):
    folders = []
    for item in data:
        if item is None or item == b"":
            continue
        line, literal = item if isinstance(item, tuple) else (item, None)
        match = _LIST_RE.match(line)
        if not match:
            # Do not silently hide folders if a server returns an unknown format.
            raise MailError("Unsupported IMAP LIST response.")
        flags = {x.lower() for x in match.group(1).split()}
        raw = literal if literal is not None else _unquote(match.group(3))
        if not raw:
            continue
        if raw.upper() == b"INBOX":
            raw = b"INBOX"
        folders.append({
            "wire_key": wire_key(raw),
            "name": decode_name(raw),
            "delimiter": False if match.group(2).upper() == b"NIL" else _unquote(match.group(2)).decode("utf-8", "replace"),
            "selectable": b"\\noselect" not in flags and b"\\nonexistent" not in flags,
            "is_inbox": raw.upper() == b"INBOX",
            "is_sent": b"\\sent" in flags,
            "is_archive": b"\\archive" in flags, "is_trash": b"\\trash" in flags,
            "is_special": bool(flags & {b"\\sent", b"\\archive", b"\\trash", b"\\drafts", b"\\junk", b"\\all", b"\\flagged"}),
        })
    return folders


def _uid(meta):
    match = re.search(rb"\bUID\s+(\d{1,10})\b", meta, re.I)
    uid = int(match.group(1)) if match else 0
    return uid if 0 < uid <= MAX_UID else None


def _flags(meta):
    match = re.search(rb"\bFLAGS\s*\(([^)]*)\)", meta, re.I)
    if match is None:
        raise MailError("Missing IMAP flags.")
    flags = {flag.lower() for flag in match.group(1).split()}
    return {"is_seen": b"\\seen" in flags, "is_flagged": b"\\flagged" in flags,
            "is_deleted": b"\\deleted" in flags}


def fetch_literals(data):
    """Yield (metadata, literal), including metadata placed after the literal."""
    current = None
    for part in data:
        if isinstance(part, tuple):
            if current is not None:
                yield current
            current = part if len(part) == 2 and all(isinstance(item, bytes) for item in part) else None
        elif current is not None and isinstance(part, bytes):
            # A new non-literal FETCH entry starts with sequence number + "(".
            if re.match(rb"^\d+\s+\(", part):
                yield current
                current = None
            else:
                current = (current[0] + b" " + part, current[1])
    if current is not None:
        yield current


def _header_date(value, meta):
    if value:
        try:
            dt = parsedate_to_datetime(value)
            if dt is not None:
                return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt
        except (ValueError, TypeError, OverflowError):
            pass
    match = re.search(rb'INTERNALDATE\s+"([^"]+)"', meta, re.I)
    if match:
        try:
            dt = parsedate_to_datetime(match.group(1).decode("ascii"))
            return dt.astimezone(timezone.utc).replace(tzinfo=None)
        except (ValueError, TypeError, AttributeError, OverflowError):
            pass
    return None


def parse_headers(raw, meta):
    if len(raw) > MAX_HEADER_BYTES:
        raise MailError("Message header exceeds the safety limit.")
    msg = BytesParser(policy=policy.default).parsebytes(raw, headersonly=True)

    def header(name, limit=2000):
        try:
            value = str(msg.get(name, ""))
        except (ValueError, TypeError, UnicodeError, IndexError):
            # Malformed header must not break the entire mailbox.
            value = ""
        return " ".join(value.replace("\x00", "").split())[:limit]

    size = re.search(rb"\bRFC822\.SIZE\s+(\d+)\b", meta, re.I)
    if size is None:
        raise MailError("Missing IMAP message size.")
    return {
        "subject": header("Subject", 1000),
        "email_from": header("From"), "email_to": header("To"), "email_cc": header("Cc"),
        "reply_to": header("Reply-To"), "message_id_header": header("Message-ID"),
        "in_reply_to": header("In-Reply-To"), "references_header": header("References", 16000),
        "message_date": _header_date(header("Date"), meta),
        "size_bytes": int(size.group(1)),
        "header_sha256": hashlib.sha256(raw).hexdigest(),
    }


class _TextOnly(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "head", "template", "iframe", "object"}:
            self.hidden += 1
        if not self.hidden and tag in {"p", "br", "div", "li", "tr", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "head", "template", "iframe", "object"}:
            self.hidden = max(0, self.hidden - 1)
        if not self.hidden and tag in {"p", "div", "li", "tr"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def text_preview(raw, limit=120000):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    body = msg.get_body(preferencelist=("plain", "html"))
    if body is None:
        return "(No text body)"
    try:
        content = body.get_content()
    except (LookupError, UnicodeError, ValueError):
        content = (body.get_payload(decode=True) or b"").decode("utf-8", "replace")
    if not isinstance(content, str):
        return "(No text body)"
    if body.get_content_type() == "text/html":
        parser = _TextOnly()
        parser.feed(content)
        parser.close()
        content = "".join(parser.parts)
    content = content.replace("\x00", "")
    return content[:limit] + ("\n[Preview truncated]" if len(content) > limit else "")


class ReadOnlyIMAP:
    def __init__(self, conn):
        self.conn = conn
        self.uidnext = None

    def folders(self):
        return parse_list(_check(self.conn.list('""', '*')))

    def examine(self, key):
        _check(self.conn.select(mailbox_arg(key), readonly=True))
        _code, values = self.conn.response("UIDVALIDITY")
        try:
            value = int(values[-1])
            if not 0 < value <= 4294967295:
                raise ValueError
        except (ValueError, TypeError, IndexError):
            raise MailError("Missing or invalid UIDVALIDITY.") from None
        # UIDNEXT is optional. Only use a valid snapshot from this EXAMINE;
        # providers omitting it fall back to the original unbounded UID search.
        self.uidnext = None
        try:
            _code, values = self.conn.response("UIDNEXT")
            candidate = int(values[-1])
            if 0 < candidate <= MAX_UID:
                self.uidnext = candidate
        except (ValueError, TypeError, IndexError):
            pass
        return value

    def search(self, since=None):
        if since:
            date = f"{since.day:02d}-{MONTHS[since.month-1]}-{since.year}"
            data = _check(self.conn.uid("SEARCH", None, "SINCE", date))
        else:
            data = _check(self.conn.uid("SEARCH", None, "ALL"))
        return self._search_uids(data)

    def search_range(self, low, high=None, since=None):
        """Filter explicitly: IMAP n:* is a reversed range if n > highest UID."""
        if low > 4294967295 or (high is not None and low > high):
            return set()
        args = ["UID", "%d:%s" % (max(1, low), high if high is not None else "*")]
        if since:
            args += ["SINCE", f"{since.day:02d}-{MONTHS[since.month-1]}-{since.year}"]
        values = self._search_uids(_check(self.conn.uid("SEARCH", None, *args)))
        return {uid for uid in values if uid >= low and (high is None or uid <= high)}

    def search_exact(self, uids):
        if not uids:
            return set()
        requested = set(uids)
        seq = ",".join(map(str, sorted(requested)))
        return self._search_uids(_check(self.conn.uid("SEARCH", None, "UID", seq))) & requested

    @staticmethod
    def _search_uids(data):
        # A missing untagged SEARCH response is not proof of an empty folder.
        # RFC SEARCH with no matches contains an explicit empty byte response.
        if not data or not any(isinstance(chunk, bytes) for chunk in data):
            raise MailError("Missing IMAP SEARCH response.")
        try:
            values = {int(word) for chunk in data if chunk for word in chunk.split()}
        except (ValueError, TypeError):
            raise MailError("Invalid IMAP SEARCH response.") from None
        if any(not 0 < uid <= 4294967295 for uid in values):
            raise MailError("Invalid IMAP UID.")
        return values

    def search_text(self, query):
        if not isinstance(query, str) or not 2 <= len(query) <= 200 or any(ord(c) < 32 or ord(c) == 127 for c in query):
            raise MailError("Search text must be 2–200 printable characters.")
        # Literal (rather than interpolated command): quotes, Unicode and punctuation
        # are data. imaplib handles the literal continuation handshake.
        self.conn.literal = query.encode("utf-8")
        try:
            data = _check(self.conn.uid("SEARCH", "CHARSET", "UTF-8", "TEXT"))
        finally:
            self.conn.literal = None
        return self._search_uids(data)

    def headers(self, uids):
        if not uids:
            return {}
        requested = set(uids)
        seq = ",".join(str(uid) for uid in sorted(requested))
        data = _check(self.conn.uid("FETCH", seq,
                    f"(UID FLAGS INTERNALDATE RFC822.SIZE BODY.PEEK[HEADER.FIELDS ({HEADER_FIELDS})]<0.{MAX_HEADER_BYTES + 1}>)"))
        result = {}
        for meta, raw in fetch_literals(data):
            uid = _uid(meta)
            if uid in requested:
                try:
                    result[uid] = (parse_headers(raw, meta), _flags(meta))
                except (MailError, ValueError, UnicodeError, LookupError, TypeError, IndexError, RecursionError):
                    # Isolate a malformed/missing individual header. The caller
                    # durably tracks the UID for retry while later UIDs proceed.
                    continue
        return result

    def flags(self, uids):
        if not uids:
            return {}
        requested = set(uids)
        data = _check(self.conn.uid("FETCH", ",".join(map(str, sorted(requested))), "(UID FLAGS)"))
        result = {}
        for meta in data:
            if isinstance(meta, bytes):
                uid = _uid(meta)
                if uid in requested:
                    try:
                        result[uid] = _flags(meta)
                    except MailError:
                        continue
        return result

    def attachment_hints(self, uids):
        # Optional metadata only; no BODY fetch or Seen flag.
        from .bodystructure import fetch_entries, fetch_hint
        if not uids:
            return {}
        requested = set(uids)
        data = _check(self.conn.uid("FETCH", ",".join(map(str, sorted(requested))), "(UID BODYSTRUCTURE)"))
        result = {}
        for part in fetch_entries(data):
            parsed = fetch_hint(part)
            if parsed and parsed[0] in requested:
                result[parsed[0]] = parsed[1]
        return result

    def fetch_raw(self, uid, max_bytes, expected_size=None):
        data = _check(self.conn.uid("FETCH", str(uid), f"(UID BODY.PEEK[]<0.{max_bytes+1}>)"))
        for meta, raw in fetch_literals(data):
            if _uid(meta) == uid and re.search(rb"BODY\[\](?:<0>)?\s+\{", meta, re.I):
                if len(raw) > max_bytes:
                    raise MailError("Message exceeds the preview size limit.")
                if expected_size is not None and len(raw) != expected_size:
                    raise MailError("Incomplete or changed message: synchronize again.")
                return raw
        raise MailError("Message is no longer available in this folder.")

    def preview(self, uid, max_bytes):
        return text_preview(self.fetch_raw(uid, max_bytes))


def encode_name(name):
    """RFC 3501 modified UTF-7; new names never interpolate raw commands."""
    if not isinstance(name, str) or not name or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise MailError("Unsupported IMAP folder name.")
    parts, pending = [], []
    def flush():
        if pending:
            parts.append(b"&" + base64.b64encode("".join(pending).encode("utf-16-be")).rstrip(b"=").replace(b"/", b",") + b"-")
            pending.clear()
    for c in name:
        if 32 <= ord(c) <= 126:
            flush()
            parts.append(b"&-" if c == "&" else c.encode("ascii"))
        else:
            pending.append(c)
    flush()
    return b"".join(parts)
