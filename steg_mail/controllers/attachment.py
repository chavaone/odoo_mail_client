from urllib.parse import quote
from PIL import Image

from odoo import http, _
from odoo.exceptions import AccessError, UserError
from odoo.http import request


class MailAttachmentController(http.Controller):
    @http.route("/steg_mail/attachment/<int:attachment_id>", type="http", auth="user", methods=["GET"])
    def download(self, attachment_id):
        # No sudo, attachment ID is untrusted. Do not reveal existence to unauthorized users.
        attachment = request.env["steg.mail.attachment"].browse(attachment_id).exists()
        if not attachment or not attachment.has_access("read"):
            return request.not_found()
        try:
            name, data = attachment._download()
        except AccessError:
            return request.not_found()
        except UserError:
            return request.make_response(
                _("Attachment unavailable. Synchronize the mailbox or retry later."),
                headers=[("Content-Type", "text/plain; charset=utf-8"), ("Cache-Control", "no-store")],
                status=409,
            )
        # Never render an attachment inline, including HTML, SVG or PDF.
        return request.make_response(data, headers=[
            ("Content-Type", "application/octet-stream"),
            ("Content-Disposition", "attachment; filename=\"attachment.bin\"; filename*=UTF-8''" + quote(name, safe="")),
            ("X-Content-Type-Options", "nosniff"), ("Cache-Control", "private, no-store"),
            ("Content-Security-Policy", "default-src 'none'; sandbox"),
        ])

    @http.route("/steg_mail/preview/<int:attachment_id>", type="http", auth="user", methods=["GET"])
    def preview(self, attachment_id):
        """Return verified bytes only to the client preview dialog, never inline HTML."""
        from ..services.export import preview_kind, PREVIEW_TYPES, PREVIEW_LIMIT
        from io import BytesIO
        attachment = request.env["steg.mail.attachment"].browse(attachment_id).exists()
        try:
            if not attachment or not attachment.has_access("read"):
                return request.not_found()
            request.env["steg.mail.message"]._client_record(attachment.message_id.id)
            if attachment.mimetype not in PREVIEW_TYPES or attachment.size_bytes > PREVIEW_LIMIT:
                raise UserError(_("Unsupported preview format or size."))
            _name, data = attachment._download()
            kind = preview_kind(attachment.mimetype, data)
            if not kind:
                raise UserError(_("Unsupported preview format or size."))
            if kind.startswith("image/"):
                # Pillow is an Odoo runtime dependency. Inspect dimensions before
                # allowing the browser to decode compressed untrusted images.
                with Image.open(BytesIO(data)) as img:
                    width, height = img.size
                    if width * height > 20000000 or width > 10000 or height > 10000:
                        raise UserError(_("Image exceeds the preview pixel limit."))
                    frames = getattr(img, "n_frames", 1)
                    if frames > 200 or width * height * frames > 100000000:
                        raise UserError(_("Animated image exceeds the preview limit."))
                    img.verify()
            request.env["steg.mail.message"]._client_record(attachment.message_id.id)
        except AccessError:
            return request.not_found()
        except (UserError, OSError, ValueError, SyntaxError, RuntimeError, OverflowError, Image.DecompressionBombError):
            return self._unavailable()
        return request.make_response(data, headers=[
            ("Content-Type", "application/octet-stream"),
            ("Content-Disposition", "attachment; filename=preview.bin"),
            ("X-STEG-Preview-Type", kind),
            ("X-Content-Type-Options", "nosniff"), ("Cache-Control", "private, no-store"),
            ("Content-Security-Policy", "default-src 'none'; sandbox"),
        ])

    @http.route("/steg_mail/eml/<int:message_id>", type="http", auth="user", methods=["GET"])
    def eml(self, message_id):
        import hashlib
        from ..services.export import eml_exportable
        from ..services.mime import safe_filename
        Message = request.env["steg.mail.message"]
        try:
            record = Message._client_record(message_id)
            roles = Message._client_accounts_with_roles()[1]
            if not record.account_id._steg_can_eml(roles.get(record.account_id.id)):
                return request.not_found()
            raw = record._fetch_complete_raw()
            if len(raw) > record.account_id.sudo().max_preview_mb * 1024 * 1024 or not eml_exportable(raw):
                raise UserError(_("Original message cannot be exported under the mailbox privacy policy."))
            if record.content_sha256 and hashlib.sha256(raw).hexdigest() != record.content_sha256:
                raise UserError(_("The message has changed."))
            record = Message._client_record(message_id)
            if not record.account_id._steg_can_eml(Message._client_accounts_with_roles()[1].get(record.account_id.id)):
                return request.not_found()
            generated = "local_origin" in record._fields and record.local_origin == "chatter"
            name = safe_filename(record.subject, "message")[:160] + ("-odoo-copy.eml" if generated else ".eml")
        except AccessError:
            return request.not_found()
        except UserError:
            return self._unavailable()
        return request.make_response(raw, headers=[
            ("Content-Type", "application/octet-stream"),
            ("Content-Disposition", "attachment; filename=message.eml; filename*=UTF-8''" + quote(name, safe="")),
            ("X-Content-Type-Options", "nosniff"), ("Cache-Control", "private, no-store"),
            ("Content-Security-Policy", "default-src 'none'; sandbox"),
        ])

    def _unavailable(self):
        return request.make_response(_("Preview or export unavailable. Check the mailbox configuration, format and size."),
            headers=[("Content-Type", "text/plain; charset=utf-8"), ("Cache-Control", "no-store"),
                     ("X-Content-Type-Options", "nosniff")], status=409)

    @http.route("/steg_mail/inline/<int:attachment_id>", type="http", auth="user", methods=["GET"])
    def inline_image(self, attachment_id):
        """Serve only decoded, verified raster images of an authorized message."""
        from io import BytesIO
        from ..services.export import preview_kind
        attachment = request.env["steg.mail.attachment"].browse(attachment_id).exists()
        try:
            if not attachment or not attachment.has_access("read") or not attachment.content_id:
                return request.not_found()
            request.env["steg.mail.message"]._client_record(attachment.message_id.id)
            if attachment.mimetype not in ("image/png", "image/jpeg", "image/gif", "image/webp") or attachment.size_bytes > 5 * 1024 * 1024:
                return self._unavailable()
            _name, data = attachment._download()
            if len(data) > 5 * 1024 * 1024 or preview_kind(attachment.mimetype, data) != attachment.mimetype:
                return self._unavailable()
            # Re-encode first frame to strip metadata and non-image/polyglot data.
            with Image.open(BytesIO(data)) as img:
                if img.width * img.height > 10000000 or max(img.width, img.height) > 6000:
                    return self._unavailable()
                output = BytesIO()
                img.convert("RGBA").save(output, format="PNG")
            if output.tell() > 20 * 1024 * 1024:
                return self._unavailable()
            request.env["steg.mail.message"]._client_record(attachment.message_id.id)
        except AccessError:
            return request.not_found()
        except (UserError, OSError, ValueError, SyntaxError, RuntimeError, OverflowError, Image.DecompressionBombError):
            return self._unavailable()
        return request.make_response(output.getvalue(), headers=[
            ("Content-Type", "image/png"), ("X-Content-Type-Options", "nosniff"),
            ("Cache-Control", "private, no-store"), ("Content-Security-Policy", "default-src 'none'; sandbox")])

    @http.route("/steg_mail/attachments_zip/<int:message_id>", type="http", auth="user", methods=["GET"])
    def attachments_zip(self, message_id):
        import hashlib
        from io import BytesIO
        from zipfile import ZipFile, ZIP_STORED
        from ..services.mime import inspect_message, safe_filename
        Message = request.env["steg.mail.message"]
        try:
            record = Message._client_record(message_id)
            raw = record._fetch_complete_raw()
            if record.content_sha256 and hashlib.sha256(raw).hexdigest() != record.content_sha256:
                return self._unavailable()
            items = inspect_message(raw)["attachments"]
            if not items or len(items) > 200 or sum(len(a["data"]) for a in items) > 20 * 1024 * 1024:
                return self._unavailable()
            output = BytesIO()
            used = set()
            with ZipFile(output, "w", compression=ZIP_STORED) as archive:
                for index, item in enumerate(items, 1):
                    name = safe_filename(item["name"], "attachment.bin")
                    if name.casefold() in used:
                        name = f"{index}-{name}"
                    while name.casefold() in used:
                        name = "_" + name
                    used.add(name.casefold())
                    archive.writestr(name, item["data"])
            Message._client_record(message_id)
        except AccessError:
            return request.not_found()
        except (UserError, ValueError, TypeError, UnicodeError, LookupError, RecursionError, IndexError):
            return self._unavailable()
        return request.make_response(output.getvalue(), headers=[
            ("Content-Type", "application/zip"), ("Content-Disposition", "attachment; filename=attachments.zip"),
            ("X-Content-Type-Options", "nosniff"), ("Cache-Control", "private, no-store")])
