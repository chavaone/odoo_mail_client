from urllib.parse import quote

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
