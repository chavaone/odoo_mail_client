from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

ADMIN = "steg_mail.group_steg_mail_admin"


class MailDocumentPolicy(models.Model):
    _name = "steg.mail.document.policy"
    _description = "Allowed chatter document model"
    _order = "id"
    _rec_name = "model_id"
    _sql_constraints = [("model_unique", "unique(model_id)", "This model is already configured.")]

    model_id = fields.Many2one("ir.model", required=True, ondelete="restrict")
    model_name = fields.Char(related="model_id.model", readonly=True)
    active = fields.Boolean(default=True)
    allow_conversation = fields.Boolean(default=True, string="Allow conversation links",
                                        help="New indexed messages belonging to a linked conversation appear automatically.")
    auto_contact = fields.Boolean(default=False, string="Show contact history automatically",
                                  help="Only for res.partner with STEG Mail Contacts installed. Also enable it in each mailbox.")

    @api.constrains("model_id", "auto_contact")
    def _check_model(self):
        for rec in self:
            name = rec.model_id.model
            if (name not in self.env or self.env[name].is_transient() or not self.env[name]._auto
                    or "message_ids" not in self.env[name]._fields or not hasattr(self.env[name], "message_post")):
                raise ValidationError(_("Choose an installed persistent model with a chatter."))
            if rec.auto_contact and name != "res.partner":
                raise ValidationError(_("Automatic contact history is only available for contacts."))

    def write(self, vals):
        self.check_access("write")
        if "model_id" in vals:
            for rec in self:
                if vals["model_id"] != rec.model_id.id and self.env["steg.mail.document.link"].sudo().search_count([
                        ("policy_id", "=", rec.id)]):
                    raise UserError(_("Archive this configuration instead of changing its document model."))
        return super().write(vals)


class AccountChatter(models.Model):
    _inherit = "steg.mail.account"

    chatter_auto_contact = fields.Boolean(default=False, groups=ADMIN, string="Automatic contact history in chatter",
                                         help="Requires the Contacts addon and an enabled contact policy.")
