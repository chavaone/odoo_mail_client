import logging
import imaplib
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from ..services import imap_readonly as transport, sync_plan, mime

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
    is_junk = fields.Boolean()
    is_special = fields.Boolean()
    sync_enabled = fields.Boolean(default=False)
    uidvalidity = fields.Char(readonly=True, groups=ADMIN)
    baseline_uid = fields.Char(readonly=True, default="0000000000", groups=ADMIN)
    flag_cursor = fields.Char(default="0000000000", readonly=True, groups=ADMIN)
    incremental_uid = fields.Char(readonly=True, groups=ADMIN)
    backfill_uid = fields.Char(readonly=True, groups=ADMIN)
    backfill_pending = fields.Boolean(default=True, readonly=True, groups=ADMIN)
    scan_turn = fields.Integer(default=0, readonly=True, groups=ADMIN)
    retry_uids = fields.Json(default=lambda self: [], readonly=True, groups=ADMIN)
    retry_count = fields.Integer(readonly=True, groups=ADMIN)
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
                        "last_reconcile": False, "indexed_since": False, "retry_uids": [],
                        "retry_count": 0, "scan_turn": 0})
        return validity, remote

    def _index_headers(self, session, validity, uids, known):
        self.ensure_one()
        Location = self.env["steg.mail.message.location"].sudo()
        Message = self.env["steg.mail.message"].sudo()
        new_data = session.headers(uids)
        updates, new_uids, message_values = {}, [], []
        for uid, (metadata, flags) in sorted(new_data.items()):
            existing = known.get(uid)
            if existing:
                changes = {key: value for key, value in dict(flags, remote_present=True).items()
                           if existing[key] != value}
                if changes:
                    key = tuple(sorted(changes.items()))
                    updates.setdefault(key, []).append(existing.id)
                continue
            vals = dict(metadata, account_id=self.account_id.id)
            vals["size_bytes"] = min(vals["size_bytes"], 2147483647)
            new_uids.append(uid)
            message_values.append(vals)
        for changes, ids in updates.items():
            Location.browse(ids).write(dict(changes))
        messages = Message.create(message_values) if message_values else Message.browse()
        locations = Location.create([
            dict(new_data[uid][1], message_id=message.id, folder_id=self.id,
                 uidvalidity=validity, uid=uid_string(uid), remote_present=True)
            for uid, message in zip(new_uids, messages)
        ]) if messages else Location.browse()
        known.update(zip(new_uids, locations))
        arrivals = Location.browse()
        if self.is_inbox:
            eligible = locations.filtered(lambda loc: int(loc.uid) > int(self.baseline_uid or 0) and not loc.is_deleted)
            reindexed = self._steg_reindexed_arrival_ids(eligible.mapped("message_id"))
            arrivals = eligible.filtered(lambda loc: loc.message_id.id not in reindexed)
        if arrivals:
            try:
                with self.env.cr.savepoint():
                    self._steg_new_inbox_locations(arrivals)
            except Exception:
                # The mailbox index remains available even if an optional
                # downstream automation fails. Do not retry unknown events.
                _logger.warning("STEG Mail post-index event failed for account %s", self.account_id.id)
        return len(new_uids), set(new_data)

    def _steg_reindexed_arrival_ids(self, messages):
        """Conservative event suppression, never message merging.

        Aggregate minimum IDs for all candidates at once instead of a query
        for each new message. Keep the same account/key/size semantics.
        """
        Message = self.env["steg.mail.message"].sudo()
        result = set()
        for field in ("message_id_header", "header_sha256"):
            candidates = messages.filtered(lambda m: bool(m[field]) and (
                field == "message_id_header" or not m.message_id_header))
            if not candidates:
                continue
            groups = Message._read_group([
                ("account_id", "=", self.account_id.id),
                (field, "in", list(set(candidates.mapped(field)))),
                ("size_bytes", "in", list(set(candidates.mapped("size_bytes")))),
            ], [field, "size_bytes"], ["id:min"])
            first = {(key, size): rid for key, size, rid in groups}
            result.update(m.id for m in candidates if first.get((m[field], m.size_bytes), m.id) < m.id)
        return result

    def _steg_new_inbox_locations(self, locations):
        """Extension hook, inside the indexing transaction, for genuinely new UIDs."""
        return None

    def _reconcile_inventory(self, session, remote, scope, since, baseline):
        """Full server inventory only periodically; local updates in pages."""
        Location = self.env["steg.mail.message.location"].sudo()
        remote = session.search() if remote is None else remote
        missing = (session.search(since) & remote) | {u for u in remote if u > baseline}
        cursor = 0
        while True:
            page = Location.search_read(scope + [("id", ">", cursor)], ["uid", "remote_present"],
                                        order="id", limit=2000)
            if not page:
                break
            removed, returned = [], []
            for item in page:
                uid = int(item["uid"])
                missing.discard(uid)
                if item["remote_present"] and uid not in remote:
                    removed.append(item["id"])
                elif not item["remote_present"] and uid in remote:
                    returned.append(item["id"])
            if removed:
                Location.browse(removed).write({"remote_present": False})
            if returned:
                Location.browse(returned).write({"remote_present": True})
            cursor = page[-1]["id"]
        return missing, max(remote, default=0)

    def _sync_folder(self, session, since, batch):
        self.ensure_one()
        Location = self.env["steg.mail.message.location"].sudo()
        validity, remote = self._verify_generation(session)
        scope = [("folder_id", "=", self.id), ("uidvalidity", "=", validity)]
        now = fields.Datetime.now()
        baseline = int(self.baseline_uid or 0)
        high = int(self.incremental_uid or baseline)
        old = int(self.backfill_uid or 0)
        retries = sync_plan.retry_queue(self.retry_uids)
        due = (not self.last_reconcile or self.last_reconcile <= now - timedelta(hours=24)
               or self.indexed_since != since)
        if due:
            missing, remote_max = self._reconcile_inventory(session, remote, scope, since, baseline)
            # Known/vanished/out-of-history gaps no longer need retries.
            retries = [uid for uid in retries if uid in missing]
            untracked = missing - set(retries)
            historical = {u for u in untracked if u <= baseline}
            recent = {u for u in untracked if u > baseline}
            old = min(historical) - 1 if historical else baseline
            high = min(recent) - 1 if recent else max(high, baseline, remote_max)
            recent_end = max(high, baseline, remote_max)
            historical_end = baseline
            self.write({"last_reconcile": now, "indexed_since": since})
        else:
            uidnext = session.uidnext
            upper = uidnext - 1 if type(uidnext) is int else None
            recent_end = sync_plan.scan_end(high, upper, batch)
            recent = session.search_range(high + 1, recent_end)
            historical_end = sync_plan.scan_end(old, baseline, batch) if self.backfill_pending and old < baseline else old
            historical = session.search_range(old + 1, historical_end, since) if old < historical_end else set()

        # One bounded batch shared by new messages, historical UIDs and gaps.
        # A failed header never blocks the rest of the mailbox: it remains in
        # the persistent retry queue until indexed or confirmed absent.
        retry_set = set(retries)
        recent = sorted(set(recent) - retry_set)
        historical = sorted(set(historical) - retry_set)
        chosen, turn = sync_plan.allocate(recent, historical, retries, batch, self.scan_turn)
        attempted_retries = chosen["retry"]
        existing_retries = session.search_exact(attempted_retries) if attempted_retries else set()
        absent_retries = set(attempted_retries) - existing_retries
        requested = chosen["recent"] + chosen["history"] + sorted(existing_retries)
        known = {int(loc.uid): loc for loc in Location.search(scope + [
            ("uid", "in", [uid_string(u) for u in requested])])} if requested else {}
        returned = Location.browse([l.id for l in known.values() if not l.remote_present])
        if returned:
            returned.write({"remote_present": True})
        new_count, fetched = self._index_headers(session, validity, [u for u in requested if u not in known], known)
        complete = set(known) | fetched
        retries = sync_plan.rotate_retries(retries, attempted_retries, complete | absent_retries)
        high = sync_plan.advance(high, recent, chosen["recent"], complete, retries, recent_end)
        old = sync_plan.advance(old, historical, chosen["history"], complete, retries, historical_end)
        pending = old < baseline
        # Lower bound for unseen work: only the current scan windows plus gaps.
        outstanding = len([u for u in recent if u > high]) + len([u for u in historical if u > old]) + len(retries)

        # Refresh flags on a bounded rotating window. Confirm missing FETCH
        # entries by exact SEARCH, never infer deletions from a partial response.
        live = scope + [("remote_present", "=", True)]
        cursor = self.flag_cursor or uid_string(0)
        window = Location.search(live + [("uid", ">", cursor)], order="uid", limit=batch)
        if len(window) < batch:
            window |= Location.search(live + [("uid", "<=", cursor)], order="uid", limit=batch - len(window))
        by_uid = {int(loc.uid): loc for loc in window}
        updates = session.flags(list(by_uid))
        changed = {}
        for uid, vals in updates.items():
            loc = by_uid[uid]
            changes = tuple(sorted((key, value) for key, value in vals.items() if loc[key] != value))
            if changes:
                changed.setdefault(changes, []).append(loc.id)
        for changes, ids in changed.items():
            Location.browse(ids).write(dict(changes))
        absent = set(by_uid) - updates.keys()
        if absent:
            absent -= session.search_exact(absent)
            Location.browse([by_uid[u].id for u in absent]).write({"remote_present": False})
        if self.account_id.index_attachment_metadata:
            candidates = (Location.browse([known[u].id for u in fetched if u in known]) | window)
            self._index_attachment_hints(session, candidates)
        if self.account_id.index_message_bodies:
            self._index_recent_bodies(session, validity, now)
        self.write({"last_sync": now, "last_error": _("Some message headers await retry.") if retries else False,
                    "pending_count": outstanding, "retry_count": len(retries), "retry_uids": retries,
                    "incremental_uid": uid_string(high), "backfill_uid": uid_string(old),
                    "backfill_pending": pending, "scan_turn": turn,
                    "flag_cursor": window[-1].uid if window else uid_string(0)})
        return new_count

    def _index_recent_bodies(self, session, validity, now):
        """Opt-in bounded background search index using PEEK and existing cache expiry."""
        from .payload import _inspect_safely
        from odoo.exceptions import UserError
        account=self.account_id
        limit=account.max_preview_mb*1024*1024
        cutoff=now-timedelta(days=account.cache_days)
        locations=self.env["steg.mail.message.location"].sudo().search([
            ("folder_id","=",self.id),("uidvalidity","=",validity),("remote_present","=",True),("is_deleted","=",False),
            ("message_id.merged_into_id","=",False),("message_id.preview_complete","=",False),
            ("message_id.message_date",">=",cutoff),("message_id.size_bytes","<=",limit),
            "|",("message_id.body_index_attempt","=",False),("message_id.body_index_attempt","<",now-timedelta(days=1)),
        ],order="uid desc",limit=2)
        for loc in locations:
            message=loc.message_id._canonical()
            if message.preview_complete:
                continue
            message.body_index_attempt=now
            try:
                with self.env.cr.savepoint():
                    raw=session.fetch_raw(int(loc.uid),limit,message.size_bytes)
                    message._apply_payload(_inspect_safely(raw))
            except (transport.MailError,UserError,imaplib.IMAP4.error,OSError,UnicodeError):
                # Search caching is best effort, never blocks header synchronization.
                continue

    def _index_attachment_hints(self, session, locations):
        now = fields.Datetime.now()
        cutoff = now - timedelta(days=7)
        selected = locations.filtered(lambda l: l.remote_present and not l.is_deleted
            and not l.message_id.preview_complete and not l.message_id.attachment_count_actual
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
    list_id = fields.Char(index=True)
    list_unsubscribe = fields.Char(prefetch=False)
    message_id_header = fields.Char(index=True, copy=False)
    in_reply_to = fields.Char(copy=False)
    references_header = fields.Text(copy=False, prefetch=False)
    header_sha256 = fields.Char(index=True, copy=False)
    message_date = fields.Datetime(index=True)
    size_bytes = fields.Integer()
    location_ids = fields.One2many("steg.mail.message.location", "message_id", string="IMAP locations")
    remote_available = fields.Boolean(compute="_compute_remote", store=True, index=True)
    is_read = fields.Boolean(compute="_compute_remote", store=True, index=True)
    is_flagged = fields.Boolean(compute="_compute_remote", store=True, index=True)
    preview_text = fields.Text(readonly=True, copy=False, prefetch=False)
    preview_snippet = fields.Char(compute="_compute_preview_snippet", store=True, copy=False)

    @api.depends("preview_text")
    def _compute_preview_snippet(self):
        for rec in self:
            rec.preview_snippet = mime.preview_snippet(rec.preview_text)

    body_index_attempt = fields.Datetime(readonly=True, copy=False, index=True, groups=ADMIN)
    preview_cached_at = fields.Datetime(readonly=True, copy=False, index=True)
    attachment_index_state = fields.Selection([("unknown", "Unknown"), ("hint", "IMAP metadata"),
        ("confirmed", "Confirmed MIME")], default="unknown", readonly=True, index=True, copy=False)
    attachment_count_hint = fields.Integer(readonly=True, copy=False)
    attachment_names_hint = fields.Text(readonly=True, copy=False, prefetch=False)
    attachment_types_hint = fields.Text(readonly=True, copy=False, prefetch=False)
    attachment_index_attempt = fields.Datetime(readonly=True, copy=False, groups=ADMIN)

    def init(self):
        super().init()
        self.env.cr.execute("""CREATE INDEX IF NOT EXISTS steg_mail_message_account_date_idx
            ON steg_mail_message (account_id, message_date DESC, id DESC) WHERE merged_into_id IS NULL""")
        self.env.cr.execute("""CREATE INDEX IF NOT EXISTS steg_mail_message_account_thread_date_idx
            ON steg_mail_message (account_id, thread_id, message_date DESC, id DESC) WHERE merged_into_id IS NULL""")
        self.env.cr.execute("""CREATE INDEX IF NOT EXISTS steg_mail_message_account_header_hash_size_idx
            ON steg_mail_message (account_id, header_sha256, size_bytes, id)""")
        self.env.cr.execute("""CREATE INDEX IF NOT EXISTS steg_mail_message_account_digest_idx
            ON steg_mail_message (account_id, content_sha256, id) WHERE merged_into_id IS NULL""")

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

    def init(self):
        super().init()
        self.env.cr.execute("""CREATE INDEX IF NOT EXISTS steg_mail_location_folder_generation_live_idx
            ON steg_mail_message_location (folder_id, uidvalidity, remote_present, uid)""")
        self.env.cr.execute("""CREATE INDEX IF NOT EXISTS steg_mail_location_folder_unread_idx
            ON steg_mail_message_location (folder_id, remote_present, is_deleted, is_seen, message_id)""")

    @api.constrains("message_id", "folder_id")
    def _check_account(self):
        for rec in self:
            if rec.message_id.account_id != rec.folder_id.account_id:
                raise ValidationError(_("A message and its location must belong to the same account."))
