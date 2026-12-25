import logging

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from ..services import imap_readonly as transport

ADMIN = "steg_mail.group_steg_mail_admin"
_logger = logging.getLogger(__name__)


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

    def _verify_generation(self, session, remote=None):
        self.ensure_one()
        Location = self.env["steg.mail.message.location"].sudo()
        validity = uid_string(session.examine(self.wire_key))
        if self.uidvalidity != validity:
            if remote is None:
                remote = session.search()
            Location.search([("folder_id", "=", self.id), ("remote_present", "=", True)]).write({
                "remote_present": False,
            })
            self.write({"uidvalidity": validity, "baseline_uid": uid_string(max(remote, default=0)),
                        "flag_cursor": "0000000000"})
        return validity, remote

    def _index_headers(self, session, validity, uids, known):
        self.ensure_one()
        Location = self.env["steg.mail.message.location"].sudo()
        Message = self.env["steg.mail.message"].sudo()
        new_data = session.headers(uids)
        new_count = 0
        arrivals = Location.browse()
        for uid, (metadata, flags) in new_data.items():
            existing = known.get(uid)
            if existing:
                existing.write(dict(flags, remote_present=True))
                continue
            vals = dict(metadata, account_id=self.account_id.id)
            vals["size_bytes"] = min(vals["size_bytes"], 2147483647)
            message = Message.create(vals)
            location = Location.create(dict(flags, message_id=message.id, folder_id=self.id,
                                uidvalidity=validity, uid=uid_string(uid), remote_present=True))
            known[uid] = location
            new_count += 1
            if (self.is_inbox and uid > int(self.baseline_uid or 0) and not flags.get("is_deleted")
                    and not self._steg_is_reindexed_arrival(message)):
                arrivals |= location
        if arrivals:
            try:
                with self.env.cr.savepoint():
                    self._steg_new_inbox_locations(arrivals)
            except Exception:
                # The mailbox index remains available even if an optional
                # downstream automation fails. Do not retry unknown events.
                _logger.warning("STEG Mail post-index event failed for account %s", self.account_id.id)
        return new_count, set(new_data)

    def _steg_is_reindexed_arrival(self, message):
        # Conservative suppression, NOT message deduplication: copied/moved
        # messages already in this account must not trigger automations again.
        domain = [("account_id", "=", self.account_id.id), ("id", "<", message.id)]
        if message.message_id_header:
            domain += [("message_id_header", "=", message.message_id_header), ("size_bytes", "=", message.size_bytes)]
        elif message.header_sha256:
            domain += [("header_sha256", "=", message.header_sha256), ("size_bytes", "=", message.size_bytes)]
        else:
            return False
        return bool(self.env["steg.mail.message"].sudo().search_count(domain, limit=1))

    def _steg_new_inbox_locations(self, locations):
        """Extension hook, inside the indexing transaction, for genuinely new UIDs."""
        return None

    def _sync_folder(self, session, since, batch):
        self.ensure_one()
        Location = self.env["steg.mail.message.location"].sudo()
        validity, remote = self._verify_generation(session)
        if remote is None:
            remote = session.search()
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
        new_count, fetched = self._index_headers(session, validity, missing[:batch], known)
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
                    "pending_count": len(set(missing) - fetched),
                    "flag_cursor": uid_string(chosen[-1] if chosen else 0)})
        return new_count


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

    @api.model
    def _cache_expiry_domain(self):
        return []

    @api.depends("location_ids.remote_present", "location_ids.is_seen", "location_ids.is_flagged", "location_ids.is_deleted")
    def _compute_remote(self):
        for rec in self:
            live = rec.location_ids.filtered(lambda loc: loc.remote_present and not loc.is_deleted)
            rec.remote_available = bool(live)
            rec.is_read = bool(live) and all(live.mapped("is_seen"))
            rec.is_flagged = any(live.mapped("is_flagged"))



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
