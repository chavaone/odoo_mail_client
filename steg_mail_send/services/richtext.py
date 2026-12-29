"""Outbound email HTML allowlist; no scripts, embedded resources or arbitrary CSS."""
import html
import base64
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

MAX_HTML = 240000
ALLOWED = frozenset("p br div span b strong i em u s strike del sub sup blockquote pre code ul ol li table thead tbody tfoot tr th td h1 h2 h3 h4 h5 h6 hr a img".split())
VOID = {"br", "hr", "img"}
BLOCK = {"script", "style", "head", "template", "iframe", "object", "svg", "math", "noscript", "form", "button", "textarea", "select", "audio", "video", "canvas"}
STYLE = {
    "font-weight": {"bold", "normal", "400", "600", "700"},
    "font-style": {"italic", "normal"},
    "text-decoration": {"underline", "line-through", "none", "underline line-through"},
    "text-align": {"left", "right", "center", "justify"},
    "vertical-align": {"top", "middle", "bottom"},
}
_COLOR = re.compile(r"#[a-fA-F0-9]{3}(?:[a-fA-F0-9]{3})?$")


def safe_href(value):
    if not isinstance(value, str) or not value or len(value) > 2048 or any(ord(c) < 33 or ord(c) == 127 for c in value) or "\\" in value or "{" in value or "}" in value:
        return False
    try:
        parts = urlsplit(value)
        if parts.scheme.lower() in ("https", "http") and parts.hostname and not parts.username and not parts.password:
            return value
        if parts.scheme.lower() == "mailto" and parts.path and "@" in parts.path and not parts.query and not parts.fragment:
            return value
    except ValueError:
        pass
    return False


class SafeHTML(HTMLParser):
    def __init__(self, signature_images=False):
        super().__init__(convert_charrefs=True)
        self.parts, self.stack, self.blocked = [], [], []
        self.signature_images = signature_images

    def handle_starttag(self, tag, attrs):
        if tag in BLOCK:
            self.blocked.append(tag)
            return
        if self.blocked or tag not in ALLOWED:
            return
        attrs = dict(attrs)
        safe = []
        if tag == "a":
            href = safe_href(attrs.get("href"))
            if href:
                safe.append(("href", href))
                safe.append(("rel", "noopener noreferrer"))
        if tag == "img":
            source = attrs.get("src") or ""
            if not re.fullmatch(r"cid:steg-[a-f0-9]{32}@inline", source) and not (self.signature_images and signature_image(source)):
                return
            safe.extend([("src", source), ("alt", (attrs.get("alt") or "Image")[:200])])
        if tag in ("td", "th"):
            for name in ("colspan", "rowspan"):
                val = attrs.get(name) or ""
                if val.isascii() and val.isdigit() and len(val) <= 2 and 1 <= int(val) <= 20:
                    safe.append((name, val))
        if tag == "ol":
            val = attrs.get("start") or ""
            if len(val) <= 4 and val.isascii() and val.isdigit() and int(val) > 0:
                safe.append(("start", val))
        style = []
        for pair in (attrs.get("style") or "").split(";")[:30]:
            if ":" not in pair:
                continue
            key, val = (s.strip().lower() for s in pair.split(":", 1))
            if val in STYLE.get(key, set()) or (key in ("color", "background-color") and _COLOR.fullmatch(val)):
                style.append(f"{key}: {val}")
        if style:
            safe.append(("style", "; ".join(style)))
        extra = "".join(f' {name}="{html.escape(value, quote=True)}"' for name, value in safe)
        self.parts.append(f"<{tag}{extra}>")
        if tag not in VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag in BLOCK:
            return
        self.handle_starttag(tag, attrs)
        if tag in ALLOWED and tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.blocked:
            if tag in self.blocked:
                while self.blocked.pop() != tag:
                    pass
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


def sanitize(value, signature_images=False):
    if not isinstance(value, str) or len(value) > MAX_HTML or "\x00" in value:
        raise ValueError("Invalid or oversized HTML body.")
    parser = SafeHTML(signature_images)
    parser.feed(value)
    parser.close()
    result = parser.result()
    if len(result) > MAX_HTML:
        raise ValueError("Sanitized HTML body is too large.")
    return result


def signature_image(source):
    # Small, verified raster only. No external URL, SVG, or active data MIME.
    from io import BytesIO
    from PIL import Image
    match = re.fullmatch(r"data:(image/png|image/jpeg);base64,([A-Za-z0-9+/=]+)", source or "")
    if not match or len(match[2]) > 12000:
        return None
    try:
        raw = base64.b64decode(match[2], validate=True)
        with Image.open(BytesIO(raw)) as image:
            if image.format != ("PNG" if match[1]=="image/png" else "JPEG") or image.width*image.height>1000000:
                return None
            image.verify()
        return match[1], raw
    except (ValueError, OSError, SyntaxError, RuntimeError, Image.DecompressionBombError):
        return None


def sanitize_signature(value):
    return sanitize(value, signature_images=True)


def plain_to_html(value):
    return "<p>" + html.escape(value or "").replace("\r\n", "\n").replace("\n", "<br/>") + "</p>"


class Plain(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag in ("p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "blockquote", "hr"):
            self.parts.append("\n")
        if tag == "li":
            self.parts.append("• ")
        if tag == "img":
            self.parts.append(" [" + (dict(attrs).get("alt") or "Image")[:200] + "]")
        if tag in ("td", "th"):
            self.parts.append(" ")
        if tag == "a":
            self.links.append(dict(attrs).get("href"))

    def handle_endtag(self, tag):
        if tag in ("p", "div", "li", "tr", "blockquote"):
            self.parts.append("\n")
        if tag == "a" and self.links:
            href = self.links.pop()
            if href:
                self.parts.append(" [" + href + "]")

    def handle_data(self, data):
        self.parts.append(data)


def to_plain(value):
    parser = Plain()
    parser.feed(value)
    parser.close()
    return "".join(parser.parts).strip()
