from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.addons.steg_mail.tests.common import EncryptedMailCase


@tagged("post_install", "-at_install")
class TestContactHistory(EncryptedMailCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        User = cls.env["res.users"].with_context(no_reset_password=True)
        group = cls.env.ref("steg_mail.group_steg_mail_user")
        cls.reader = User.create({"name": "Contact reader", "login": "steg-contact-reader",
                                  "groups_id": [(6, 0, [group.id])]})
        cls.editor = User.create({"name": "Contact editor", "login": "steg-contact-editor",
                                  "groups_id": [(6, 0, [group.id])]})
        Account = cls.env["steg.mail.account"].sudo()
        values = {"email": "mailbox@example.invalid", "imap_host": "mail.example.invalid",
                  "imap_login": "mailbox@example.invalid", "imap_password": "test-imap-password"}
        cls.a = Account.create(dict(values, name="A", access_ids=[
            (0, 0, {"user_id": cls.reader.id, "role": "reader"}),
            (0, 0, {"user_id": cls.editor.id, "role": "editor"})]))
        cls.b = Account.create(dict(values, name="B"))
        cls.partner = cls.env["res.partner"].create({"name": "Ada", "email": "ada@example.invalid"})
        cls.other = cls.env["res.partner"].create({"name": "Other", "email": "other@example.invalid"})
        Message = cls.env["steg.mail.message"].sudo()
        cls.ma = Message.create({"account_id": cls.a.id, "subject": "A", "email_from": "Ada <ADA@example.invalid>"})
        cls.mb = Message.create({"account_id": cls.b.id, "subject": "B", "email_from": "Ada <ada@example.invalid>"})

    def test_history_respects_membership_and_exact_match(self):
        domain = self.partner.with_user(self.reader)._steg_mail_history_domain()
        result = self.env["steg.mail.message"].with_user(self.reader).search(domain)
        self.assertEqual(result.ids, [self.ma.id])

    def test_ambiguous_contact_not_automatically_linked(self):
        self.env["res.partner"].create({"name": "Duplicate", "email": "ada@example.invalid", "active": False})
        domain = self.partner.with_user(self.reader)._steg_mail_history_domain()
        self.assertFalse(self.env["steg.mail.message"].with_user(self.reader).search(domain))

    def test_manual_link_requires_editor_and_is_private(self):
        Message = self.env["steg.mail.message"]
        with self.assertRaises(AccessError):
            Message.with_user(self.reader).mailbox_partner_link(self.ma.id, self.other.id)
        with self.assertRaises(AccessError):
            Message.with_user(self.editor).mailbox_partner_link(self.mb.id, self.other.id)
        Message.with_user(self.editor).mailbox_partner_link(self.ma.id, self.other.id)
        domain = self.other.with_user(self.reader)._steg_mail_history_domain()
        self.assertIn(self.ma.id, Message.with_user(self.reader).search(domain).ids)
        Message.with_user(self.editor).mailbox_partner_unlink(self.ma.id, self.other.id)
        domain = self.other.with_user(self.reader)._steg_mail_history_domain()
        self.assertNotIn(self.ma.id, Message.with_user(self.reader).search(domain).ids)
        with self.assertRaises(AccessError):
            self.env["steg.mail.partner.link"].with_user(self.reader).search([])

    def test_advanced_contact_history_and_autocomplete(self):
        rpc = self.env["steg.mail.message"].with_user(self.reader)
        rows = rpc.mailbox_list(grouped=False, advanced={"contact_id":self.partner.id})["rows"]
        self.assertEqual([row["id"] for row in rows], [self.ma.id])
        self.assertIn(self.partner.id, [r["id"] for r in rpc.mailbox_contact_search("ada@example.invalid")])
