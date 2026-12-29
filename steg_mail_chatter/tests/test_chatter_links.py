from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.addons.steg_mail.tests.common import EncryptedMailCase


@tagged("post_install", "-at_install")
class TestChatterLinks(EncryptedMailCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        User = cls.env["res.users"].with_context(no_reset_password=True)
        group = cls.env.ref("steg_mail.group_steg_mail_user")
        contact_manager = cls.env.ref("base.group_partner_manager")
        cls.reader = User.create({"name": "Chatter reader", "login": "steg-chatter-reader",
                                  "groups_id": [(6, 0, [group.id])]})
        cls.editor = User.create({"name": "Chatter editor", "login": "steg-chatter-editor",
                                  "groups_id": [(6, 0, [group.id, contact_manager.id])]})
        cls.outside = User.create({"name": "Chatter outsider", "login": "steg-chatter-outside",
                                  "groups_id": [(6, 0, [group.id])]})
        Account = cls.env["steg.mail.account"].sudo()
        values = {"email": "mailbox@example.invalid", "imap_host": "mail.example.invalid",
                  "imap_login": "mailbox@example.invalid", "imap_password": "test-imap-password"}
        cls.account = Account.create(dict(values, name="Chatter A", access_ids=[
            (0, 0, {"user_id": cls.reader.id, "role": "reader"}),
            (0, 0, {"user_id": cls.editor.id, "role": "editor"})]))
        cls.partner = cls.env["res.partner"].create({"name": "Linked contact"})
        cls.message = cls.env["steg.mail.message"].sudo().create({
            "account_id": cls.account.id, "subject": "Sensitive title", "message_id_header": "<one@example.invalid>"})

    def test_chatter_reference_does_not_copy_message(self):
        link = self.env["steg.mail.document.link"].with_user(self.editor)
        before = self.env["mail.message"].sudo().search_count([
            ("model", "=", "res.partner"), ("res_id", "=", self.partner.id)])
        link.link_mail(self.message.id, "res.partner", self.partner.id, "conversation")
        after = self.env["mail.message"].sudo().search_count([
            ("model", "=", "res.partner"), ("res_id", "=", self.partner.id)])
        self.assertEqual(before, after)
        reply = self.env["steg.mail.message"].sudo().create({
            "account_id": self.account.id, "subject": "Re: Sensitive title", "in_reply_to": "<one@example.invalid>"})
        reader = link.with_user(self.reader)
        rows = reader.chatter_list("res.partner", self.partner.id)["rows"]
        self.assertEqual({row["id"] for row in rows}, {self.message.id, reply.id})
        self.assertFalse(any(ref["can_unlink"] for row in rows for ref in row["links"]))
        outsider = link.with_user(self.outside)
        self.assertFalse(outsider.chatter_summary("res.partner", self.partner.id)["visible"])
        self.assertFalse(outsider.chatter_list("res.partner", self.partner.id)["rows"])
        with self.assertRaises(AccessError):
            outsider.search([])
        with self.assertRaises(AccessError):
            self.env["steg.mail.message"].with_user(self.outside).mailbox_open(self.message.id)

    def test_reader_cannot_link_and_revocation_removes_history(self):
        Link = self.env["steg.mail.document.link"]
        with self.assertRaises(AccessError):
            Link.with_user(self.reader).link_mail(self.message.id, "res.partner", self.partner.id)
        Link.with_user(self.editor).link_mail(self.message.id, "res.partner", self.partner.id)
        self.account.access_ids.filtered(lambda v: v.user_id == self.reader).unlink()
        self.assertFalse(Link.with_user(self.reader).chatter_summary("res.partner", self.partner.id)["visible"])

    def test_manual_merge_preserves_existing_conversation_links(self):
        Msg = self.env["steg.mail.message"]
        other = Msg.sudo().create({
            "account_id": self.account.id, "subject": "Separate thread",
            "message_id_header": "<separate@example.invalid>"})
        Link = self.env["steg.mail.document.link"].with_user(self.editor)
        Link.link_mail(other.id, "res.partner", self.partner.id, "conversation")
        Msg.with_user(self.editor).mailbox_merge_threads(
            [[self.message.id, self.message.thread_id.id], [other.id, other.thread_id.id]], self.message.id)
        rows = Link.with_user(self.reader).chatter_list("res.partner", self.partner.id)["rows"]
        self.assertEqual({row["id"] for row in rows}, {self.message.id, other.id})
        self.assertFalse(Link.with_user(self.outside).chatter_summary("res.partner", self.partner.id)["visible"])
