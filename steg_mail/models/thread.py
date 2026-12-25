from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

from ..services.mime import thread_tokens


class MailThread(models.Model):
    _name = "steg.mail.thread"
    _description = "Account-scoped mail conversation"
    _order = "id desc"

    account_id = fields.Many2one("steg.mail.account", required=True, index=True, ondelete="cascade")
    name = fields.Char(required=True, default="(No subject)")
    message_ids = fields.One2many("steg.mail.message", "thread_id")
    merged_into_id = fields.Many2one("steg.mail.thread", index=True, copy=False, ondelete="restrict")

    @api.constrains("merged_into_id", "account_id")
    def _check_alias_account(self):
        for rec in self:
            if rec.merged_into_id and (rec.merged_into_id == rec or rec.merged_into_id.account_id != rec.account_id):
                raise ValidationError(_("A conversation alias must remain in the same mailbox."))

    def _merge_into(self, target):
        self = self.sudo()
        target = target.sudo()
        target.ensure_one()
        for other in self - target:
            if other.account_id != target.account_id:
                raise ValidationError(_("Conversations from different accounts cannot be merged."))
            self.env["steg.mail.message"].sudo().search([("thread_id", "=", other.id)]).write({"thread_id": target.id})
            self.env["steg.mail.thread.identifier"].sudo().search([("thread_id", "=", other.id)]).write({"thread_id": target.id})
            self.env["steg.mail.thread"].sudo().search([("merged_into_id", "=", other.id)]).write({"merged_into_id": target.id})
            other.merged_into_id = target


class MailThreadIdentifier(models.Model):
    _name = "steg.mail.thread.identifier"
    _description = "Account-scoped RFC message identifier"
    _sql_constraints = [("account_token_unique", "unique(account_id, token)", "Message identifier already indexed.")]

    account_id = fields.Many2one("steg.mail.account", required=True, ondelete="cascade", index=True)
    token = fields.Char(required=True, index=True)
    thread_id = fields.Many2one("steg.mail.thread", required=True, ondelete="cascade", index=True)

    @api.constrains("account_id", "thread_id")
    def _check_account(self):
        for rec in self:
            if rec.account_id != rec.thread_id.account_id:
                raise ValidationError(_("Message identifiers may not cross mailbox boundaries."))


class MailMessageThread(models.Model):
    _inherit = "steg.mail.message"

    thread_id = fields.Many2one("steg.mail.thread", index=True, copy=False, ondelete="restrict")
    merged_into_id = fields.Many2one("steg.mail.message", index=True, readonly=True, copy=False, ondelete="restrict")
    content_sha256 = fields.Char(index=True, copy=False, readonly=True)

    @api.constrains("thread_id", "merged_into_id", "account_id")
    def _check_thread_account(self):
        for rec in self:
            if rec.thread_id and rec.thread_id.account_id != rec.account_id:
                raise ValidationError(_("A message must belong to a conversation in its own mailbox."))
            if rec.merged_into_id and (rec.merged_into_id == rec or rec.merged_into_id.account_id != rec.account_id):
                raise ValidationError(_("A message alias must remain in the same mailbox."))

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records.sudo()._assign_threads()
        return records

    def _assign_threads(self):
        Thread = self.env["steg.mail.thread"].sudo()
        Identifier = self.env["steg.mail.thread.identifier"].sudo()
        for message in self.sudo().filtered(lambda m: not m.thread_id):
            tokens = thread_tokens(message.references_header, message.in_reply_to, message.message_id_header)
            matches = Identifier.search([("account_id", "=", message.account_id.id), ("token", "in", tokens)]) if tokens else Identifier.browse()
            threads = matches.mapped("thread_id").sorted("id")
            if threads:
                thread = threads[0]
                (threads - thread)._merge_into(thread)
            else:
                thread = Thread.create({"account_id": message.account_id.id, "name": message.subject or _("(No subject)")})
            existing = set(matches.mapped("token"))
            missing = [{"account_id": message.account_id.id, "thread_id": thread.id, "token": token}
                       for token in tokens if token not in existing]
            if missing:
                Identifier.create(missing)
            message.thread_id = thread

    def _canonical(self):
        self.ensure_one()
        self.check_access("read")
        record = self
        visited = set()
        while record.merged_into_id:
            if record.id in visited:
                raise ValidationError(_("Invalid message alias."))
            visited.add(record.id)
            record = record.merged_into_id
            record.check_access("read")
        return record
