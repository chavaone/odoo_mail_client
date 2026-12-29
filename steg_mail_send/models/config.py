from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.steg_mail.services.imap_readonly import MailError
from ..services.outgoing import addresses, ComposeError, probe

ADMIN = "steg_mail.group_steg_mail_admin"


class Account(models.Model):
    _inherit = "steg.mail.account"

    smtp_enabled = fields.Boolean(default=False, groups=ADMIN, string="Enable SMTP sending")
    smtp_host = fields.Char(groups=ADMIN)
    smtp_port = fields.Integer(default=465, groups=ADMIN)
    smtp_security = fields.Selection([("ssl", "Implicit TLS"), ("starttls", "STARTTLS")], default="ssl", groups=ADMIN)
    smtp_login = fields.Char(groups=ADMIN)
    smtp_password = fields.Char(string="SMTP password", groups=ADMIN, compute="_compute_password_input",
        inverse="_inverse_password_input", store=False, copy=False, exportable=False, trim=False,
        help="Enter a new password to save it encrypted. Leave empty to keep the current credential.")
    smtp_password_configured = fields.Boolean(string="Encrypted SMTP password stored", groups=ADMIN,
        compute="_compute_password_configured", compute_sudo=True)

    @api.model
    def _credential_protocols(self):
        return super()._credential_protocols() + ("smtp",)

    smtp_sent_mode = fields.Selection([("local", "Local copy / provider saves Sent"),
                                       ("append", "Append to specific IMAP Sent folder")],
                                      default="local", required=True, groups=ADMIN)
    smtp_sent_folder_id = fields.Many2one("steg.mail.folder", groups=ADMIN, ondelete="restrict")
    imap_write_enabled = fields.Boolean(default=False, groups=ADMIN, string="Allow IMAP read/star flags and moves")
    imap_auto_read = fields.Boolean(default=False, groups=ADMIN, string="Mark opened messages as read")
    smtp_attachment_limit_mb = fields.Integer(default=5, required=True, groups=ADMIN, string="Maximum attachments (MB)")
    smtp_undo_seconds = fields.Integer(default=10, required=True, groups=ADMIN, string="Undo send delay (seconds)")
    smtp_warn_external = fields.Boolean(default=False, groups=ADMIN, string="Warn before sending outside mailbox domain")
    imap_folder_manage_enabled = fields.Boolean(default=False, groups=ADMIN,
        string="Allow mailbox managers to create and rename folders")
    imap_folder_delete_enabled = fields.Boolean(default=False, groups=ADMIN, string="Allow managers to delete empty non-special leaf folders")
    imap_archive_folder_id = fields.Many2one("steg.mail.folder", groups=ADMIN, ondelete="restrict")
    imap_trash_folder_id = fields.Many2one("steg.mail.folder", groups=ADMIN, ondelete="restrict")

    @api.constrains("smtp_attachment_limit_mb", "smtp_undo_seconds")
    def _check_send_limits(self):
        for rec in self:
            if not 1 <= rec.smtp_attachment_limit_mb <= 20 or not 0 <= rec.smtp_undo_seconds <= 60:
                raise ValidationError(_("Attachment limit must be 1–20 MB and undo delay 0–60 seconds."))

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

    @api.constrains("smtp_enabled", "smtp_host", "smtp_port", "smtp_security", "smtp_login",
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
