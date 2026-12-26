from datetime import timedelta
import uuid
from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.addons.steg_mail.tests.common import EncryptedMailCase


@tagged("post_install", "-at_install")
class TestComposeCollaboration(EncryptedMailCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        group=cls.env.ref("steg_mail.group_steg_mail_user")
        User=cls.env["res.users"].with_context(no_reset_password=True)
        cls.manager=User.create({"name":"Manager","login":"steg-v07-sign-manager","groups_id":[(6,0,[group.id])]})
        cls.editor=User.create({"name":"Editor","login":"steg-v07-sign-editor","groups_id":[(6,0,[group.id])]})
        cls.reader=User.create({"name":"Reader","login":"steg-v07-sign-reader","groups_id":[(6,0,[group.id])]})
        cls.account=cls.env["steg.mail.account"].sudo().create({
            "name":"Signatures","email":"sign@example.invalid","imap_host":"mail.example.invalid",
            "imap_login":"sign","imap_password": "test-imap-password","smtp_enabled":True,
            "smtp_host":"mail.example.invalid","smtp_login":"sign","smtp_password": "test-smtp-password",
            "access_ids":[(0,0,{"user_id":cls.manager.id,"role":"manager"}),
                          (0,0,{"user_id":cls.editor.id,"role":"editor"}),
                          (0,0,{"user_id":cls.reader.id,"role":"reader"})]})
        cls.message=cls.env["steg.mail.message"].sudo().create({"account_id":cls.account.id,"subject":"Test"})
        cls.manager_rpc=cls.message.with_user(cls.manager)
        cls.editor_rpc=cls.message.with_user(cls.editor)
        cls.reader_rpc=cls.message.with_user(cls.reader)

    def test_signature_priority_and_privacy(self):
        self.assertEqual(self.editor_rpc.compose_signatures(self.account.id)["default_id"],0)
        shared=self.manager_rpc.compose_signature_save(self.account.id,False,"Shared","<p>Shared</p>",False,True)["default_id"]
        self.assertEqual(self.editor_rpc.compose_signatures(self.account.id)["default_id"],shared)
        personal=self.editor_rpc.compose_signature_save(self.account.id,False,"Personal","<p>Editor</p>",True,True)["default_id"]
        self.assertNotEqual(personal,shared)
        self.assertEqual(self.manager_rpc.compose_signatures(self.account.id)["default_id"],shared)
        with self.assertRaises(AccessError):
            self.editor_rpc.compose_signature_archive(self.account.id,shared)
        defaults=self.editor_rpc.compose_defaults(self.account.id)
        self.assertEqual(defaults["data"]["signature_id"],personal)
        self.assertNotIn("Editor",defaults["data"]["body_html"])
        self.assertIn("Editor",defaults["data"]["signature_html"])

    def test_presence_expires_and_excludes_same_user(self):
        first, second = str(uuid.uuid4()), str(uuid.uuid4())
        self.assertEqual(self.manager_rpc.compose_reply_presence(self.message.id,first)["others"],[])
        result=self.editor_rpc.compose_reply_presence(self.message.id,second)
        self.assertEqual([u["id"] for u in result["others"]],[self.manager.id])
        with self.assertRaises(AccessError):
            self.reader_rpc.compose_reply_presence(self.message.id,str(uuid.uuid4()))
        Presence=self.env["steg.mail.compose.presence"].sudo()
        Presence.search([("token","=",first)]).expires_at=fields.Datetime.now()-timedelta(seconds=1)
        self.assertEqual(self.editor_rpc.compose_reply_presence(self.message.id,second)["others"],[])
        self.editor_rpc.compose_reply_presence(self.message.id,second,"leave")
        self.assertFalse(Presence.search_count([("token","=",second)]))
