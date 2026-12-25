"""Advisory composer presence; contains no recipient, draft or message body."""
import uuid
from datetime import timedelta
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

TTL = 90


class Presence(models.Model):
    _name = "steg.mail.compose.presence"
    _description = "Temporary reply composer presence"
    _sql_constraints = [("owner_token", "unique(user_id, token)", "Composer session already exists.")]
    user_id = fields.Many2one("res.users", required=True, index=True, ondelete="cascade")
    thread_id = fields.Many2one("steg.mail.thread", required=True, index=True, ondelete="cascade")
    account_id = fields.Many2one(related="thread_id.account_id", store=True, index=True)
    token = fields.Char(required=True)
    expires_at = fields.Datetime(required=True, index=True)

    @api.model
    def _cron_cleanup(self):
        self.sudo().search([("expires_at", "<=", fields.Datetime.now())], limit=2000).unlink()


class Thread(models.Model):
    _inherit = "steg.mail.thread"

    def _steg_merge_extra(self, other, target):
        super()._steg_merge_extra(other, target)
        self.env["steg.mail.compose.presence"].sudo().search([("thread_id", "=", other.id)]).write({"thread_id": target.id})


class Client(models.Model):
    _inherit = "steg.mail.message"

    @api.model
    def compose_reply_presence(self, message_id, token, action="ping"):
        if not isinstance(token, str):
            raise UserError(_("Invalid composer session."))
        try:
            if str(uuid.UUID(token)) != token:
                raise ValueError
        except ValueError:
            raise UserError(_("Invalid composer session.")) from None
        Presence = self.env["steg.mail.compose.presence"].sudo()
        owned = Presence.search([("user_id", "=", self.env.uid), ("token", "=", token)], limit=1)
        if action == "leave":
            # A user may remove its own lease after permission revocation.
            owned.unlink()
            return {"others": []}
        if action != "ping":
            raise UserError(_("Invalid presence action."))
        source = self._client_record(message_id, editing=True)
        self.env["steg.mail.outbox"]._account(source.account_id.id)
        thread = source.thread_id
        if not thread:
            raise UserError(_("Conversation unavailable."))
        now = fields.Datetime.now()
        if owned and owned.account_id != source.account_id:
            raise AccessError(_("Composer session unavailable."))
        vals = {"thread_id": thread.id, "expires_at": now + timedelta(seconds=TTL)}
        if owned:
            owned.write(vals)
        else:
            if Presence.search_count([("user_id", "=", self.env.uid), ("expires_at", ">", now)]) >= 30:
                raise UserError(_("Too many active reply composers."))
            Presence.create(dict(vals, user_id=self.env.uid, token=token))
        # Include aliases from a concurrent merge. The owner's permissions and
        # all other active editors are checked again every time.
        thread_ids = [thread.id] + self.env["steg.mail.thread"].sudo().search([("merged_into_id", "=", thread.id)]).ids
        eligible = source.account_id._steg_responsibles()
        others = Presence.search([("thread_id", "in", thread_ids), ("expires_at", ">", now),
                                  ("user_id", "!=", self.env.uid), ("user_id", "in", eligible.ids)]).mapped("user_id")
        return {"others": [{"id": u.id, "name": u.name} for u in others]}
