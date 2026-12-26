"""Odoo TransactionCase; run on a disposable DB, no connection to real email."""
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.addons.steg_mail.tests.common import EncryptedMailCase


@tagged("post_install", "-at_install")
class TestMailAccess(EncryptedMailCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        User = cls.env["res.users"].with_context(no_reset_password=True)
        group = cls.env.ref("steg_mail.group_steg_mail_user")
        admin_group = cls.env.ref("steg_mail.group_steg_mail_admin")
        cls.reader = User.create({"name": "Reader A", "login": "steg-test-reader-a",
                                  "groups_id": [(6, 0, [group.id])]})
        cls.other = User.create({"name": "Reader B", "login": "steg-test-reader-b",
                                 "groups_id": [(6, 0, [group.id])]})
        cls.admin = User.create({"name": "Mail admin", "login": "steg-test-admin",
                                 "groups_id": [(6, 0, [admin_group.id])]})
        Account = cls.env["steg.mail.account"].sudo()
        values = {"email": "test@example.invalid", "imap_host": "mail.example.invalid",
                  "imap_login": "test@example.invalid", "imap_password": "test-imap-password"}
        cls.a = Account.create(dict(values, name="A", access_ids=[(0,0,{"user_id":cls.reader.id})]))
        cls.b = Account.create(dict(values, name="B", access_ids=[(0,0,{"user_id":cls.other.id})]))
        cls.msg_a = cls.env["steg.mail.message"].sudo().create({"account_id":cls.a.id,"subject":"Secret A"})
        cls.msg_b = cls.env["steg.mail.message"].sudo().create({"account_id":cls.b.id,"subject":"Secret B"})

    def test_membership(self):
        model = self.env["steg.mail.message"].with_user(self.reader)
        self.assertIn(self.msg_a.id, model.search([]).ids)
        self.assertNotIn(self.msg_b.id, model.search([]).ids)
        with self.assertRaises(AccessError):
            self.msg_b.with_user(self.reader).read(["subject"])

    def test_admin_has_no_implicit_mail_access(self):
        self.assertIn(self.a.id, self.env["steg.mail.account"].with_user(self.admin).search([]).ids)
        self.assertNotIn(self.msg_a.id, self.env["steg.mail.message"].with_user(self.admin).search([]).ids)

    def test_no_write_or_preview_on_unauthorized_record(self):
        with self.assertRaises(AccessError):
            self.msg_a.with_user(self.reader).write({"subject":"tampered"})
        with self.assertRaises(AccessError):
            self.msg_b.with_user(self.reader).action_load_preview()

    def test_membership_revocation(self):
        self.a.access_ids.unlink()
        self.assertFalse(self.msg_a.with_user(self.reader).has_access("read"))
