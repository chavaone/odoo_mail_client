"""Private preference + notification queue. The Odoo bus carries only a wake-up."""
from collections import Counter
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

USER = "steg_mail.group_steg_mail_user"
EVENT = "steg_mail_notify/new"


class Preference(models.Model):
    _name = "steg.mail.notify.preference"
    _description = "Private mailbox notification preference"
    _sql_constraints = [("one_pref", "unique(user_id, account_id)", "Notification preference already exists.")]

    user_id = fields.Many2one("res.users", required=True, index=True, ondelete="cascade")
    account_id = fields.Many2one("steg.mail.account", required=True, index=True, ondelete="cascade")
    enabled = fields.Boolean(default=True)

    @api.model
    def notification_preferences(self):
        accounts = self.env["steg.mail.message"]._client_accounts()
        enabled = set(self.sudo().search([("user_id", "=", self.env.uid), ("enabled", "=", True),
                                           ("account_id", "in", accounts.ids)]).mapped("account_id").ids)
        return [{"id": a.id, "name": a.name, "email": a.email, "enabled": a.id in enabled} for a in accounts]

    @api.model
    def notification_set(self, account_id, enabled):
        if type(account_id) is not int or type(enabled) is not bool:
            raise AccessError(_("Invalid notification preference."))
        accounts = self.env["steg.mail.message"]._client_accounts()
        if account_id not in accounts.ids:
            raise AccessError(_("Mailbox unavailable."))
        # Serialize per-user preference writes, including different tabs.
        self.env.cr.execute("SELECT id FROM res_users WHERE id=%s FOR UPDATE", (self.env.uid,))
        row = self.sudo().search([("user_id", "=", self.env.uid), ("account_id", "=", account_id)], limit=1)
        if row:
            row.enabled = enabled
        elif enabled:
            self.sudo().create({"user_id": self.env.uid, "account_id": account_id, "enabled": True})
        if not enabled:
            self.env["steg.mail.notify.notice"].sudo().search([
                ("user_id", "=", self.env.uid), ("account_id", "=", account_id), ("consumed", "=", False)
            ]).write({"consumed": True})
        return True

    @api.model
    def notification_open(self, account_id):
        if type(account_id) is not int or account_id not in self.env["steg.mail.message"]._client_accounts().ids:
            raise AccessError(_("Mailbox unavailable."))
        return {"type": "ir.actions.client", "tag": "steg_mail.mail_client", "name": _("Mail"),
                "target": "current", "params": {"account_id": account_id}}


class Notice(models.Model):
    _name = "steg.mail.notify.notice"
    _description = "Private new Inbox notification"
    _sql_constraints = [("one_notice", "unique(user_id, location_id)", "This user has already been notified.")]

    user_id = fields.Many2one("res.users", required=True, index=True, ondelete="cascade")
    account_id = fields.Many2one("steg.mail.account", required=True, index=True, ondelete="cascade")
    location_id = fields.Many2one("steg.mail.message.location", required=True, index=True, ondelete="cascade")
    consumed = fields.Boolean(default=False, index=True)

    @api.model
    def notification_consume(self):
        if not self.env.user.has_group(USER):
            return []
        accounts = self.env["steg.mail.message"]._client_accounts()
        enabled = self.env["steg.mail.notify.preference"].sudo().search([
            ("user_id", "=", self.env.uid), ("enabled", "=", True), ("account_id", "in", accounts.ids)
        ]).mapped("account_id").ids
        if not enabled:
            return []
        cutoff = fields.Datetime.now() - timedelta(hours=24)
        # One tab consumes each notice. Recheck both membership and opt-in
        # before returning even the account label or count.
        self.env.cr.execute("""
            SELECT id FROM steg_mail_notify_notice
             WHERE user_id = %s AND account_id = ANY(%s) AND consumed = false AND create_date >= %s
             ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 500
        """, (self.env.uid, enabled, cutoff))
        rows = self.sudo().browse([r[0] for r in self.env.cr.fetchall()])
        muted = set(self.env["steg.mail.thread.preference"].sudo().search([
            ("user_id","=",self.env.uid),("muted","=",True),("account_id","in",accounts.ids)]).thread_id.ids)
        counts = Counter(row.account_id.id for row in rows if row.location_id.message_id.thread_id.id not in muted)
        rows.write({"consumed": True})
        return [{"account_id": a.id, "name": a.name, "count": counts[a.id]}
                for a in accounts if counts[a.id]]

    @api.autovacuum
    def _gc_notices(self):
        cutoff = fields.Datetime.now() - timedelta(days=2)
        self.sudo().search([("create_date", "<", cutoff)], limit=5000).unlink()


class Folder(models.Model):
    _inherit = "steg.mail.folder"

    def _steg_new_inbox_locations(self, locations):
        result = super()._steg_new_inbox_locations(locations)
        account = self.account_id.sudo()
        eligible = locations.filtered(lambda loc: not loc.is_seen and not loc.is_deleted)
        if not eligible:
            return result
        preferences = self.env["steg.mail.notify.preference"].sudo().search([
            ("account_id", "=", account.id), ("enabled", "=", True), ("user_id.active", "=", True)])
        member_ids = set(account.access_ids.mapped("user_id").ids)
        Notice = self.env["steg.mail.notify.notice"].sudo()
        values, users = [], self.env["res.users"].sudo().browse()
        allowed = preferences.mapped("user_id").filtered(
            lambda u: u.id in member_ids and u.with_user(u).has_group(USER))
        existing = {(row.user_id.id, row.location_id.id) for row in Notice.search([
            ("user_id", "in", allowed.ids), ("location_id", "in", eligible.ids)])} if allowed else set()
        muted = {(r.user_id.id,r.thread_id.id) for r in self.env["steg.mail.thread.preference"].sudo().search([
            ("user_id","in",allowed.ids),("thread_id","in",eligible.message_id.thread_id.ids),("muted","=",True)])}
        for user in allowed:
            additions = [{"user_id": user.id, "account_id": account.id, "location_id": loc.id}
                         for loc in eligible if (user.id, loc.id) not in existing and (user.id,loc.message_id.thread_id.id) not in muted]
            if additions:
                values.extend(additions)
                users |= user
        if values:
            Notice.create(values)
            for user in users:
                # The authenticated partner channel is already subscribed by Odoo.
                # No subject, sender, mailbox ID or count is in the event.
                self.env["bus.bus"]._sendone(user.partner_id, EVENT, {})
        return result
