"""Same master key, separate protected IMAP and SMTP passwords."""
import os
from unittest.mock import patch

from cryptography.fernet import Fernet
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.addons.steg_mail_send.models import config


@tagged("post_install", "-at_install")
class TestSMTPCredentials(TransactionCase):
    def test_credentials_independent_and_smtp_probe(self):
        with patch.dict(os.environ, {
            "STEG_MAIL_MASTER_KEY": Fernet.generate_key().decode(),
            "STEG_MAIL_ALLOWED_DB": self.env.cr.dbname,
        }):
            account = self.env["steg.mail.account"].sudo().create({
                "name": "SMTP test", "email": "smtp@example.invalid",
                "imap_host": "mail.example.invalid", "imap_login": "imap-user",
                "imap_password": "imap-only-test",
                "smtp_enabled": True, "smtp_host": "mail.example.invalid",
                "smtp_login": "smtp-user", "smtp_password": "smtp-only-test",
            })
            self.assertFalse(account.smtp_password)
            self.assertTrue(account.smtp_password_configured)
            self.assertEqual(account._mail_password("imap"), "imap-only-test")
            self.assertEqual(account._mail_password("smtp"), "smtp-only-test")
            admin = self.env["res.users"].with_context(no_reset_password=True).create({
                "name": "SMTP credential admin", "login": "steg-smtp-credential-admin",
                "groups_id": [(6, 0, [self.env.ref("steg_mail.group_steg_mail_admin").id])],
            })
            with patch.object(config, "probe", return_value=True) as probe:
                account.with_user(admin).action_test_smtp()
                probe.assert_called_once_with("mail.example.invalid", 465, "ssl", "smtp-user", "smtp-only-test")
            with self.assertRaises(ValidationError):
                account.write({"smtp_login": "other"})
            account.write({"smtp_password": "smtp-replaced"})
            self.assertEqual(account._mail_password("smtp"), "smtp-replaced")
            self.assertEqual(account._mail_password("imap"), "imap-only-test")
