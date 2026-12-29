"""Durable, bounded manual IMAP operations; no automatic retry after claim."""
import logging
import os
import uuid
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.steg_mail.services import imap_readonly as transport
from ..services import imap_write

_logger = logging.getLogger(__name__)


class BulkLine(models.Model):
    _name = "steg.mail.bulk.line"
    _description = "Private queued manual IMAP operation"
    _order = "id"

    batch_key = fields.Char(required=True, index=True)
    owner_id = fields.Many2one("res.users", required=True, index=True, ondelete="cascade")
    account_id = fields.Many2one("steg.mail.account", required=True, index=True, ondelete="cascade")
    message_id = fields.Many2one("steg.mail.message", required=True, ondelete="cascade")
    location_id = fields.Many2one("steg.mail.message.location", required=True, ondelete="cascade")
    source_folder_id = fields.Many2one("steg.mail.folder", required=True, ondelete="restrict")
    uid = fields.Char(required=True)
    uidvalidity = fields.Char(required=True)
    operation = fields.Selection([("Seen", "Read"), ("Flagged", "Star"), ("MOVE", "Move"), ("COPY", "Copy")], required=True)
    flag_value = fields.Boolean()
    destination_id = fields.Many2one("steg.mail.folder", ondelete="restrict")
    state = fields.Selection([("pending", "Queued"), ("processing", "Claimed"), ("done", "Done"),
        ("skipped", "Skipped"), ("uncertain", "Verify on server")], default="pending", required=True, index=True)
    diagnostic = fields.Char()

    def init(self):
        super().init()
        self.env.cr.execute("""CREATE INDEX IF NOT EXISTS steg_mail_bulk_pending_idx
            ON steg_mail_bulk_line (write_date, id) WHERE state='pending'""")
        self.env.cr.execute("""CREATE INDEX IF NOT EXISTS steg_mail_bulk_owner_batch_idx
            ON steg_mail_bulk_line (owner_id, batch_key, id DESC)""")

    def _validate_claim(self):
        self.ensure_one()
        account, loc = self.account_id, self.location_id
        Message = self.env["steg.mail.message"].with_user(self.owner_id)
        if (not self.owner_id.active or not account.active or not account.imap_write_enabled
                or account.id not in Message._client_editable_accounts().ids
                or loc.message_id._canonical() != self.message_id._canonical()
                or loc.account_id != account or loc.folder_id != self.source_folder_id
                or not loc.folder_id.present or not loc.remote_present or loc.is_deleted
                or loc.uid != self.uid or loc.uidvalidity != self.uidvalidity
                or loc.folder_id.uidvalidity != self.uidvalidity):
            raise UserError(_("Permission or indexed source changed; no action performed."))
        Message._client_record(self.message_id.id, editing=True)
        if self.operation in ("MOVE", "COPY") and (not self.destination_id.present or not self.destination_id.selectable
                or self.destination_id.account_id != account or self.destination_id == loc.folder_id):
            raise UserError(_("Destination unavailable; no action performed."))

    def _process_claim(self, session, writer=None):
        self.ensure_one()
        writer = writer or imap_write.SelectedMailbox(session)
        try:
            self._validate_claim()
            loc = self.location_id
            uid, previous = writer.prepare(loc.folder_id.wire_key, self.uidvalidity, self.uid)
            if self.operation == "MOVE" and not writer.supports_move():
                raise UserError(_("UID MOVE is unavailable; no copy/delete fallback."))
        except (AccessError, UserError, transport.MailError) as exc:
            self.write({"state": "skipped", "diagnostic": str(exc)[:300]})
            return
        # The durable claim is already committed. Any error after the write
        # command begins is uncertain, even if a provider may have rejected it.
        try:
            if self.operation == "MOVE":
                writer.move(uid, self.destination_id.wire_key)
                loc.remote_present = False
                # Prioritize the destination for normal indexing if enabled.
                self.destination_id.last_attempt = False
            elif self.operation == "COPY":
                writer.copy(uid, self.destination_id.wire_key)
                self.destination_id.last_attempt = False
            else:
                flags = writer.flag(uid, previous, self.operation, self.flag_value)
                loc.write(flags)
            self.state = "done"
        except transport.MailError:
            self.write({"state": "uncertain", "diagnostic": _("Check the remote mailbox before retrying.")})

    @api.model
    def _cron_bulk(self):
        if os.environ.get("STEG_MAIL_ALLOWED_DB") != self.env.cr.dbname:
            return
        Line = self.sudo()
        # A crashed worker may have changed IMAP. Never automatically repeat.
        expired = Line.search([("state", "=", "processing"), ("write_date", "<", fields.Datetime.now() - timedelta(hours=1))], limit=100)
        expired.write({"state": "uncertain", "diagnostic": _("Interrupted job; verify on server before retrying.")})
        self.env.cr.execute("SELECT id FROM steg_mail_bulk_line WHERE state='pending' ORDER BY write_date, id FOR UPDATE SKIP LOCKED LIMIT 1")
        hit = self.env.cr.fetchone()
        if not hit:
            return
        first = Line.browse(hit[0])
        self.env.cr.execute("""SELECT id FROM steg_mail_bulk_line
            WHERE state='pending' AND account_id=%s AND batch_key=%s
            ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 10""", (first.account_id.id, first.batch_key))
        rows = Line.browse([r[0] for r in self.env.cr.fetchall()])
        rows.write({"state": "processing"})
        self.env.cr.commit()
        self.env.invalidate_all()
        account = first.account_id
        if not account._lock():
            rows.write({"state": "pending"})
            self.env.cr.commit()
            return
        # Do not connect on behalf of revoked users or disabled accounts.
        ready = Line.browse()
        for row in rows:
            try:
                row._validate_claim()
                ready |= row
            except (AccessError, UserError):
                row.write({"state": "skipped", "diagnostic": _("Permission or source changed; no action performed.")})
        try:
            if ready:
                with account._connection() as session:
                    writer = imap_write.SelectedMailbox(session)
                    # Preserve the order of queued user actions. Reuse SELECT
                    # only when successive rows have the same source generation.
                    for row in ready:
                        try:
                            with self.env.cr.savepoint():
                                row._process_claim(session, writer)
                        except Exception:
                            writer.invalidate()
                            _logger.warning("STEG Mail bulk line %s needs verification", row.id)
                            row.write({"state": "uncertain", "diagnostic": _("Unexpected failure; verify on server.")})
        except transport.MailError:
            ready.filtered(lambda row: row.state == "processing").write({
                "state": "uncertain", "diagnostic": _("Connection interrupted; verify before retrying.")})
        self.env.cr.commit()

    @api.model
    def _cron_purge_bulk(self):
        self.sudo().search([("state", "in", ["done", "skipped", "uncertain"]),
            ("write_date", "<", fields.Datetime.now() - timedelta(days=30))], limit=1000).unlink()


class BulkClient(models.Model):
    _inherit = "steg.mail.message"

    @api.model
    def mailbox_bulk_enqueue(self, message_ids, operation, value=False, source_folder_id=False):
        if not isinstance(message_ids, list) or not 1 <= len(message_ids) <= 100 or any(
                type(mid) is not int or mid <= 0 for mid in message_ids):
            raise UserError(_("Select between 1 and 100 individual messages."))
        if operation not in ("Seen", "Flagged", "MOVE", "COPY", "archive", "trash", "junk", "restore"):
            raise UserError(_("Unsupported bulk operation."))
        if operation in ("Seen", "Flagged") and type(value) is not bool:
            raise UserError(_("Invalid flag value."))
        if os.environ.get("STEG_MAIL_ALLOWED_DB") != self.env.cr.dbname:
            raise UserError(_("IMAP operations are disabled in this database."))
        accounts = self._client_editable_accounts()
        source = self._client_folder(source_folder_id, accounts) if source_folder_id is not False else False
        destination = self._client_folder(value, accounts) if operation in ("MOVE", "COPY") else False
        batch = uuid.uuid4().hex
        accepted, skipped, used = [], [], set()
        authorized = self.search([("id", "in", list(set(message_ids))), ("account_id", "in", accounts.ids)])
        by_id = {message.id: message for message in authorized}
        account_ids = set(accounts.ids)
        for mid in dict.fromkeys(message_ids):
            try:
                original = by_id.get(mid)
                if not original:
                    raise AccessError(_("This message is not available for this operation."))
                message = original._canonical() if original.merged_into_id else original
                if message.account_id.id not in account_ids:
                    raise AccessError(_("This message is not available for this operation."))
                account = message.account_id.sudo()
                if not account.imap_write_enabled:
                    raise AccessError(_("IMAP writes disabled."))
                locs = message.location_ids.filtered(lambda l: l.remote_present and not l.is_deleted and l.folder_id.present)
                if source:
                    locs = locs.filtered(lambda l: l.folder_id == source)
                if len(locs) != 1:
                    raise UserError(_("No unique remote source. Select a folder first."))
                loc = locs.sudo()
                if loc.folder_id.uidvalidity != loc.uidvalidity:
                    raise UserError(_("Folder generation changed. Synchronize before editing."))
                if loc.id in used:
                    raise UserError(_("This remote location is already selected."))
                target = destination
                if operation in ("archive", "trash"):
                    target = account.imap_archive_folder_id if operation == "archive" else account.imap_trash_folder_id
                if operation == "junk":
                    target = account.folder_ids.filtered(lambda f:f.present and f.selectable and f.is_junk)
                if operation == "restore":
                    if not (loc.folder_id.is_trash or loc.folder_id.is_junk or loc.folder_id == account.imap_trash_folder_id):
                        raise UserError(_("Restore is only available from Trash or Junk."))
                    target = account.folder_ids.filtered(lambda f:f.present and f.selectable and f.is_inbox)
                if operation in ("MOVE", "COPY", "archive", "trash", "junk", "restore"):
                    if (len(target) != 1 or target.account_id != account or not target.present or not target.selectable
                            or target == loc.folder_id):
                        raise UserError(_("Destination missing, unavailable, or outside this mailbox."))
                accepted.append({
                    "batch_key": batch, "owner_id": self.env.uid, "account_id": account.id,
                    "message_id": message.id, "location_id": loc.id, "source_folder_id": loc.folder_id.id,
                    "uid": loc.uid, "uidvalidity": loc.uidvalidity,
                    "operation": ("COPY" if operation == "COPY" else "MOVE") if target else operation,
                    "flag_value": value if operation in ("Seen", "Flagged") else False,
                    "destination_id": target.id if target else False,
                })
                used.add(loc.id)
            except (UserError, AccessError) as exc:
                skipped.append({"id": mid, "reason": str(exc)[:300]})
        if accepted:
            self.env["steg.mail.bulk.line"].sudo().create(accepted)
        return {"batch": batch if accepted else False, "queued": len(accepted), "skipped": skipped}

    @api.model
    def mailbox_bulk_status(self, batch=False):
        accounts = self._client_accounts()
        domain = [("owner_id", "=", self.env.uid), ("account_id", "in", accounts.ids)]
        if batch is not False:
            if not isinstance(batch, str) or len(batch) != 32:
                raise UserError(_("Invalid batch."))
            domain.append(("batch_key", "=", batch))
        rows = self.env["steg.mail.bulk.line"].sudo().search(domain, order="id desc", limit=100)
        return [{"batch": r.batch_key, "id": r.id, "message_id": r.message_id.id, "account": r.account_id.name,
                 "subject": r.message_id.subject or _("(No subject)"),
                 "operation": (_("Move") if r.operation == "MOVE" else
                    (_("Mark read") if r.flag_value else _("Mark unread")) if r.operation == "Seen" else
                    (_("Star") if r.flag_value else _("Remove star"))),
                 "state": r.state, "diagnostic": r.diagnostic or "", "destination": r.destination_id.name or ""}
                for r in rows]

    @api.model
    def mailbox_thread_mark(self, message_ids, seen, source_folder_id=False):
        if not isinstance(message_ids, list) or not 1 <= len(message_ids) <= 100 or type(seen) is not bool:
            raise UserError(_("Invalid conversation selection."))
        records = self.browse()
        for mid in message_ids:
            records |= self._client_record(mid, editing=True)
        domain = [("account_id","in",records.account_id.ids),("thread_id","in",records.thread_id.ids),
                  ("merged_into_id","=",False),("remote_available","=",True)]
        if source_folder_id:
            folder = self._client_folder(source_folder_id,self._client_editable_accounts())
            domain.append(("location_ids","any",[("folder_id","=",folder.id),("remote_present","=",True),("is_deleted","=",False)]))
        messages=self.search(domain,limit=101)
        if len(messages)>100:
            raise UserError(_("More than 100 remote messages in these conversations. Select a smaller batch."))
        if not messages:
            return {"batch":False,"queued":0,"skipped":[]}
        return self.mailbox_bulk_enqueue(messages.ids,"Seen",seen,source_folder_id)
