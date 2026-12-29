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
            "content_id": content_id(part.get("Content-ID")),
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
        "list_id": str(msg.get("List-Id") or "")[:1000],
        "list_unsubscribe": str(msg.get("List-Unsubscribe") or "")[:4000],
        "text": text[:MAX_BODY_CHARS] + ("\n[Preview truncated]" if len(text) > MAX_BODY_CHARS else ""),
        "html": safe,
        "reader_html": reader_html(_body_content(rich)) if rich is not None else "",
        "attachments": list(_attachments(msg, [p for p in (plain, rich) if p is not None], include_data=include_data)),
    }

# Reader HTML is a separate allowlist from the inert representation used for
# quotations/native records. No original src, CSS URL, class, ID or event is kept.
from urllib.parse import urlsplit, unquote

_DISPLAY_TAGS = _ALLOWED | {"a", "img", "font", "center", "strike", "del", "sub", "sup"}
_DISPLAY_VOID = _VOID | {"img"}
_RASTER = {"image/png", "image/jpeg", "image/gif", "image/webp"}
_STYLE_ENUM = {"font-weight": {"normal", "bold", "400", "500", "600", "700"},
               "font-style": {"normal", "italic"}, "text-align": {"left", "right", "center", "justify"},
               "text-decoration": {"none", "underline", "line-through"},
               "vertical-align": {"top", "middle", "bottom"}, "border-collapse": {"collapse", "separate"}}
_COLOR = re.compile(r"(?:#[0-9a-f]{3}(?:[0-9a-f]{3})?|(?:black|white|red|blue|green|gray|grey|navy|silver|maroon|transparent))$", re.I)
_LENGTH = re.compile(r"(?:0|[0-9]{1,3}(?:\.[0-9]{1,2})?(?:px|pt|em|rem|%))$")


def safe_url(value, image=False):
    if not isinstance(value, str) or not value or len(value) > 2048 or any(ord(c) < 33 or ord(c) == 127 for c in value) or "\\" in value:
        return ""
    try:
        parts = urlsplit(value)
        if parts.scheme.lower() in (("https",) if image else ("https", "http")) and parts.hostname and not parts.username and not parts.password:
            return value
        if not image and parts.scheme.lower() == "mailto" and "@" in parts.path and not parts.query and not parts.fragment:
            return value
    except ValueError:
        pass
    return ""


def content_id(value):
    value = unquote(str(value or "").strip().strip("<>"))
    return value if 0 < len(value) <= 512 and all(32 < ord(c) < 127 and c not in '<>"\\' for c in value) else ""


class ReaderHTML(InertHTML):
    def __init__(self, cid_urls=None):
        super().__init__()
        self.cid_urls = cid_urls or {}

    def handle_starttag(self, tag, attrs):
        if tag in _BLOCK:
            self.blocked.append(tag)
            return
        if self.blocked or tag not in _DISPLAY_TAGS:
            return
        attrs = dict(attrs)
        safe = {}
        if tag == "a":
            href = safe_url(attrs.get("href"))
            if href:
                safe.update(href=href, target="_blank", rel="noopener noreferrer")
        if tag == "img":
            source = attrs.get("src") or ""
            cid = content_id(source[4:] if source.lower().startswith("cid:") else attrs.get("data-steg-cid"))
            remote = safe_url(source or attrs.get("data-steg-remote"), image=True)
            if cid:
                safe["data-steg-cid"] = cid
                if cid in self.cid_urls:
                    safe["src"] = self.cid_urls[cid]
            elif remote:
                safe["data-steg-remote"] = remote
            else:
                return
            safe.update(alt=(attrs.get("alt") or "Image")[:200], loading="lazy", referrerpolicy="no-referrer")
        if tag in {"td", "th"}:
            for name in ("colspan", "rowspan"):
                val = attrs.get(name) or ""
                if val.isascii() and val.isdigit() and len(val) <= 2 and 1 <= int(val) <= 20:
                    safe[name] = val
        style = {}
        for pair in (attrs.get("style") or "").split(";")[:30]:
            if ":" not in pair:
                continue
            key, val = (s.strip().lower() for s in pair.split(":", 1))
            if val in _STYLE_ENUM.get(key, set()) or (key in ("color", "background-color", "border-color") and _COLOR.fullmatch(val)):
                style[key] = val
            elif key in ("font-size", "width", "max-width", "padding", "margin", "border-width") and _LENGTH.fullmatch(val):
                style[key] = val
        if attrs.get("align") in _STYLE_ENUM["text-align"]:
            style["text-align"] = attrs["align"]
        if tag == "font" and _COLOR.fullmatch(attrs.get("color") or ""):
            style["color"] = attrs["color"]
        if tag in ("td", "th", "table", "img") and _LENGTH.fullmatch(attrs.get("width") or ""):
            style["width"] = attrs["width"]
        if style:
            safe["style"] = "; ".join(f"{key}: {value}" for key, value in style.items())
        extra = "".join(f' {name}="{html.escape(value, quote=True)}"' for name, value in safe.items())
        self.parts.append(f"<{tag}{extra}>")
        if tag not in _DISPLAY_VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag not in _BLOCK:
            self.handle_starttag(tag, attrs)
            if tag not in _DISPLAY_VOID:
                self.handle_endtag(tag)


def reader_html(value, cid_urls=None):
    parser = ReaderHTML(cid_urls)
    parser.feed((value or "")[:MAX_BODY_CHARS])
    parser.close()
    return parser.result()


def visible_headers(raw):
    """Technical header view without Bcc or Resent-Bcc, as with EML privacy policy."""
    msg = BytesParser(policy=policy.default).parsebytes(raw, headersonly=True)
    return "\n".join(f"{name}: {str(value)}" for name, value in msg.items()
                     if name.lower() not in ("bcc", "resent-bcc"))[:MAX_BODY_CHARS]


def unsubscribe_link(value):
    """Offer only a validated user-initiated URL; never perform one-click POST."""
    links = re.findall(r"<([^<>]+)>", (value or "")[:4000])
    return next((url for url in map(safe_url, links) if url and url.startswith("https://")),
                next((url for url in map(safe_url, links) if url and url.startswith("mailto:")), ""))
