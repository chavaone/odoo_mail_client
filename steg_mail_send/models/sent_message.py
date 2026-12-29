import base64
import hashlib

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.osv import expression

from odoo.addons.steg_mail.services import imap_readonly as transport, mime


class Message(models.Model):
    _inherit = "steg.mail.message"

    local_origin = fields.Selection([("client", "Mail client"), ("chatter", "Odoo chatter")], index=True, copy=False)
    local_origin_key = fields.Char(copy=False, index=True, groups="base.group_system")
    local_raw = fields.Binary(attachment=False, copy=False, groups="base.group_system")
    _sql_constraints = [
        ("local_origin_unique", "unique(account_id, local_origin_key)", "This outgoing email is already indexed."),
    ]

    @api.depends("local_origin", "location_ids.remote_present", "location_ids.is_seen",
                 "location_ids.is_flagged", "location_ids.is_deleted")
    def _compute_remote(self):
        super()._compute_remote()
        for rec in self.filtered("local_origin"):
            if not rec.remote_available:
                rec.is_read = True

    @api.model
    def _client_available_domain(self, mode):
        domain = super()._client_available_domain(mode)
        if mode in ("all", "sent", "pinned"):
            return expression.OR([domain, [("local_origin", "!=", False)]])
        return domain

    @api.model
    def _client_sent_domain(self, live):
        return expression.OR([super()._client_sent_domain(live), [("local_origin", "!=", False)]])

    @api.model
    def _cache_expiry_domain(self):
        return super()._cache_expiry_domain() + [("local_origin", "=", False)]

    @api.model
    def _client_special_domain(self,mode,accounts,live):
        base=super()._client_special_domain(mode,accounts,live)
        if mode not in ("archive","trash"):
            return base
        field="imap_archive_folder_id" if mode=="archive" else "imap_trash_folder_id"
        ids=accounts.sudo().mapped(field).ids
        return expression.OR([base,[("location_ids","any",live+[("folder_id","in",ids),("folder_id.present","=",True)])]])

    def _client_row(self, thread_count=1):
        row = super()._client_row(thread_count)
        row["origin"] = self.local_origin or "imap"
        return row

    def _fetch_complete_raw(self):
        self.ensure_one()
        self.check_access("read")
        record = self._canonical()
        if record.local_origin:
            protected = record.sudo().with_context(bin_size=False)
            if not protected.account_id.active:
                raise UserError(_("The account is archived."))
            if protected.local_raw:
                return base64.b64decode(protected.local_raw)
        return super()._fetch_complete_raw()

    def _apply_payload(self, payload):
        # If exact-byte reconciliation picks an older remote entry, retain the
        # outgoing copy and its idempotency key on the canonical record.
        local = self.sudo().search([
            ("account_id", "=", self.account_id.id), ("content_sha256", "=", payload["sha256"]),
            ("local_origin", "!=", False), ("merged_into_id", "=", False)], limit=1)
        vals = {}
        if local:
            vals = {"local_origin": local.local_origin, "local_origin_key": local.local_origin_key,
                    "local_raw": local.with_context(bin_size=False).local_raw}
        result = super()._apply_payload(payload)
        if local and result.id != local.id and not result.local_origin:
            local.write({"local_origin_key": False, "local_raw": False, "local_origin": False})
            local.flush_recordset(["local_origin_key"])
            result.sudo().write(vals)
        return result

    @api.model
    def _index_outgoing(self, account, raw, origin, key):
        Message = self.sudo()
        existing = Message.search([("account_id", "=", account.id), ("local_origin_key", "=", key)], limit=1)
        if existing:
            return existing._canonical()
        # The account lock serializes index/reconciliation. PostgreSQL uniqueness
        # provides a second safeguard against retrying a post-processing operation.
        if not account._lock():
            raise UserError(_("Mailbox index busy."))
        header = raw.split(b"\r\n\r\n", 1)[0].split(b"\n\n", 1)[0]
        vals = transport.parse_headers(header, ("RFC822.SIZE %d" % len(raw)).encode())
        payload = mime.inspect_message(raw, include_data=False)
        vals.update(account_id=account.id, local_origin=origin, local_origin_key=key,
                    local_raw=base64.b64encode(raw), content_sha256=payload["sha256"])
        record = Message.create(vals)
        return record._apply_payload(payload)


class Folder(models.Model):
    _inherit = "steg.mail.folder"

    def _index_headers(self, session, validity, uids, known):
        result = super()._index_headers(session, validity, uids, known)
        # Reconcile a locally stored sent copy only when the complete bytes match.
        # Avoid deduplicating on an untrusted Message-ID alone.
        if self.is_sent or self == self.account_id.sudo().smtp_sent_folder_id:
            Message = self.env["steg.mail.message"].sudo()
            for uid in result[1]:
                loc = known.get(uid)
                if not loc or not loc.message_id.message_id_header or loc.message_id.local_origin:
                    continue
                msg = loc.message_id
                candidates = Message.search([("account_id", "=", self.account_id.id),
                    ("local_origin", "!=", False), ("merged_into_id", "=", False),
                    ("message_id_header", "=", msg.message_id_header), ("size_bytes", "=", msg.size_bytes)], limit=5)
                if not candidates or msg.size_bytes > 8 * 1024 * 1024:
                    continue
                try:
                    raw = session.fetch_raw(uid, 8 * 1024 * 1024, msg.size_bytes)
                    if hashlib.sha256(raw).hexdigest() not in candidates.mapped("content_sha256"):
                        continue
                    payload = mime.inspect_message(raw, include_data=False)
                except (transport.MailError, ValueError, TypeError, UnicodeError, LookupError, RecursionError, IndexError):
                    continue
                msg._apply_payload(payload)
        return result
