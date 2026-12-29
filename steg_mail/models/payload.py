import hashlib

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..services import imap_readonly as transport
from ..services import mime
from .message import uid_string


def _inspect_safely(raw):
    try:
        return mime.inspect_message(raw, include_data=False)
    except (ValueError, TypeError, UnicodeError, LookupError, RecursionError, IndexError):
        raise UserError(_("The message has an unsupported or malformed MIME structure.")) from None


class MailAttachment(models.Model):
    _name = "steg.mail.attachment"
    _description = "Indexed MIME attachment (without binary storage)"
    _order = "id"
    _sql_constraints = [("message_part_unique", "unique(message_id, part_key)", "This MIME part has already been indexed.")]

    message_id = fields.Many2one("steg.mail.message", required=True, index=True, ondelete="cascade")
    account_id = fields.Many2one(related="message_id.account_id", store=True, index=True)
    part_key = fields.Char(required=True)
    name = fields.Char(required=True)
    mimetype = fields.Char()
    size_bytes = fields.Integer()
    inline = fields.Boolean()
    content_id = fields.Char(readonly=True, copy=False)

    def _download(self):
        self.ensure_one()
        self.check_access("read")
        record = self.message_id._canonical()
        # Fetch via the authorized normal-user message; never trust a client-supplied path.
        raw = record._fetch_complete_raw()
        if record.content_sha256 and hashlib.sha256(raw).hexdigest() != record.content_sha256:
            raise UserError(_("The message has changed. Synchronize before downloading."))
        try:
            part = mime.extract_attachment(raw, self.part_key)
        except (ValueError, TypeError, UnicodeError, LookupError, RecursionError, IndexError):
            raise UserError(_("The message has an unsupported or malformed MIME structure.")) from None
        if part is not None:
            self.check_access("read")
            record.check_access("read")
            return part
        raise UserError(_("Attachment is no longer available."))


class MailMessagePayload(models.Model):
    _inherit = "steg.mail.message"

    preview_html = fields.Text(readonly=True, copy=False, prefetch=False)
    preview_reader_html = fields.Text(readonly=True, copy=False, prefetch=False)
    preview_complete = fields.Boolean(readonly=True, copy=False, default=False)
    attachment_ids = fields.One2many("steg.mail.attachment", "message_id", copy=False)
    attachment_count_actual = fields.Integer(compute="_compute_attachment_count", store=True, copy=False)

    @api.depends("attachment_ids")
    def _compute_attachment_count(self):
        # Aggregate actual attachment metadata without materializing every part.
        groups = self.env["steg.mail.attachment"].sudo()._read_group(
            [("message_id", "in", self.ids)], ["message_id"], ["id:count"])
        counts = {record.id: count for record, count in groups}
        for rec in self:
            rec.attachment_count_actual = counts.get(rec.id, 0)


    def _fetch_complete_raw(self):
        self.ensure_one()
        self.check_access("read")
        canonical = self._canonical()
        protected = canonical.sudo()
        account = protected.account_id
        if not account.active:
            raise UserError(_("The account is archived."))
        max_bytes = account.max_preview_mb * 1024 * 1024
        if protected.size_bytes > max_bytes:
            raise UserError(_("The message is too large for the configured download limit."))
        locations = protected.location_ids.filtered(lambda loc: loc.remote_present and not loc.is_deleted)
        if not locations:
            raise UserError(_("No remote location is available."))
        if not account._lock():
            raise UserError(_("This account is being synchronized. Try again later."))
        try:
            with account._connection() as session:
                for location in locations:
                    if uid_string(session.examine(location.folder_id.wire_key)) != location.uidvalidity:
                        continue
                    try:
                        raw = session.fetch_raw(int(location.uid), max_bytes, protected.size_bytes)
                    except transport.MailError:
                        continue
                    self.check_access("read")
                    canonical.check_access("read")
                    return raw
        except transport.MailError as exc:
            raise UserError(str(exc)) from None
        raise UserError(_("The message could not be read. Synchronize the folder again."))

    def _apply_payload(self, payload):
        """Under the account lock; use an exact digest, never just Message-ID."""
        self.ensure_one()
        self.check_access("read")
        record = self._canonical()
        protected = record.sudo()
        account = protected.account_id
        if not account._lock():
            raise UserError(_("This account is being synchronized. Try again later."))
        if protected.content_sha256 and protected.content_sha256 != payload["sha256"]:
            raise UserError(_("The message no longer matches the indexed content."))
        protected.content_sha256 = payload["sha256"]
        duplicates = self.sudo().search([
            ("account_id", "=", account.id), ("content_sha256", "=", payload["sha256"]),
            ("merged_into_id", "=", False)], order="id")
        target = duplicates[:1] or protected
        for other in duplicates - target:
            # Keep alias records; existing message references survive reconciliation.
            if other.thread_id and target.thread_id and other.thread_id != target.thread_id:
                other.thread_id._merge_into(target.thread_id)
            other.location_ids.write({"message_id": target.id})
            self.sudo().search([("merged_into_id", "=", other.id)]).write({"merged_into_id": target.id})
            # Attachments are identical. Keep previously issued attachment URLs valid:
            # alias attachment metadata remains attached to its original message.
            other.write({"merged_into_id": target.id, "preview_text": False,
                         "preview_html": False, "preview_reader_html": False, "preview_cached_at": False, "preview_complete": False})
        target.write({"preview_text": payload["text"], "preview_html": payload["html"], "preview_reader_html": payload.get("reader_html", ""),
                      "list_id": payload.get("list_id", ""), "list_unsubscribe": payload.get("list_unsubscribe", ""),
                      "preview_cached_at": fields.Datetime.now(), "preview_complete": True,
                      "attachment_index_state": "confirmed", "attachment_count_hint": len(payload["attachments"]),
                      "attachment_names_hint": "\n".join(item["name"] for item in payload["attachments"]),
                      "attachment_types_hint": "\n".join(item["mimetype"] for item in payload["attachments"])})
        Attachment = self.env["steg.mail.attachment"].sudo()
        indexed = {a.part_key: a for a in target.attachment_ids}
        new = []
        for item in payload["attachments"]:
            values = {key: value for key, value in item.items() if key != "data"}
            previous = indexed.get(item["part_key"])
            if previous:
                changes = {key: value for key, value in values.items() if previous[key] != value}
                if changes:
                    previous.write(changes)
            else:
                new.append(dict(values, message_id=target.id))
        if new:
            Attachment.create(new)
        return self.browse(target.id)._canonical()

    def _load_payload(self, refresh=False):
        self.ensure_one()
        self.check_access("read")
        record = self._canonical()
        if record.preview_complete and record.preview_cached_at and not refresh:
            return record
        raw = record._fetch_complete_raw()
        payload = _inspect_safely(raw)
        return record._apply_payload(payload)

    def action_load_preview(self):
        self.ensure_one()
        self.check_access("read")
        target = self._load_payload(refresh=True)
        return {"type": "ir.actions.act_window", "res_model": "steg.mail.message",
                "view_mode": "form", "res_id": target.id, "target": "current"}
