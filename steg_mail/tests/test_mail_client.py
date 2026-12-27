"""Integration scenarios to run inside Odoo 18, without external mail credentials."""
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.addons.steg_mail.tests.common import EncryptedMailCase


@tagged("post_install", "-at_install")
class TestMailClient(EncryptedMailCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        User = cls.env["res.users"].with_context(no_reset_password=True)
        group = cls.env.ref("steg_mail.group_steg_mail_user")
        admin_group = cls.env.ref("steg_mail.group_steg_mail_admin")
        cls.reader = User.create({"name": "Client A", "login": "steg-v02-reader", "groups_id": [(6, 0, [group.id])]})
        cls.admin = User.create({"name": "Mail admin V2", "login": "steg-v02-admin", "groups_id": [(6, 0, [admin_group.id])]})
        account_values = {"email": "test@example.invalid", "imap_host": "mail.example.invalid",
                          "imap_login": "test", "imap_password": "test-imap-password"}
        Account = cls.env["steg.mail.account"].sudo()
        cls.a = Account.create(dict(account_values, name="Test A", access_ids=[(0,0,{"user_id":cls.reader.id})]))
        cls.b = Account.create(dict(account_values, name="Test B"))
        Folder = cls.env["steg.mail.folder"].sudo()
        cls.fa = Folder.create({"account_id":cls.a.id,"name":"INBOX","wire_key":"SU5CT1g=","is_inbox": True})
        cls.fb = Folder.create({"account_id":cls.b.id,"name":"INBOX","wire_key":"SU5CT1g=","is_inbox": True})
        cls.fc = Folder.create({"account_id":cls.a.id,"name":"Archive","wire_key":"QXJjaGl2ZQ=="})
        Message = cls.env["steg.mail.message"].sudo()
        # A reply arrives before its parent.
        cls.reply = Message.create({"account_id":cls.a.id,"subject":"Re: Example","message_id_header":"<reply@test.invalid>",
                                    "references_header":"<parent@test.invalid>"})
        cls.parent = Message.create({"account_id":cls.a.id,"subject":"Example","message_id_header":"<parent@test.invalid>"})
        cls.secret = Message.create({"account_id":cls.b.id,"subject":"Secret","message_id_header":"<parent@test.invalid>"})
        Location = cls.env["steg.mail.message.location"].sudo()
        for seq, msg, folder in [(1, cls.reply, cls.fa),(2, cls.parent, cls.fa),(3, cls.secret, cls.fb)]:
            Location.create({"message_id":msg.id,"folder_id":folder.id,"uid":f"{seq:010d}","uidvalidity":"0000000001"})

    def test_threads_are_account_scoped(self):
        self.assertEqual(self.parent.thread_id, self.reply.thread_id)
        self.assertNotEqual(self.parent.thread_id, self.secret.thread_id)

    def test_visible_inbox_and_grouping(self):
        rpc = self.env["steg.mail.message"].with_user(self.reader)
        self.assertEqual([a["id"] for a in rpc.mailbox_state()["accounts"]], [self.a.id])
        rows = rpc.mailbox_list(grouped=False)["rows"]
        self.assertEqual({row["id"] for row in rows}, {self.parent.id, self.reply.id})
        groups = rpc.mailbox_list(grouped=True)["rows"]
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["thread_count"], 2)

    def test_admin_without_membership_cannot_read_mail_or_search(self):
        rpc = self.env["steg.mail.message"].with_user(self.admin)
        self.assertFalse(rpc.mailbox_state()["accounts"])
        with self.assertRaises(AccessError):
            rpc.mailbox_message(self.secret.id)
        with self.assertRaises(AccessError):
            rpc.mailbox_search_remote(self.fb.id, "secret")

    def test_attachment_and_payload_merge(self):
        payload = {"sha256":"a"*64,"text":"example","html":"<p>example</p>",
                   "attachments":[{"part_key":"1.2","name":"test.txt","mimetype":"text/plain",
                                   "size_bytes":4,"inline":False,"data":b"test"}]}
        canonical = self.parent.with_user(self.reader)._apply_payload(payload)
        duplicate = self.env["steg.mail.message"].sudo().create({
            "account_id":self.a.id,"subject":"Example","message_id_header":"<parent@test.invalid>"})
        self.env["steg.mail.message.location"].sudo().create({
            "message_id":duplicate.id,"folder_id":self.fc.id,"uid":"0000000004","uidvalidity":"0000000001",
        })
        result = duplicate.with_user(self.reader)._apply_payload(payload)
        self.assertEqual(result.id, canonical.id)
        self.assertEqual(duplicate.merged_into_id.id, canonical.id)
        self.assertEqual(len(result.location_ids), 2)
        attachments = result.attachment_ids
        self.assertEqual(len(attachments), 1)
        self.assertEqual(attachments.name, "test.txt")
        self.assertEqual(result.attachment_count_actual, 1)
        self.assertEqual(result.preview_snippet, "example")
        with self.assertRaises(AccessError):
            attachments.with_user(self.admin).read(["name"])

    def test_advanced_search_known_unknown_and_membership(self):
        rpc = self.env["steg.mail.message"].with_user(self.reader)
        self.parent.sudo().write({"attachment_index_state": "hint", "attachment_count_hint": 1,
                                  "attachment_names_hint": "example.pdf", "attachment_types_hint": "application/pdf"})
        rows = rpc.mailbox_list(grouped=False, advanced={"accounts":[self.a.id], "filename":"example.pdf", "attachment":"yes"})["rows"]
        self.assertEqual([r["id"] for r in rows], [self.parent.id])
        rows = rpc.mailbox_list(grouped=False, advanced={"attachment":"unknown"})["rows"]
        self.assertEqual([r["id"] for r in rows], [self.reply.id])
        with self.assertRaises(AccessError):
            rpc.mailbox_list(grouped=False, advanced={"accounts":[self.b.id]})
        with self.assertRaises(AccessError):
            rpc.mailbox_list(grouped=False, advanced={"folders":[self.fb.id]})

    def test_grouping_uses_latest_matching_date_not_highest_id(self):
        rpc = self.env["steg.mail.message"].with_user(self.reader)
        self.reply.sudo().message_date = "2026-03-01 09:00:00"
        self.parent.sudo().message_date = "2026-02-01 09:00:00"
        groups = rpc.mailbox_list(grouped=True)["rows"]
        self.assertEqual([row["id"] for row in groups], [self.reply.id])
        self.assertEqual(groups[0]["thread_count"], 2)
        groups = rpc.mailbox_list(query="Re:", grouped=True)["rows"]
        self.assertEqual([row["id"] for row in groups], [self.reply.id])
        self.assertEqual(groups[0]["thread_count"], 2)

    def test_selected_folder_uses_its_own_flags(self):
        rpc = self.env["steg.mail.message"].with_user(self.reader)
        self.parent.sudo().location_ids.write({"is_seen": False, "is_flagged": False})
        self.env["steg.mail.message.location"].sudo().create({
            "message_id": self.parent.id, "folder_id": self.fc.id,
            "uid": "0000000005", "uidvalidity": "0000000001", "is_seen": True, "is_flagged": True,
        })
        archived = rpc.mailbox_list(mode="folder", folder_id=self.fc.id, grouped=False)["rows"]
        self.assertEqual(len(archived), 1)
        self.assertTrue(archived[0]["read"])
        self.assertTrue(archived[0]["flagged"])
        inbox = rpc.mailbox_list(mode="folder", folder_id=self.fa.id, grouped=False)["rows"]
        parent_row = next(row for row in inbox if row["id"] == self.parent.id)
        self.assertFalse(parent_row["read"])
        self.assertFalse(parent_row["flagged"])

    def test_grouping_counts_messages_in_other_folders_and_keeps_scope(self):
        rpc = self.env["steg.mail.message"].with_user(self.reader)
        self.parent.sudo().location_ids.write({"folder_id": self.fc.id})
        self.reply.sudo().message_date = "2026-03-01 09:00:00"
        self.parent.sudo().message_date = "2026-02-01 09:00:00"
        groups = rpc.mailbox_list(mode="folder", folder_id=self.fa.id)["rows"]
        self.assertEqual([row["id"] for row in groups], [self.reply.id])
        self.assertEqual(groups[0]["thread_count"], 2)
        self.reply.sudo().write({"preview_complete": True, "preview_cached_at": "2026-03-01 12:00:00",
                                 "preview_text": "Latest message"})
        detail = rpc.mailbox_message(self.reply.id)
        self.assertEqual([row["id"] for row in detail["conversation"]], [self.parent.id, self.reply.id])
        self.assertEqual(detail["body_text"], "Latest message")
        self.assertEqual(detail["thread_count"], 2)
        self.assertNotIn(self.secret.id, [row["id"] for row in detail["conversation"]])

    def test_grouped_flags_use_all_matching_messages_and_folder_scope(self):
        rpc = self.env["steg.mail.message"].with_user(self.reader)
        self.reply.sudo().message_date = "2026-03-01 09:00:00"
        self.parent.sudo().message_date = "2026-02-01 09:00:00"
        self.reply.sudo().location_ids.write({"is_seen": True, "is_flagged": False})
        self.parent.sudo().location_ids.write({"is_seen": False, "is_flagged": True})
        row = rpc.mailbox_list(mode="folder", folder_id=self.fa.id)["rows"][0]
        self.assertEqual(row["id"], self.reply.id)
        self.assertFalse(row["read"])
        self.assertTrue(row["flagged"])
        self.parent.sudo().location_ids.write({"folder_id": self.fc.id})
        row = rpc.mailbox_list(mode="folder", folder_id=self.fa.id)["rows"][0]
        self.assertEqual(row["thread_count"], 2)
        self.assertTrue(row["read"])
        self.assertFalse(row["flagged"])
