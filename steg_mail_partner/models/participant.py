from odoo import api, fields, models

from .address import extract_addresses


class MailParticipant(models.Model):
    _name = "steg.mail.participant"
    _description = "Indexed mail participant"
    _order = "role, id"
    _sql_constraints = [
        ("message_role_address_unique", "unique(message_id, role, address)", "Participant already indexed."),
    ]

    message_id = fields.Many2one("steg.mail.message", required=True, index=True, ondelete="cascade")
    account_id = fields.Many2one(related="message_id.account_id", store=True, index=True)
    role = fields.Selection([("from", "From"), ("to", "To"), ("cc", "Cc")], required=True, index=True)
    address = fields.Char(required=True, index=True)


class MailPartnerLink(models.Model):
    _name = "steg.mail.partner.link"
    _description = "Private explicit mail-to-contact association"
    _sql_constraints = [
        ("message_partner_unique", "unique(message_id, partner_id)", "This contact is already associated."),
    ]

    message_id = fields.Many2one("steg.mail.message", required=True, index=True, ondelete="cascade")
    account_id = fields.Many2one(related="message_id.account_id", store=True, index=True)
    partner_id = fields.Many2one("res.partner", required=True, index=True, ondelete="cascade")


class MailMessageParticipant(models.Model):
    _inherit = "steg.mail.message"

    steg_mail_participant_ids = fields.One2many("steg.mail.participant", "message_id", copy=False)
    steg_mail_participants_indexed = fields.Boolean(default=False, copy=False, index=True, readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        messages = super().create(vals_list)
        messages.sudo()._steg_mail_index_participants()
        return messages

    def _steg_mail_index_participants(self):
        Participant = self.env["steg.mail.participant"].sudo()
        messages = self.sudo().filtered(lambda message: not message.steg_mail_participants_indexed)
        values = []
        for message in messages:
            for field, role in (("email_from", "from"), ("email_to", "to"), ("email_cc", "cc")):
                values.extend({"message_id": message.id, "role": role, "address": address}
                              for address in extract_addresses(message[field]))
        if values:
            Participant.create(values)
        messages.write({"steg_mail_participants_indexed": True})
