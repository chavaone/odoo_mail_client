import os
import logging
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.addons.steg_mail.services import imap_readonly as transport
from odoo.addons.steg_mail_send.services import imap_write
from ..services import matching

_logger = logging.getLogger(__name__)


class Folder(models.Model):
    _inherit = "steg.mail.folder"

    def _steg_new_inbox_locations(self, locations):
        result = super()._steg_new_inbox_locations(locations)
        account = self.account_id.sudo()
        if account.rules_enabled and self.env["steg.mail.rule"].sudo().search_count([
                ("account_id", "=", account.id), ("active", "=", True)], limit=1):
            Job = self.env["steg.mail.rule.job"].sudo()
            existing = Job.search([("location_id", "in", locations.ids), ("run_key", "=", "arrival")]).mapped("location_id").ids
            vals = [{"location_id": loc.id, "account_id": account.id} for loc in locations if loc.id not in existing]
            if vals:
                Job.create(vals)
        return result


class RuleJob(models.Model):
    _name = "steg.mail.rule.job"
    _description = "Automatic rule execution"
    _order = "id desc"
    _sql_constraints = [("one_arrival", "unique(location_id, run_key)", "This rule operation has already been processed.")]

    account_id = fields.Many2one("steg.mail.account", required=True, index=True, ondelete="cascade")
    location_id = fields.Many2one("steg.mail.message.location", required=True, index=True, ondelete="cascade")
    run_key = fields.Char(required=True, default="arrival", index=True)
    manual_rule_id = fields.Many2one("steg.mail.rule", ondelete="restrict")
    state = fields.Selection([("pending", "Pending"), ("processing", "Processing / verify if interrupted"),
                              ("done", "Done"), ("partial", "Local actions processed; remote actions skipped"), ("skipped", "Skipped"), ("failed", "Failed"),
                              ("uncertain", "Uncertain")], default="pending", required=True, index=True)
    matched = fields.Char()
    diagnostic = fields.Char()
    local_result = fields.Char()

    def init(self):
        super().init()
        self.env.cr.execute("""CREATE INDEX IF NOT EXISTS steg_mail_rule_job_pending_idx
            ON steg_mail_rule_job (write_date, id) WHERE state='pending'""")

    @api.model
    def _cron_process(self):
        if os.environ.get("STEG_MAIL_ALLOWED_DB") != self.env.cr.dbname:
            return
        # An interrupted claim is never retried, and becomes visibly uncertain.
        expired = self.sudo().search([("state", "=", "processing"),
            ("write_date", "<", fields.Datetime.now() - timedelta(hours=2))], limit=100)
        expired.write({"state": "uncertain", "diagnostic": _("Interrupted job; verify on server before retrying.")})
        # A persistent claim prevents a crash after a MOVE from redoing it.
        for _index in range(10):
            self.env.cr.execute("SELECT id FROM steg_mail_rule_job WHERE state='pending' ORDER BY write_date, id FOR UPDATE SKIP LOCKED LIMIT 1")
            found = self.env.cr.fetchone()
            if not found:
                return
            row = self.sudo().browse(found[0])
            row.state = "processing"
            self.env.cr.commit()
            try:
                row.invalidate_recordset()
                with self.env.cr.savepoint():
                    completed = row._process()
                if not completed:
                    # Busy before network operations: safe to retry later.
                    row.state = "pending"
                    self.env.cr.commit()
                    return
            except Exception:
                # A crash or error might occur after an acknowledged remote
                # change. Never blindly repeat the job.
                _logger.warning("STEG Mail automatic rule job %s requires manual verification", row.id)
                row.write({"state": "uncertain", "diagnostic": _("Unexpected failure; verify the remote mailbox before retrying.")})
            self.env.cr.commit()

    def _process(self):
        self.ensure_one()
        account, loc = self.account_id, self.location_id
        if (not account.active or not account.sync_enabled or not account.rules_enabled
                or loc.account_id != account or not loc.remote_present or loc.is_deleted or not loc.folder_id.is_inbox or not loc.folder_id.present
                or loc.folder_id.uidvalidity != loc.uidvalidity):
            self.write({"state": "skipped", "diagnostic": _("Rule processing disabled or source no longer current.")})
            return True
        if not account._lock():
            return False
        matches = []
        rules = self.env["steg.mail.rule"].sudo().search([("account_id", "=", account.id), ("active", "=", True)], order="sequence, id", limit=100)
        if self.manual_rule_id:
            rules = self.manual_rule_id.filtered(lambda rule:rule.active and rule.account_id==account)
        for rule in rules:
            if not rule._actor_authorized():
                continue
            try:
                caller = rule.with_user(rule.actor_id)
                msg = loc.message_id.with_user(rule.actor_id)
                msg.check_access("read")
                if caller._match(msg):
                    action = rule._action_values()
                    matches.append(action)
                    if action["move"] or action["stop"]:
                        break
            except (AccessError, UserError):
                continue
        plan = matching.plan_actions(matches)
        self.matched = ", ".join(plan["matched"])[:1000]
        if not matches:
            self.write({"state": "skipped", "diagnostic": _("No authorized rule matched.")})
            return True
        remote_requested = plan["seen"] is not None or plan["star"] is not None or bool(plan["move"])
        local_actions = plan["classifications"]
        destination = self.env["steg.mail.folder"].sudo().browse(plan["move"]).exists() if plan["move"] and account.imap_write_enabled else False
        if plan["move"] and account.imap_write_enabled and (not destination or destination.account_id != account or destination.is_inbox
                             or not destination.present or not destination.selectable):
            self.write({"state": "failed", "diagnostic": _("Destination folder unavailable. No action performed.")})
            return True
        thread = loc.message_id._canonical().thread_id
        if local_actions:
            try:
                # Validate all planned local actions before changing anything.
                if not thread:
                    raise UserError(_("Conversation unavailable."))
                for action in local_actions:
                    thread._steg_apply_classification(**action, validate_only=True)
                with self.env.cr.savepoint():
                    changed = sum(thread._steg_apply_classification(**action) for action in local_actions)
                self.local_result = _("Processed %(n)s local classification action(s); %(changed)s changed values.",
                                      n=len(local_actions), changed=changed)
            except (AccessError, UserError):
                self.write({"state": "failed", "diagnostic": _("Local classification authorization or configuration changed. No action performed.")})
                return True
        if not remote_requested:
            self.state = "done"
            return True
        if not account.imap_write_enabled:
            self.write({"state":"partial" if local_actions else "skipped",
                        "diagnostic": _("IMAP writing is disabled; remote actions skipped.")})
            return True
        # Each operation verifies UIDVALIDITY and UID. Only the supported
        # allowlisted flags and UID MOVE are used. No permanent deletion.
        attempted = False
        try:
            with account._connection() as session:
                writer = imap_write.SelectedMailbox(session)
                for flag, value in (("Seen", plan["seen"]), ("Flagged", plan["star"])):
                    if value is not None:
                        uid, previous = writer.prepare(loc.folder_id.wire_key, loc.uidvalidity, loc.uid)
                        attempted = attempted or previous.get("is_seen" if flag == "Seen" else "is_flagged") != value
                        updates = writer.flag(uid, previous, flag, value)
                        changes = {key: val for key, val in updates.items() if loc[key] != val}
                        if changes:
                            loc.write(changes)
                if destination:
                    uid, _previous = writer.prepare(loc.folder_id.wire_key, loc.uidvalidity, loc.uid)
                    if not writer.supports_move():
                        raise transport.MailError("Server does not support UID MOVE.")
                    attempted = True
                    writer.move(uid, destination.wire_key)
                    loc.remote_present = False
                    destination.last_attempt = False
            self.state = "done"
        except transport.MailError as exc:
            self.write({"state": "uncertain" if attempted else "partial" if local_actions else "failed", "diagnostic": str(exc)})
        return True
