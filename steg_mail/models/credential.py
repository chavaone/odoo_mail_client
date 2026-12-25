from odoo import fields, models


class MailCredential(models.Model):
    """Private encrypted credential storage. No ACL, menu or public relations.

    Only server-side mail account methods use this model with sudo.
    """
    _name = "steg.mail.account.credential"
    _description = "Private encrypted mailbox credential"
    _sql_constraints = [
        ("account_protocol_unique", "unique(account_id, protocol)", "One credential per account and protocol."),
    ]

    account_id = fields.Many2one("steg.mail.account", required=True, index=True, ondelete="cascade")
    protocol = fields.Selection([("imap", "IMAP"), ("smtp", "SMTP")], required=True)
    ciphertext = fields.Char(required=True, copy=False, exportable=False)
