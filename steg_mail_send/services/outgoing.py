"""Outbound MIME construction and conservative SMTP delivery; no credentials persisted."""
import base64
import hashlib
import re
import smtplib
import ssl
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from email.headerregistry import HeaderRegistry
from email.utils import format_datetime, make_msgid

from . import richtext

MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024
MAX_BODY = 120000
HEADER_REGISTRY = HeaderRegistry()
ADDRESS = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+$")


class ComposeError(ValueError):
    pass


def addresses(value, required=False):
    if not isinstance(value, str) or len(value) > 4000 or any(c in value for c in "\r\n\x00"):
        raise ComposeError("Invalid address list.")
    # HeaderRegistry exposes parse defects instead of silently dropping a
    # malformed address or interpreting it as an unintended recipient.
    try:
        header = HEADER_REGISTRY("To", value) if value.strip() else None
        if header is not None and (header.defects or any(group.display_name is not None for group in header.groups)):
            raise ValueError
        parsed = [address.addr_spec for address in header.addresses] if header is not None else []
        if value.strip() and not parsed:
            raise ValueError
    except (ValueError, TypeError, IndexError, AttributeError, UnicodeError, RecursionError):
        raise ComposeError("Invalid recipient address list.") from None
    result, seen = [], set()
    for addr in parsed:
        if not ADDRESS.fullmatch(addr) or len(addr) > 254:
            raise ComposeError("Invalid recipient address.")
        local, domain = addr.rsplit("@", 1)
        if (len(local) > 64 or len(domain) > 253 or local.startswith(".") or local.endswith(".") or ".." in local
                or any(not part or len(part) > 63 or part.startswith("-") or part.endswith("-") for part in domain.split("."))):
            raise ComposeError("Invalid recipient address.")
        addr = local + "@" + domain.lower()
        key = addr.casefold()
        if key not in seen:
            result.append(addr)
            seen.add(key)
    if required and not result:
        raise ComposeError("Enter at least one recipient.")
    if len(result) > 50:
        raise ComposeError("Too many recipients (maximum 50).")
    return result


def normalized(data, require_recipient=False, max_attachment_bytes=MAX_ATTACHMENT_BYTES):
    if not isinstance(data, dict):
        raise ComposeError("Invalid draft.")
    def string(key, limit):
        value = data.get(key, "")
        if not isinstance(value, str) or len(value) > limit or "\x00" in value:
            raise ComposeError("Invalid or oversized draft field.")
        return value
    to, cc, bcc = [addresses(string(k, 4000)) for k in ("to", "cc", "bcc")]
    if require_recipient and not (to or cc or bcc):
        raise ComposeError("Enter at least one recipient.")
    if require_recipient and len({a.casefold() for a in to + cc + bcc}) != len(to + cc + bcc):
        raise ComposeError("Remove duplicate addresses across To, Cc and Bcc.")
    if len({a.casefold() for a in to + cc + bcc}) > 50:
        raise ComposeError("Too many recipients (maximum 50).")
    subject = string("subject", 500)
    if "\r" in subject or "\n" in subject:
        raise ComposeError("Invalid subject.")
    body = string("body", MAX_BODY)
    body_html = ""
    if data.get("body_html") not in (None, ""):
        try:
            body_html = richtext.sanitize(data["body_html"])
        except (ValueError, TypeError) as exc:
            raise ComposeError(str(exc)) from None
        body = richtext.to_plain(body_html)
        if len(body) > MAX_BODY:
            raise ComposeError("Plain alternative is too large.")
    # The chosen signature is a private draft snapshot, not a live reference.
    signature_id = data.get("signature_id", 0)
    if type(signature_id) is not int or signature_id < 0:
        raise ComposeError("Invalid signature selection.")
    signature = data.get("signature_html", "")
    if not isinstance(signature, str) or len(signature) > 16000:
        raise ComposeError("Invalid or oversized signature.")
    try:
        signature = richtext.sanitize_signature(signature) if signature else ""
    except (ValueError, TypeError) as exc:
        raise ComposeError(str(exc)) from None
    if len(signature) > 16000 or len(body) + len(richtext.to_plain(signature)) + (2 if signature else 0) > MAX_BODY:
        raise ComposeError("Message with signature is too large.")
    attachments, size = [], 0
    if type(max_attachment_bytes) is not int or not 1 <= max_attachment_bytes <= 20 * 1024 * 1024:
        raise ComposeError("Invalid attachment limit.")
    files = data.get("attachments", [])
    if not isinstance(files, list) or len(files) > 10:
        raise ComposeError("At most 10 attachments are allowed.")
    for item in files:
        if not isinstance(item, dict):
            raise ComposeError("Invalid attachment.")
        name, encoded = item.get("name"), item.get("data")
        if not isinstance(name, str) or not name.strip() or len(name) > 180 or any(c in name for c in "\r\n\x00/\\"):
            raise ComposeError("Invalid attachment name.")
        if not isinstance(encoded, str) or len(encoded) > max_attachment_bytes * 4 // 3 + 8:
            raise ComposeError("Attachment is too large.")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError):
            raise ComposeError("Invalid attachment data.") from None
        size += len(raw)
        if size > max_attachment_bytes:
            raise ComposeError("Total attachments exceed the configured mailbox limit.")
        attachment = {"name": name, "data": base64.b64encode(raw).decode("ascii")}
        cid = item.get("cid")
        if cid:
            if not isinstance(cid, str) or not re.fullmatch(r"steg-[a-f0-9]{32}@inline", cid) or any(f.get("cid") == cid for f in attachments):
                raise ComposeError("Invalid or duplicate inline image ID.")
            # Raster only; the Odoo runtime verifies and re-encodes images
            # before saving. Never permit SVG or arbitrary inline MIME.
            kind = item.get("mimetype")
            if kind not in ("image/png", "image/jpeg", "image/gif", "image/webp"):
                raise ComposeError("Unsupported inline image format.")
            attachment.update(cid=cid, mimetype=kind)
        attachments.append(attachment)
    signature_sources = set(re.findall(r'src="(data:image/(?:png|jpeg);base64,[A-Za-z0-9+/=]+)"', signature))
    signature_bytes = sum(len(richtext.signature_image(src)[1]) for src in signature_sources)
    if size + signature_bytes > max_attachment_bytes or len(attachments)+len(signature_sources)>10:
        raise ComposeError("Total attachments and signature images exceed the mailbox limit.")
    referenced = set(re.findall(r'src="cid:(steg-[a-f0-9]{32}@inline)"', body_html + signature))
    available = {item["cid"] for item in attachments if item.get("cid")}
    if not referenced <= available:
        raise ComposeError("An inline image is missing. Remove or insert it again.")
    return {"to": ", ".join(to), "cc": ", ".join(cc), "bcc": ", ".join(bcc),
            "subject": subject, "body": body, "body_html": body_html, "attachments": attachments,
            "signature_id": signature_id, "signature_html": signature}


def build(sender, data, message_id=None, references=(), in_reply_to=None, send_date=None):
    return _build_normalized(sender, normalized(data, require_recipient=True), message_id, references, in_reply_to, send_date)


def combined_body(data, signature_images=False):
    """Serialize a signature snapshot once, for both SMTP and chatter."""
    body, body_html = data.get("body", ""), data.get("body_html", "")
    signature = data.get("signature_html", "")
    if signature and not signature_images:
        signature = richtext.sanitize(signature)
    if signature:
        body += "\n\n" + richtext.to_plain(signature)
        body_html = (body_html or richtext.plain_to_html(data["body"])) + "<p><br/></p>" + signature
        if len(body_html) > richtext.MAX_HTML:
            raise ComposeError("HTML with signature is too large.")
    return body, body_html


def _build_normalized(sender, data, message_id=None, references=(), in_reply_to=None, send_date=None):
    """Internal: only accept data just returned by normalized(require_recipient=True)."""
    source = addresses(sender, required=True)
    if len(source) != 1:
        raise ComposeError("The mailbox must have one sender address.")
    msg = EmailMessage(policy=policy.SMTP)
    msg["From"] = source[0]
    if data["to"]:
        msg["To"] = data["to"]
    elif not data["cc"]:
        msg["To"] = "undisclosed-recipients:;"
    if data["cc"]:
        msg["Cc"] = data["cc"]
    msg["Subject"] = data["subject"]
    msg["Date"] = format_datetime(send_date or datetime.now(timezone.utc))
    msg["Message-ID"] = message_id or make_msgid(domain=source[0].split("@")[1])
    safe_ids = re.compile(r"^<[^<>\x00-\x20\x7f]+>$")
    ids = [r for r in references if isinstance(r, str) and len(r) <= 512 and safe_ids.fullmatch(r)][-30:]
    if ids:
        msg["References"] = " ".join(ids)
    if in_reply_to and safe_ids.fullmatch(in_reply_to) and len(in_reply_to) <= 512:
        msg["In-Reply-To"] = in_reply_to
    body, body_html = combined_body(data, signature_images=True)
    inline_files = []
    def embed_signature_image(match):
        source=match[1]
        kind, raw = richtext.signature_image(source)
        cid="steg-"+hashlib.sha256(raw).hexdigest()[:32]+"@inline"
        if not any(f["cid"]==cid for f in inline_files):
            existing=next((f for f in data["attachments"] if f.get("cid")==cid),None)
            if existing and (existing["data"]!=base64.b64encode(raw).decode("ascii") or existing["mimetype"]!=kind):
                raise ComposeError("Inline image ID conflict.")
            if not existing:
                inline_files.append({"cid":cid,"mimetype":kind,"name":"signature."+("png" if kind=="image/png" else "jpg"),"data":base64.b64encode(raw).decode("ascii")})
        return 'src="cid:'+cid+'"'
    body_html = re.sub(r'src="(data:image/(?:png|jpeg);base64,[A-Za-z0-9+/=]+)"',embed_signature_image,body_html)
    msg.set_content(body)
    if body_html:
        msg.add_alternative(body_html, subtype="html")
    for item in data["attachments"] + inline_files:
        if item.get("cid") and body_html and ("cid:" + item["cid"]) in body_html:
            # Attach to the HTML alternative, not to the outer mixed message.
            html_part = msg.get_body(preferencelist=("html",))
            # get_body finds the HTML root inside an existing related container.
            container = next((p for p in msg.walk() if p.get_content_type()=="multipart/related" and p.get_payload(0) is html_part), None)
            target = container or html_part
            target.add_related(base64.b64decode(item["data"]), maintype="image", subtype=item["mimetype"].split("/")[1],
                               cid="<"+item["cid"]+">", filename=item["name"], disposition="inline")
        else:
            msg.add_attachment(base64.b64decode(item["data"]), maintype="application", subtype="octet-stream",
                               filename=item["name"])
    recipients = list(dict.fromkeys(addresses(data["to"]) + addresses(data["cc"]) + addresses(data["bcc"])))
    return msg.as_bytes(), source[0], recipients


def deliver(host, port, security, login, password, sender, recipients, raw, timeout=20):
    """Return sent/partial/failed/uncertain. Never retry a possible DATA acceptance."""
    conn = None
    data_started = False
    try:
        ctx = ssl.create_default_context()
        if security == "ssl":
            conn = smtplib.SMTP_SSL(host, port, timeout=timeout, context=ctx)
        elif security == "starttls":
            conn = smtplib.SMTP(host, port, timeout=timeout)
            conn.ehlo()
            conn.starttls(context=ctx)
            conn.ehlo()
        else:
            return "failed", "TLS is required."
        conn.login(login, password)
        data_started = True
        refused = conn.sendmail(sender, recipients, raw)
        return ("partial", "Some recipients were refused. Do not retry everyone.") if refused else ("sent", "")
    except smtplib.SMTPRecipientsRefused:
        return "failed", "All recipients were refused."
    except (smtplib.SMTPDataError, smtplib.SMTPSenderRefused):
        return "failed", "SMTP rejected the message."
    except (OSError, smtplib.SMTPException, UnicodeError):
        return ("uncertain", "SMTP delivery uncertain. Verify before sending again.") if data_started else (
            "failed", "SMTP connection, TLS or authentication failed.")
    finally:
        if conn:
            try:
                conn.quit()
            except (OSError, smtplib.SMTPException):
                pass


def probe(host, port, security, login, password, timeout=15):
    """Authenticate without sending an SMTP envelope or DATA."""
    conn = None
    try:
        ctx = ssl.create_default_context()
        if security == "ssl":
            conn = smtplib.SMTP_SSL(host, port, timeout=timeout, context=ctx)
        elif security == "starttls":
            conn = smtplib.SMTP(host, port, timeout=timeout)
            conn.ehlo()
            conn.starttls(context=ctx)
            conn.ehlo()
        else:
            return False
        conn.login(login, password)
        return True
    except (OSError, smtplib.SMTPException, UnicodeError):
        return False
    finally:
        if conn:
            try:
                conn.quit()
            except (OSError, smtplib.SMTPException):
                pass
