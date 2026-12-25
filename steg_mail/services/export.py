"""Bounded attachment preview classification and privacy checks for EML exports."""
from email import policy
from email.parser import BytesHeaderParser
import re

PREVIEW_LIMIT = 12 * 1024 * 1024
TEXT_LIMIT = 512 * 1024
PREVIEW_TYPES = {"application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp",
                 "text/plain", "text/csv", "application/csv"}


def preview_kind(mimetype, data):
    if mimetype not in PREVIEW_TYPES or not data or len(data) > PREVIEW_LIMIT:
        return None
    if mimetype == "application/pdf":
        return "pdf" if re.match(rb"%PDF-[12]\.\d", data[:8]) else None
    if mimetype == "image/png":
        return "image/png" if data.startswith(b"\x89PNG\r\n\x1a\n") else None
    if mimetype == "image/jpeg":
        return "image/jpeg" if data.startswith(b"\xff\xd8\xff") else None
    if mimetype == "image/gif":
        return "image/gif" if data.startswith((b"GIF87a", b"GIF89a")) else None
    if mimetype == "image/webp":
        return "image/webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else None
    return "text/plain" if len(data) <= TEXT_LIMIT and b"\0" not in data else None


def eml_exportable(raw):
    """Preserve exact bytes, never expose original Bcc/Resent-Bcc headers.

    Fail closed on missing header boundary or oversized/malformed header.
    """
    if not isinstance(raw, bytes):
        return False
    boundary = re.search(rb"\r?\n\r?\n", raw[:1024 * 1024])
    if not boundary:
        return False
    header = raw[:boundary.end()]
    try:
        # A raw field-name guard protects against parser recovery oddities.
        if re.search(rb"(?im)^[ \t]*(?:resent-)?bcc[ \t]*:", header):
            return False
        msg = BytesHeaderParser(policy=policy.default).parsebytes(header)
        return not msg.defects and "bcc" not in msg and "resent-bcc" not in msg
    except (ValueError, TypeError, UnicodeError, IndexError, RecursionError):
        return False
