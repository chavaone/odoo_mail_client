from odoo.tests import tagged
from odoo.addons.steg_mail.tests.common import EncryptedMailCase
from odoo.exceptions import AccessError
from ..services import outgoing


@tagged("post_install", "-at_install")
class TestSentHistory(EncryptedMailCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        User = cls.env["res.users"].with_context(no_reset_password=True)
        mail_user = cls.env.ref("steg_mail.group_steg_mail_user")
        contacts = cls.env.ref("base.group_partner_manager")
        cls.editor = User.create({"name": "SMTP editor", "login": "steg-send-editor",
                                  "groups_id": [(6, 0, [mail_user.id, contacts.id])]})
        cls.outside = User.create({"name": "SMTP outside", "login": "steg-send-outside",
                                   "groups_id": [(6, 0, [mail_user.id])]})
        cls.account = cls.env["steg.mail.account"].sudo().create({
            "name": "SMTP test", "email": "sender@example.invalid",
            "imap_host": "mail.example.invalid", "imap_login": "sender@example.invalid",
            "imap_password": "test-imap-password", "smtp_enabled": True, "smtp_host": "mail.example.invalid",
            "smtp_login": "sender@example.invalid", "smtp_password": "test-smtp-password",
            "chatter_publish_sent": True, "chatter_import_sent": True,
            "access_ids": [(0, 0, {"user_id": cls.editor.id, "role": "editor"})]})
        cls.partner = cls.env["res.partner"].create({"name": "Mail recipient", "email": "recipient@example.invalid"})
        cls.policy = cls.env["steg.mail.document.link"]._policy("res.partner")
        cls.policy.write({"publish_client_sent": True, "import_chatter_sent": True})
        cls.data = {"to": cls.partner.email, "cc": "", "bcc": "hidden@example.invalid",
                    "subject": "Client send", "body": "Sent by client", "attachments": []}

    def test_native_entry_without_second_delivery(self):
        Message = self.env["steg.mail.message"]
        raw, sender, recipients = outgoing.build(self.account.email, self.data)
        msg = Message._index_outgoing(self.account, raw, "client", "test-send")
        out = self.env["steg.mail.outbox"].sudo().create({
            "account_id": self.account.id, "owner_id": self.editor.id, "token": "test-token",
            "data": self.data, "mode": "new", "state": "sent", "document_model": "res.partner",
            "document_id": self.partner.id, "envelope_from": sender, "envelope_to": recipients})
        before = self.env["mail.mail"].sudo().search_count([])
        out._publish_native(msg)
        native = self.env["mail.message"].sudo().search([("model", "=", "res.partner"), ("res_id", "=", self.partner.id),
                                                        ("steg_mail_client_copy", "=", True)])
        self.assertEqual(len(native), 1)
        self.assertIn("Sent by client", native.body)
        self.assertNotIn("hidden@example.invalid", native.body)
        self.assertEqual(before, self.env["mail.mail"].sudo().search_count([]))
        rows = Message.with_user(self.editor).mailbox_list("sent")["rows"]
        self.assertIn(msg.id, [row["id"] for row in rows])
        with self.assertRaises(AccessError):
            Message.with_user(self.outside).mailbox_open(msg.id)

    def test_confirmed_native_mail_captured_once(self):
        native = self.env["mail.message"].sudo().create({
            "model": "res.partner", "res_id": self.partner.id, "message_type": "comment",
            "subtype_id": self.env.ref("mail.mt_comment").id, "subject": "Odoo sent",
            "body": "<p>Chatter email</p>", "email_from": self.account.email})
        mail = self.env["mail.mail"].sudo().create({
            "mail_message_id": native.id, "email_to": self.partner.email, "body_html": "<p>Chatter email</p>", "state": "sent"})
        mail._steg_capture_sent_chatter([])
        mail._steg_capture_sent_chatter([])
        self.env["steg.mail.chatter.capture"]._cron_capture()
        records = self.env["steg.mail.message"].sudo().search([("account_id", "=", self.account.id), ("local_origin", "=", "chatter")])
        self.assertEqual(len(records), 1)
        self.assertIn("Chatter email", records.preview_text)
