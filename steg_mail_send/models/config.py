from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.steg_mail.services.imap_readonly import SECRET_RE, MailError
from ..services.outgoing import addresses, ComposeError, probe

ADMIN = "steg_mail.group_steg_mail_admin"


class Account(models.Model):
    _inherit = "steg.mail.account"

    smtp_enabled = fields.Boolean(default=False, groups=ADMIN, string="Enable SMTP sending")
    smtp_host = fields.Char(groups=ADMIN)
    smtp_port = fields.Integer(default=465, groups=ADMIN)
    smtp_security = fields.Selection([("ssl", "Implicit TLS"), ("starttls", "STARTTLS")], default="ssl", groups=ADMIN)
    smtp_login = fields.Char(groups=ADMIN)
    smtp_secret_env = fields.Char(groups=ADMIN, copy=False, string="Legacy SMTP secret variable")
    smtp_password = fields.Char(string="SMTP password", groups=ADMIN, compute="_compute_password_input",
        inverse="_inverse_password_input", store=False, copy=False, exportable=False, trim=False,
        help="Enter a new password to save it encrypted. Leave empty to keep the current credential.")
    smtp_password_configured = fields.Boolean(string="Encrypted SMTP password stored", groups=ADMIN,
        compute="_compute_password_configured", compute_sudo=True)

    @api.model
    def _credential_protocols(self):
        return super()._credential_protocols() + ("smtp",)

    smtp_signature = fields.Text(groups=ADMIN, help="Optional plain text signature for new email and replies.")
    smtp_signature_html = fields.Html(groups=ADMIN, sanitize=True, help="Optional formatted signature; takes precedence over the plain signature.")
    smtp_sent_mode = fields.Selection([("local", "Local copy / provider saves Sent"),
                                       ("append", "Append to specific IMAP Sent folder")],
                                      default="local", required=True, groups=ADMIN)
    smtp_sent_folder_id = fields.Many2one("steg.mail.folder", groups=ADMIN, ondelete="restrict")
    imap_write_enabled = fields.Boolean(default=False, groups=ADMIN, string="Allow IMAP read/star flags and moves")
    imap_folder_manage_enabled = fields.Boolean(default=False, groups=ADMIN,
        string="Allow mailbox managers to create and rename folders")
    imap_archive_folder_id = fields.Many2one("steg.mail.folder", groups=ADMIN, ondelete="restrict")
    imap_trash_folder_id = fields.Many2one("steg.mail.folder", groups=ADMIN, ondelete="restrict")

    @api.constrains("imap_archive_folder_id", "imap_trash_folder_id", "smtp_sent_folder_id")
    def _check_special_folders(self):
        for rec in self:
            archive, trash = rec.imap_archive_folder_id, rec.imap_trash_folder_id
            for folder in archive | trash:
                if folder.account_id != rec or not folder.selectable or folder.is_inbox or folder.is_sent or folder == rec.smtp_sent_folder_id:
                    raise ValidationError(_("Choose a selectable non-Inbox/non-Sent folder in this mailbox."))
            if archive and archive == trash:
                raise ValidationError(_("Archive and Trash must be different folders."))

    chatter_publish_sent = fields.Boolean(default=False, groups=ADMIN, string="Publish client sends to selected native chatter")
    chatter_import_sent = fields.Boolean(default=False, groups=ADMIN,
        string="Include sent native chatter emails in this mailbox",
        help="Copies qualifying Odoo chatter emails to the shared mailbox. ALL members can read that outgoing copy.")

    @api.constrains("smtp_enabled", "smtp_host", "smtp_port", "smtp_security", "smtp_login", "smtp_secret_env",
                    "smtp_sent_mode", "smtp_sent_folder_id", "email")
    def _check_smtp(self):
        for rec in self:
            if rec.smtp_enabled:
                try:
                    valid = len(addresses(rec.email, required=True)) == 1
                except ComposeError:
                    valid = False
                if not valid or not rec.smtp_host or any(c.isspace() for c in rec.smtp_host) or "://" in rec.smtp_host:
                    raise ValidationError(_("Configure one mailbox address and a valid SMTP hostname."))
                if not 1 <= rec.smtp_port <= 65535 or rec.smtp_security not in ("ssl", "starttls") or not rec.smtp_login:
                    raise ValidationError(_("Configure authenticated SMTP with TLS."))
                if rec.smtp_secret_env and not SECRET_RE.fullmatch(rec.smtp_secret_env):
                    raise ValidationError(_("Use a secret environment variable with the STEG_MAIL_SECRET_ prefix."))
            if rec.smtp_sent_mode == "append" and (not rec.smtp_sent_folder_id or rec.smtp_sent_folder_id.account_id != rec):
                raise ValidationError(_("Select a Sent folder belonging to this mailbox."))

    def action_test_smtp(self):
        self._assert_admin()
        account = self.sudo()
        if not account.active or not account.smtp_enabled:
            raise UserError(_("Enable SMTP on this active mailbox first."))
        try:
            secret = account._mail_password("smtp")
        except MailError as exc:
            raise UserError(str(exc)) from None
        if not probe(account.smtp_host, account.smtp_port, account.smtp_security, account.smtp_login, secret):
            raise UserError(_("SMTP TLS connection or authentication failed."))
        return self._notification(_("SMTP authentication successful. No email was sent."))


class Policy(models.Model):
    _inherit = "steg.mail.document.policy"

    publish_client_sent = fields.Boolean(default=False, string="Allow native chatter publication from mail client",
        help="Native chatter content follows document permissions, not mailbox membership. Publication is explicit in the composer.")
    import_chatter_sent = fields.Boolean(default=False, string="Include confirmed chatter email sends in client",
        help="Outgoing email copies follow mailbox permissions. Internal notes and automated notifications are excluded.")
