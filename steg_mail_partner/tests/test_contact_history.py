import base64
from io import BytesIO

from PIL import Image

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

    def test_history_action_can_be_consumed_directly_by_owl(self):
        rpc = self.env["steg.mail.message"].with_user(self.reader)
        contact = self.partner.with_user(self.reader)
        expected = contact.action_steg_mail_history()
        action = rpc.mailbox_partner_history(self.ma.id, contact.id)
        self.assertEqual(action, expected)
        self.assertEqual(action["type"], "ir.actions.act_window")
        self.assertEqual(action["res_model"], "steg.mail.message")
        self.assertEqual(action["views"], [(False, "list"), (False, "form")])
        self.assertEqual(action["target"], "current")
        self.assertEqual(rpc.search(action["domain"]).ids, [self.ma.id])
        with self.assertRaises(AccessError):
            rpc.mailbox_partner_history(self.ma.id, self.other.id)
        with self.assertRaises(AccessError):
            rpc.mailbox_partner_history(self.mb.id, contact.id)

    def test_list_avatars_only_for_unique_readable_real_photos(self):
        rpc = self.env["steg.mail.message"].with_user(self.reader)
        def row():
            return next(row for row in rpc.mailbox_list(mode="all", grouped=False)["rows"]
                        if row["id"] == self.ma.id)
        self.assertFalse(row().get("avatar_from_id"))
        image = BytesIO()
        Image.new("RGB", (32, 32), "red").save(image, format="PNG")
        self.partner.image_1920 = base64.b64encode(image.getvalue())
        self.assertEqual(row()["avatar_from_id"], self.partner.id)
        self.env["res.partner"].create({"name": "Duplicate", "email": "ada@example.invalid", "active": False})
        self.assertFalse(row().get("avatar_from_id"))
