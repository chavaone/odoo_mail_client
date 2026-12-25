from odoo import api, models


class MailChatterClient(models.Model):
    _inherit = "steg.mail.message"

    @api.model
    def mailbox_message(self, message_id, refresh=False):
        result = super().mailbox_message(message_id, refresh=refresh)
        result["document_context"] = self.env["steg.mail.document.link"]._client_link_info(
            self._client_record(result["id"]))
        return result
