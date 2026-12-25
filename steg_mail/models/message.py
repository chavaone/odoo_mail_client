from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from ..services import imap_readonly as transport

ADMIN = "steg_mail.group_steg_mail_admin"


def uid_string(uid):
    # IMAP unsigned 32-bit UIDs exceed PostgreSQL's signed integer range.
    return f"{uid:010d}"


class MailFolder(models.Model):
    _name = "steg.mail.folder"
    _description = "IMAP folder"
    _order = "account_id, name, id"
    _sql_constraints = [("folder_wire_unique", "unique(account_id, wire_key)", "Folder already exists.")]

    account_id = fields.Many2one("steg.mail.account", required=True, index=True, ondelete="cascade")
    name = fields.Char(required=True)
    wire_key = fields.Char(required=True, groups=ADMIN)
    delimiter = fields.Char()
    present = fields.Boolean(default=True)
    selectable = fields.Boolean(default=True)
    is_inbox = fields.Boolean()
    is_sent = fields.Boolean()
    sync_enabled = fields.Boolean(default=False)
    uidvalidity = fields.Char(readonly=True, groups=ADMIN)
    baseline_uid = fields.Char(readonly=True, default="0000000000", groups=ADMIN)
    flag_cursor = fields.Char(default="0000000000", readonly=True, groups=ADMIN)
    last_attempt = fields.Datetime(readonly=True, groups=ADMIN)
    last_sync = fields.Datetime(readonly=True)
    last_error = fields.Char(readonly=True, groups=ADMIN)
    pending_count = fields.Integer(readonly=True, groups=ADMIN)

    def write(self, vals):
        if not self.env.su and set(vals) - {"sync_enabled"}:
            raise AccessError(_("Folder metadata may only be changed by the synchronization engine."))
        return super().write(vals)

    def _sync_folder(self, session, since, batch):
        self.ensure_one()
        Location = self.env["steg.mail.message.location"].sudo()
        Message = self.env["steg.mail.message"].sudo()
        validity = uid_string(session.examine(self.wire_key))
        remote = session.search()
        if self.uidvalidity != validity:
            Location.search([("folder_id", "=", self.id), ("remote_present", "=", True)]).write({
                "remote_present": False,
            })
            self.write({"uidvalidity": validity, "baseline_uid": uid_string(max(remote, default=0)),
                        "flag_cursor": "0000000000"})
        # Baseline date controls the initial backfill. Later arrivals are indexed
        # even if their INTERNALDATE predates the configured start date.
        eligible = (session.search(since) & remote) | {uid for uid in remote if uid > int(self.baseline_uid or 0)}
        locations = Location.search([("folder_id", "=", self.id), ("uidvalidity", "=", validity)])
        known = {int(loc.uid): loc for loc in locations}
        removed = locations.filtered(lambda loc: loc.remote_present and int(loc.uid) not in remote)
        if removed:
            removed.write({"remote_present": False})
        # Same UID in the same generation identifies the same message.
        returned = locations.filtered(lambda loc: not loc.remote_present and int(loc.uid) in remote)
        if returned:
            returned.write({"remote_present": True})
        missing = sorted(eligible - known.keys())
        new_data = session.headers(missing[:batch])
        for uid, (metadata, flags) in new_data.items():
            vals = dict(metadata, account_id=self.account_id.id)
            vals["size_bytes"] = min(vals["size_bytes"], 2147483647)
            message = Message.create(vals)
            location = Location.create(dict(flags, message_id=message.id, folder_id=self.id,
                                uidvalidity=validity, uid=uid_string(uid), remote_present=True))
            known[uid] = location
        # Refresh flags in a rotating batch, including previously indexed messages.
        candidates = sorted(uid for uid in known if uid in remote)
        cursor = int(self.flag_cursor or 0)
        after = [uid for uid in candidates if uid > cursor]
        chosen = (after + [uid for uid in candidates if uid <= cursor])[:batch]
        updates = session.flags(chosen)
        for uid, vals in updates.items():
            loc = known[uid]
            changes = {key: value for key, value in vals.items() if loc[key] != value}
            if changes:
                loc.write(changes)
        self.write({"last_sync": fields.Datetime.now(), "last_error": False,
                    "pending_count": len(set(missing) - new_data.keys()),
                    "flag_cursor": uid_string(chosen[-1] if chosen else 0)})
        return len(new_data)


class MailMessage(models.Model):
    _name = "steg.mail.message"
    _description = "Indexed mail message"
    _rec_name = "subject"
    _order = "message_date desc, id desc"

    account_id = fields.Many2one("steg.mail.account", required=True, ondelete="cascade", index=True)
    subject = fields.Char(index=True)
    email_from = fields.Char(string="From", index=True)
    email_to = fields.Char(string="To")
    email_cc = fields.Char(string="Cc")
    reply_to = fields.Char()
    message_id_header = fields.Char(index=True, copy=False)
    in_reply_to = fields.Char(copy=False)
    references_header = fields.Text(copy=False)
    header_sha256 = fields.Char(index=True, copy=False)
    message_date = fields.Datetime(index=True)
    size_bytes = fields.Integer()
    location_ids = fields.One2many("steg.mail.message.location", "message_id", string="IMAP locations")
    remote_available = fields.Boolean(compute="_compute_remote", store=True, index=True)
    is_read = fields.Boolean(compute="_compute_remote", store=True, index=True)
    is_flagged = fields.Boolean(compute="_compute_remote", store=True, index=True)
    preview_text = fields.Text(readonly=True, copy=False)
    preview_cached_at = fields.Datetime(readonly=True, copy=False, index=True)

    @api.depends("location_ids.remote_present", "location_ids.is_seen", "location_ids.is_flagged", "location_ids.is_deleted")
    def _compute_remote(self):
        for rec in self:
            live = rec.location_ids.filtered(lambda loc: loc.remote_present and not loc.is_deleted)
            rec.remote_available = bool(live)
            rec.is_read = bool(live) and all(live.mapped("is_seen"))
            rec.is_flagged = any(live.mapped("is_flagged"))

    def action_load_preview(self):
        self.ensure_one()
        self.check_access("read")
        # No information about accounts without membership, including via crafted RPC.
        protected = self.sudo()
        account = protected.account_id
        if not account.active:
            raise UserError(_("The account is archived."))
        max_bytes = account.max_preview_mb * 1024 * 1024
        if protected.size_bytes > max_bytes:
            raise UserError(_("The message is too large for the read-only preview."))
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
                    # UIDVALIDITY checked before reading, so no wrong message on a reset.
                    try:
                        preview = session.preview(int(location.uid), max_bytes)
                    except transport.MailError:
                        continue
                    # Re-check ordinary-user permissions before writing the private cache.
                    self.check_access("read")
                    protected.write({"preview_text": preview, "preview_cached_at": fields.Datetime.now()})
                    return {"type": "ir.actions.client", "tag": "reload"}
        except transport.MailError as exc:
            raise UserError(str(exc)) from None
        raise UserError(_("The message could not be read. Synchronize the folder again."))


class MailLocation(models.Model):
    _name = "steg.mail.message.location"
    _description = "Remote IMAP message location"
    _rec_name = "uid"
    _order = "folder_id, uid, id"
    _sql_constraints = [("remote_uid_unique", "unique(folder_id, uidvalidity, uid)",
                         "This message UID has already been indexed in this folder.")]

    message_id = fields.Many2one("steg.mail.message", required=True, ondelete="cascade", index=True)
    folder_id = fields.Many2one("steg.mail.folder", required=True, ondelete="restrict", index=True)
    account_id = fields.Many2one(related="message_id.account_id", store=True, index=True)
    uid = fields.Char(required=True)
    uidvalidity = fields.Char(required=True)
    remote_present = fields.Boolean(default=True, index=True)
    is_seen = fields.Boolean()
    is_flagged = fields.Boolean()
    is_deleted = fields.Boolean()

    @api.constrains("message_id", "folder_id")
    def _check_account(self):
        for rec in self:
            if rec.message_id.account_id != rec.folder_id.account_id:
                raise ValidationError(_("A message and its location must belong to the same account."))
