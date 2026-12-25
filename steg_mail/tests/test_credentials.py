"""ORM, access and form regressions for write-only encrypted IMAP credentials."""
import os
from unittest.mock import patch

from cryptography.fernet import Fernet
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import Form, TransactionCase, tagged
from odoo.addons.steg_mail.services.imap_readonly import MailError


@tagged("post_install", "-at_install")
class TestMailCredentials(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        User = cls.env["res.users"].with_context(no_reset_password=True)
        cls.admin = User.create({
            "name": "Credential admin", "login": "steg-credential-admin",
            "groups_id": [(6, 0, [cls.env.ref("steg_mail.group_steg_mail_admin").id])],
        })
        cls.reader = User.create({
            "name": "Credential reader", "login": "steg-credential-reader",
            "groups_id": [(6, 0, [cls.env.ref("steg_mail.group_steg_mail_user").id])],
        })
        cls.Account = cls.env["steg.mail.account"].with_user(cls.admin)
        cls.values = {
            "name": "Credential test", "email": "cred@example.invalid",
            "imap_host": "mail.example.invalid", "imap_login": "cred@example.invalid",
        }

    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {
            "STEG_MAIL_MASTER_KEY": Fernet.generate_key().decode(),
            "STEG_MAIL_ALLOWED_DB": self.env.cr.dbname,
            "STEG_MAIL_SECRET_TEST": "legacy-only-test",
        })
        env.start()
        self.addCleanup(env.stop)

    def test_write_only_create_and_access(self):
        account = self.Account.create(dict(self.values, imap_password="test-only-secret"))
        self.assertFalse(account.imap_password)
        self.assertTrue(account.imap_password_configured)
        self.assertFalse(account.imap_secret_env)
        self.assertFalse(account._fields["imap_password"].store)
        private = account.sudo()._credential("imap")
        self.assertNotIn("test-only-secret", private.ciphertext)
        with self.assertRaises(AccessError):
            private.with_user(self.admin).read(["ciphertext"])
        with self.assertRaises(AccessError):
            account._mail_password("imap")
        with self.assertRaises(AccessError):
            account.with_user(self.reader).write({"imap_password": "unapproved"})
        self.assertEqual(account.sudo()._mail_password("imap"), "test-only-secret")

    def test_form_create_and_replace(self):
        with Form(self.Account) as form:
            form.name = self.values["name"]
            form.email = self.values["email"]
            form.imap_host = self.values["imap_host"]
            form.imap_login = self.values["imap_login"]
            form.imap_password = "form-test-secret"
        account = form.record
        self.assertEqual(account.sudo()._mail_password("imap"), "form-test-secret")
        with Form(account) as form:
            self.assertFalse(form.imap_password)
            form.imap_password = "replacement"
        self.assertEqual(account.sudo()._mail_password("imap"), "replacement")

    def test_legacy_switch_and_blank_preserves(self):
        account = self.Account.create(dict(self.values, imap_secret_env="STEG_MAIL_SECRET_TEST"))
        self.assertEqual(account.sudo()._mail_password("imap"), "legacy-only-test")
        account.write({"imap_password": "encrypted-only-test"})
        self.assertFalse(account.imap_secret_env)
        account.write({"imap_password": False, "name": "Renamed"})
        self.assertEqual(account.sudo()._mail_password("imap"), "encrypted-only-test")
        account.write({"imap_secret_env": "STEG_MAIL_SECRET_TEST"})
        self.assertFalse(account.imap_password_configured)
        self.assertFalse(account.sudo()._credential("imap"))
        self.assertEqual(account.sudo()._mail_password("imap"), "legacy-only-test")

    def test_bad_key_clone_and_endpoint_change(self):
        account = self.Account.create(dict(self.values, imap_password="test-secret"))
        with self.assertRaises(ValidationError):
            account.write({"imap_host": "other.invalid"})
        self.assertEqual(account.imap_host, self.values["imap_host"])
        with patch.dict(os.environ, {"STEG_MAIL_ALLOWED_DB": "unauthorized-clone"}):
            with self.assertRaises(MailError):
                account.sudo()._mail_password("imap")
        with patch.dict(os.environ, {"STEG_MAIL_MASTER_KEY": "bad-key"}):
            with self.assertRaises(ValidationError):
                account.write({"imap_password": "new-secret"})
            with self.assertRaises(MailError):
                account.sudo()._mail_password("imap")
        self.assertEqual(account.sudo()._mail_password("imap"), "test-secret")
