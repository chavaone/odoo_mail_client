import os
from unittest.mock import MagicMock, patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.addons.steg_mail.tests.common import EncryptedMailCase


@tagged("post_install", "-at_install")
class TestManagement(EncryptedMailCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        User = cls.env["res.users"].with_context(no_reset_password=True)
        group = cls.env.ref("steg_mail.group_steg_mail_user")
        cls.manager, cls.reader, cls.editor = [User.create({"name": role, "login": "steg-v06-" + role,
            "groups_id": [(6, 0, [group.id])]}) for role in ("manager", "reader", "editor")]
        cls.account = cls.env["steg.mail.account"].sudo().create({
            "name": "Bulk test", "email": "bulk@example.invalid", "imap_host": "mail.example.invalid",
            "imap_login": "bulk", "imap_password": "test-imap-password", "imap_write_enabled": True,
            "imap_folder_manage_enabled": True, "access_ids": [(0, 0, {"user_id": u.id, "role": role})
                for u, role in [(cls.manager, "manager"), (cls.reader, "reader"), (cls.editor, "editor")]],
        })
        Folder = cls.env["steg.mail.folder"].sudo()
        cls.inbox = Folder.create({"account_id":cls.account.id,"name":"INBOX","wire_key":"SU5CT1g=",
                                   "is_inbox":True,"uidvalidity":"0000000001"})
        cls.archive = Folder.create({"account_id":cls.account.id,"name":"Archive","wire_key":"QXJjaGl2ZQ==",
                                     "uidvalidity":"0000000001"})
        cls.account.imap_archive_folder_id = cls.archive
        cls.message = cls.env["steg.mail.message"].sudo().create({"account_id":cls.account.id,"subject":"Bulk test"})
        cls.location = cls.env["steg.mail.message.location"].sudo().create({
            "message_id":cls.message.id,"folder_id":cls.inbox.id,"uid":"0000000004","uidvalidity":"0000000001"})

    def setUp(self):
        super().setUp()
        env_patch = patch.dict(os.environ, {"STEG_MAIL_ALLOWED_DB":self.env.cr.dbname})
        env_patch.start()
        self.addCleanup(env_patch.stop)

    def test_explicit_queue_and_private_history(self):
        rpc = self.env["steg.mail.message"].with_user(self.editor)
        result = rpc.mailbox_bulk_enqueue([self.message.id], "archive", False, self.inbox.id)
        self.assertEqual(result["queued"], 1)
        self.assertEqual(rpc.mailbox_bulk_status(result["batch"])[0]["state"], "pending")
        self.assertFalse(rpc.with_user(self.reader).mailbox_bulk_status(result["batch"]))
        self.assertFalse(rpc.with_user(self.reader).mailbox_bulk_enqueue([self.message.id],"Seen",True)["queued"])
        with self.assertRaises(AccessError):
            rpc.mailbox_folder_change(self.account.id,"create","New")

    def test_ambiguous_source_and_revocation(self):
        rpc = self.env["steg.mail.message"].with_user(self.editor)
        self.env["steg.mail.message.location"].sudo().create({
            "message_id":self.message.id,"folder_id":self.archive.id,"uid":"0000000007","uidvalidity":"0000000001"})
        self.assertFalse(rpc.mailbox_bulk_enqueue([self.message.id],"Seen",True)["queued"])
        result = rpc.mailbox_bulk_enqueue([self.message.id],"Seen",True,self.inbox.id)
        line = self.env["steg.mail.bulk.line"].sudo().search([("batch_key","=",result["batch"])])
        self.assertTrue(line)
        self.account.access_ids.filtered(lambda m:m.user_id==self.editor).role = "reader"
        with self.assertRaises((AccessError, UserError)):
            line._validate_claim()

    def test_claimed_move_only(self):
        rpc = self.env["steg.mail.message"].with_user(self.manager)
        result = rpc.mailbox_bulk_enqueue([self.message.id],"archive",False,self.inbox.id)
        line = self.env["steg.mail.bulk.line"].sudo().search([("batch_key","=",result["batch"])])
        line.state = "processing"
        session = MagicMock()
        session.conn.select.return_value = ("OK",[])
        session.conn.response.return_value = ("UIDVALIDITY",[b"1"])
        session.flags.return_value = {4:{"is_seen":False,"is_flagged":False,"is_deleted":False}}
        session.conn.capabilities = ("MOVE",)
        session.conn.uid.return_value = ("OK",[])
        line._process_claim(session)
        self.assertEqual(line.state,"done")
        self.assertFalse(self.location.remote_present)
        session.conn.uid.assert_called_once_with("MOVE","4",b'"Archive"')
