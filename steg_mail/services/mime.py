"""Pure MIME utilities: render only inert HTML, index attachment metadata, never fetch URLs."""
import hashlib
import html
import re
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser

MAX_BODY_CHARS = 120000
_ALLOWED = frozenset("p br div span b strong i em u s blockquote pre code ul ol li table thead tbody tfoot tr th td h1 h2 h3 h4 h5 h6 hr".split())
_VOID = frozenset(("br", "hr"))
_BLOCK = frozenset("script style head template iframe object svg math noscript form button textarea select audio video canvas".split())
_MESSAGE_ID = re.compile(r"<[^<>\x00-\x20\x7f]+>")


class InertHTML(HTMLParser):
    """Allowlisted elements, ZERO attributes. No network resources or clickable links."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.stack, self.blocked = [], [], []

    def handle_starttag(self, tag, attrs):
        if tag in _BLOCK:
            self.blocked.append(tag)
            return
        if self.blocked:
            return
        if tag in _ALLOWED:
            self.parts.append(f"<{tag}>")
            if tag not in _VOID:
                self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag in _ALLOWED and not self.blocked:
            self.handle_starttag(tag, attrs)
            if tag not in _VOID:
                self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.blocked:
            if tag in self.blocked:
                while self.blocked:
                    if self.blocked.pop() == tag:
                        break
            return
        if tag in self.stack:
            while self.stack:
                closing = self.stack.pop()
                self.parts.append(f"</{closing}>")
                if closing == tag:
                    break

    def handle_data(self, data):
        if not self.blocked:
            self.parts.append(html.escape(data.replace("\x00", ""), quote=True))

    def result(self):
        return "".join(self.parts + [f"</{tag}>" for tag in reversed(self.stack)])


def inert_html(value):
    parser = InertHTML()
    parser.feed((value or "")[:MAX_BODY_CHARS])
    parser.close()
    return parser.result()


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"p", "br", "div", "li", "tr", "h1", "h2", "h3", "blockquote"}:
            self.parts.append("\n")
        elif tag in {"td", "th"}:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"p", "div", "li", "tr"}:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def extract_text(safe_html):
    parser = TextExtractor()
    parser.feed(safe_html)
    parser.close()
    return "".join(parser.parts)[:MAX_BODY_CHARS].strip()


def preview_snippet(value, limit=160):
    """Small stored list preview; avoid fetching the full body on every page."""
    return " ".join((value or "").strip()[:limit * 8].split())[:limit]


def thread_tokens(*values):
    # Reference headers, in-reply-to and own ID. No subject-only linkage.
    tokens = []
    for value in values:
        candidates = _MESSAGE_ID.findall(value or "")
        for candidate in candidates[:100]:
            if len(candidate) <= 512 and candidate not in tokens:
                tokens.append(candidate)
    return tokens[:300]


def safe_filename(value, default):
    name = str(value or default).replace("\\", "/").split("/")[-1]
    name = "".join(c for c in name if ord(c) >= 32 and ord(c) != 127).strip(" .")
    return (name[:180] or default)


def _body_content(part):
    if part is None:
        return ""
    try:
        value = part.get_content()
    except (LookupError, UnicodeError, ValueError):
        value = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
    return value.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n") if isinstance(value, str) else ""


def _bytes_for(part):
    if part.is_multipart():
        if part.get_content_type() == "message/rfc822":
            nested = part.get_payload()
            if isinstance(nested, list) and nested:
                return nested[0].as_bytes(policy=policy.SMTP)
        return part.as_bytes(policy=policy.SMTP)
    result = part.get_payload(decode=True)
    if result is None:
        value = part.get_payload()
        return value.encode("utf-8", "replace") if isinstance(value, str) else b""
    return result


def _attachment_parts(part, body_parts, path="1", depth=0):
    # Do not silently call deeply nested, incompletely inspected mail attachment-free.
    if depth > 30:
        raise ValueError("MIME nesting exceeds the safety limit.")
    if part in body_parts:
        return
    disposition = part.get_content_disposition()
    filename = part.get_filename()
    is_attachment = disposition == "attachment" or filename or (
        disposition == "inline" and part.get_content_maintype() not in ("text", "multipart")
    ) or part.get_content_type() == "message/rfc822" or (part.get("Content-ID") and part.get_content_maintype() == "image") or (
        not part.is_multipart() and part.get_content_maintype() not in ("text", "multipart")
    )
    if is_attachment:
        default = "attached-message.eml" if part.get_content_type() == "message/rfc822" else f"attachment-{path}.bin"
        yield part, {
            "part_key": path, "name": safe_filename(filename, default),
            "mimetype": part.get_content_type(), "inline": disposition == "inline",
        }
        return
    if part.is_multipart():
        for i, child in enumerate(part.iter_parts(), 1):
            yield from _attachment_parts(child, body_parts, f"{path}.{i}", depth + 1)


def _attachments(part, body_parts, include_data=True):
    for mime_part, metadata in _attachment_parts(part, body_parts):
        content = _bytes_for(mime_part)
        metadata["size_bytes"] = len(content)
        if include_data:
            metadata["data"] = content
        yield metadata


def extract_attachment(raw, part_key):
    """Decode only the selected MIME part, not every binary in the message."""
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    plain = msg.get_body(preferencelist=("plain",))
    rich = msg.get_body(preferencelist=("html",))
    for part, metadata in _attachment_parts(msg, [p for p in (plain, rich) if p is not None]):
        if metadata["part_key"] == part_key:
            return metadata["name"], _bytes_for(part)
    return None


def inspect_message(raw, include_data=True):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    plain = msg.get_body(preferencelist=("plain",))
    rich = msg.get_body(preferencelist=("html",))
    safe = inert_html(_body_content(rich)) if rich is not None else ""
    text = _body_content(plain)
    if not text and safe:
        text = extract_text(safe)
    return {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "text": text[:MAX_BODY_CHARS] + ("\n[Preview truncated]" if len(text) > MAX_BODY_CHARS else ""),
        "html": safe,
        "attachments": list(_attachments(msg, [p for p in (plain, rich) if p is not None], include_data=include_data)),
    }
