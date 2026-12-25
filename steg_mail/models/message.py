import logging
import imaplib
from datetime import timedelta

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
    is_archive = fields.Boolean()
    is_trash = fields.Boolean()
    is_special = fields.Boolean()
    sync_enabled = fields.Boolean(default=False)
    uidvalidity = fields.Char(readonly=True, groups=ADMIN)
    baseline_uid = fields.Char(readonly=True, default="0000000000", groups=ADMIN)
    flag_cursor = fields.Char(default="0000000000", readonly=True, groups=ADMIN)
    incremental_uid = fields.Char(readonly=True, groups=ADMIN)
    backfill_uid = fields.Char(readonly=True, groups=ADMIN)
    backfill_pending = fields.Boolean(default=True, readonly=True, groups=ADMIN)
    backfill_turn = fields.Boolean(default=True, readonly=True, groups=ADMIN)
    indexed_since = fields.Date(readonly=True, groups=ADMIN)
    last_reconcile = fields.Datetime(readonly=True, groups=ADMIN)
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
                        "flag_cursor": "0000000000", "incremental_uid": uid_string(max(remote, default=0)),
                        "backfill_uid": uid_string(0), "backfill_pending": True,
                        "last_reconcile": False, "indexed_since": False})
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
        scope = [("folder_id", "=", self.id), ("uidvalidity", "=", validity)]
        now = fields.Datetime.now()
        baseline = int(self.baseline_uid or 0)
        high = int(self.incremental_uid or baseline)
        old = int(self.backfill_uid or 0)
        pending = self.backfill_pending
        due = (not self.last_reconcile or self.last_reconcile <= now - timedelta(hours=24)
               or self.indexed_since != since or self.incremental_uid is False)
        if due:
            # One complete inventory per day (or after a date/generation change).
            # This also repairs gaps left by old releases or interrupted fetches.
            if remote is None:
                remote = session.search()
            eligible = (session.search(since) & remote) | {u for u in remote if u > baseline}
            locations = Location.search(scope)
            known = {int(loc.uid): loc for loc in locations}
            locations.filtered(lambda loc: loc.remote_present and int(loc.uid) not in remote).write({"remote_present": False})
            locations.filtered(lambda loc: not loc.remote_present and int(loc.uid) in remote).write({"remote_present": True})
            missing = eligible - known.keys()
            historical = {u for u in missing if u <= baseline}
            recent = {u for u in missing if u > baseline}
            old = min(historical) - 1 if historical else baseline
            high = min(recent) - 1 if recent else max(baseline, max(remote, default=0))
            pending = bool(historical)
            self.write({"last_reconcile": now, "indexed_since": since})
        else:
            recent = session.search_range(high + 1)
            historical = session.search_range(old + 1, baseline, since) if pending else set()

        # New arrivals get priority, but historical backfill is never starved.
        recent = sorted(recent)
        historical = sorted(historical)
        reserve = min(len(historical), max(1, batch // 3)) if batch > 1 else (
            1 if historical and (not recent or self.backfill_turn) else 0)
        new_uids = recent[:batch - reserve]
        old_uids = historical[:batch - len(new_uids)]
        chosen = new_uids + old_uids
        known = {int(loc.uid): loc for loc in Location.search(scope + [("uid", "in", [uid_string(u) for u in chosen])])}
        # A previously indexed UID returned by SEARCH is still the same message
        # in this generation. Revive only the location confirmed by that search.
        Location.browse([l.id for l in known.values() if not l.remote_present]).write({"remote_present": True})
        missing = [u for u in chosen if u not in known]
        new_count, fetched = self._index_headers(session, validity, missing, known)
        complete = set(known) | fetched

        # Advance only through successfully indexed candidates. Never skip a
        # FETCH gap: the next SEARCH can confirm the UID has disappeared.
        def advance(cursor, candidates):
            for uid in candidates:
                if uid not in complete:
                    break
                cursor = uid
            return cursor
        high = advance(high, new_uids)
        old = advance(old, old_uids)
        remaining_old = [u for u in historical if u > old]
        remaining_new = [u for u in recent if u > high]
        pending = bool(remaining_old)

        # Refresh flags on a bounded rotating window instead of loading every
        # location. Confirm disappearing UIDs with an explicit read-only SEARCH.
        live = scope + [("remote_present", "=", True)]
        cursor = self.flag_cursor or uid_string(0)
        window = Location.search(live + [("uid", ">", cursor)], order="uid", limit=batch)
        if len(window) < batch:
            window |= Location.search(live + [("uid", "<=", cursor)], order="uid", limit=batch - len(window))
        by_uid = {int(loc.uid): loc for loc in window}
        updates = session.flags(list(by_uid))
        for uid, vals in updates.items():
            loc = by_uid[uid]
            changes = {key: value for key, value in vals.items() if loc[key] != value}
            if changes:
                loc.write(changes)
        absent = set(by_uid) - updates.keys()
        if absent:
            absent -= session.search_exact(absent)
            Location.browse([by_uid[u].id for u in absent]).write({"remote_present": False})
        # Index attachment hints in small batches as flags rotate, including
        # existing mail. Unsupported metadata never blocks the normal sync.
        if self.account_id.index_attachment_metadata and hasattr(session, "attachment_hints"):
            candidates = (Location.browse([known[u].id for u in fetched if u in known]) | window)
            self._index_attachment_hints(session, candidates)
        self.write({"last_sync": now, "last_error": False,
                    "pending_count": len(remaining_old) + len(remaining_new),
                    "incremental_uid": uid_string(high), "backfill_uid": uid_string(old),
                    "backfill_pending": pending, "backfill_turn": not self.backfill_turn,
                    "flag_cursor": window[-1].uid if window else uid_string(0)})
        return new_count

    def _index_attachment_hints(self, session, locations):
        now = fields.Datetime.now()
        cutoff = now - timedelta(days=7)
        selected = locations.filtered(lambda l: l.remote_present and not l.is_deleted
            and not l.message_id.preview_complete and not l.message_id.attachment_ids
            and l.message_id.attachment_index_state not in ("hint", "confirmed")
            and (not l.message_id.attachment_index_attempt or l.message_id.attachment_index_attempt < cutoff))[:20]
        if not selected:
            return
        selected.mapped("message_id").write({"attachment_index_attempt": now})
        try:
            hints = session.attachment_hints([int(loc.uid) for loc in selected])
        except (transport.MailError, imaplib.IMAP4.error, OSError, UnicodeError):
            return
        for loc in selected:
            if int(loc.uid) in hints:
                parts = hints[int(loc.uid)]
                loc.message_id.write({
                    "attachment_index_state": "hint", "attachment_count_hint": len(parts),
                    "attachment_names_hint": "\n".join(name for name, _mime in parts),
                    "attachment_types_hint": "\n".join(mime for _name, mime in parts),
                })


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
    attachment_index_state = fields.Selection([("unknown", "Unknown"), ("hint", "IMAP metadata"),
        ("confirmed", "Confirmed MIME")], default="unknown", readonly=True, index=True, copy=False)
    attachment_count_hint = fields.Integer(readonly=True, copy=False)
    attachment_names_hint = fields.Text(readonly=True, copy=False)
    attachment_types_hint = fields.Text(readonly=True, copy=False)
    attachment_index_attempt = fields.Datetime(readonly=True, copy=False, groups=ADMIN)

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
