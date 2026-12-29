"""Odoo 18 integration scenarios; no mail network calls."""
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.addons.steg_mail.tests.common import EncryptedMailCase


@tagged("post_install", "-at_install")
class TestCollaboration(EncryptedMailCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        User = cls.env["res.users"].with_context(no_reset_password=True)
        group = cls.env.ref("steg_mail.group_steg_mail_user")
        adm = cls.env.ref("steg_mail.group_steg_mail_admin")
        def make_user(suffix, groups):
            return User.create({"name": suffix, "login": "steg-v07-" + suffix,
                                "groups_id": [(6, 0, groups)]})
        cls.manager = make_user("manager", [group.id])
        cls.editor = make_user("editor", [group.id])
        cls.reader = make_user("reader", [group.id])
        cls.outside = make_user("outside", [adm.id])
        vals = {"email": "collab@example.invalid", "imap_host": "mail.example.invalid",
                "imap_login": "collab", "imap_password": "test-imap-password"}
        Account=cls.env["steg.mail.account"].sudo()
        cls.a=Account.create(dict(vals,name="Collab A",access_ids=[
            (0,0,{"user_id":cls.manager.id,"role":"manager"}),
            (0,0,{"user_id":cls.editor.id,"role":"editor"}),
            (0,0,{"user_id":cls.reader.id,"role":"reader"})]))
        cls.b=Account.create(dict(vals,name="Collab B",access_ids=[(0,0,{"user_id":cls.manager.id,"role":"manager"})]))
        Message=cls.env["steg.mail.message"].sudo()
        cls.first=Message.create({"account_id":cls.a.id,"subject":"Consulta","message_id_header":"<test-a@example.invalid>"})
        cls.second=Message.create({"account_id":cls.a.id,"subject":"Other","message_id_header":"<test-b@example.invalid>"})
        cls.secret=Message.create({"account_id":cls.b.id,"subject":"Secret","message_id_header":"<test-a@example.invalid>"})
        cls.manager_rpc=Message.with_user(cls.manager)
        cls.editor_rpc=Message.with_user(cls.editor)
        cls.reader_rpc=Message.with_user(cls.reader)
        cls.outside_rpc=Message.with_user(cls.outside)

    def test_labels_and_assignment_are_account_scoped(self):
        tag = self.manager_rpc.mailbox_tag_save(self.a.id, False, "Afiliación", "#047857")
        other = self.manager_rpc.mailbox_tag_save(self.b.id, False, "Lugo", "#2563eb")
        self.editor_rpc.mailbox_classify([self.first.id], [tag], [], "pending", self.editor.id)
        self.assertEqual(self.first.thread_id.tag_ids.ids, [tag])
        self.assertEqual(self.first.thread_id.responsible_id, self.editor)
        self.assertEqual(self.first.thread_id.work_state, "pending")
        with self.assertRaises(AccessError):
            self.editor_rpc.mailbox_classify([self.first.id], [other], [])
        with self.assertRaises(AccessError):
            self.reader_rpc.mailbox_classify([self.first.id], [], [tag])
        with self.assertRaises(AccessError):
            self.editor_rpc.mailbox_classify([self.first.id], [], [], None, self.reader.id)
        with self.assertRaises(AccessError):
            self.outside_rpc.mailbox_notes(self.first.id)
        rows=self.reader_rpc.mailbox_list(grouped=False,advanced={"tags":[tag]})["rows"]
        self.assertEqual([r["id"] for r in rows], [self.first.id])
        self.manager_rpc.mailbox_tag_save(self.a.id,tag,"Afiliación","#047857",False)
        with self.assertRaises(UserError):
            self.editor_rpc.mailbox_classify([self.second.id],[tag],[])
        self.editor_rpc.mailbox_classify([self.first.id],[],[tag])
        self.assertFalse(self.first.thread_id.tag_ids)

    def test_notes_are_private_and_follow_thread_merge(self):
        result=self.editor_rpc.mailbox_note_change(self.second.id,False,"Privada")
        note=result["rows"][0]["id"]
        self.assertEqual(self.reader_rpc.mailbox_notes(self.second.id)["rows"][0]["body"],"Privada")
        with self.assertRaises(AccessError):
            self.reader_rpc.mailbox_note_change(self.second.id,False,"Una nota")
        with self.assertRaises(AccessError):
            self.manager_rpc.mailbox_note_change(self.second.id,note,"Change another author")
        self.second.thread_id.sudo()._merge_into(self.first.thread_id.sudo())
        self.assertEqual(self.editor_rpc.mailbox_notes(self.first.id)["rows"][0]["id"],note)
        self.editor_rpc.mailbox_note_change(self.first.id,note,"Corrected")
        self.assertTrue(self.reader_rpc.mailbox_notes(self.first.id)["rows"][0]["edited"])
        self.manager_rpc.mailbox_note_change(self.first.id,note,"",True)
        removed=self.reader_rpc.mailbox_notes(self.first.id)["rows"][0]
        self.assertTrue(removed["removed"])
        self.assertFalse(removed["body"])

    def test_saved_search_private_and_fails_closed_after_revocation(self):
        criteria={"mode":"advanced","account_id":False,"folder_id":False,"query":"","grouped":True,
                  "advanced":{"accounts":[self.a.id],"subject":"Consulta"}}
        fav=self.editor_rpc.mailbox_favorite_save(False,"Queries",criteria)[0]["id"]
        self.assertEqual(self.editor_rpc.mailbox_favorite_open(fav)["advanced"]["accounts"],[self.a.id])
        self.assertEqual(self.reader_rpc.mailbox_favorites(),[])
        with self.assertRaises(AccessError):
            self.reader_rpc.mailbox_favorite_open(fav)
        self.a.sudo().access_ids.filtered(lambda m:m.user_id==self.editor).unlink()
        with self.assertRaises(AccessError):
            self.editor_rpc.mailbox_favorite_open(fav)

    def test_eml_policy_reader_manager(self):
        self.assertTrue(self.a._steg_can_eml("editor"))
        self.assertFalse(self.a._steg_can_eml("reader"))
        self.a.sudo().eml_export="members"
        self.assertTrue(self.a._steg_can_eml("reader"))
        self.a.sudo().eml_export="disabled"
        self.assertFalse(self.a._steg_can_eml("manager"))

    def test_thread_preferences_are_private_and_follow_merge(self):
        self.reader_rpc.mailbox_thread_preference(self.second.id,"pinned",True)
        self.reader_rpc.mailbox_thread_preference(self.second.id,"muted",True)
        self.assertTrue(self.reader_rpc.mailbox_message(self.second.id)["pinned"])
        self.assertFalse(self.editor_rpc.mailbox_message(self.second.id).get("pinned"))
        with self.assertRaises(AccessError):
            self.reader_rpc.mailbox_thread_preference(self.secret.id,"pinned",True)
        self.second.thread_id.sudo()._merge_into(self.first.thread_id.sudo())
        self.first.invalidate_recordset()
        self.assertTrue(self.reader_rpc.mailbox_message(self.first.id)["muted"])
        rows=self.reader_rpc.mailbox_list(mode="pinned")["rows"]
        self.assertEqual(len(rows),1)

    def test_manual_merge_preserves_all_messages_locations_and_future_replies(self):
        Message = self.env["steg.mail.message"].sudo()
        Thread = self.env["steg.mail.thread"].sudo()
        first_thread, second_thread = self.first.thread_id, self.second.thread_id
        existing_reply = Message.create({"account_id": self.a.id, "subject": "Re: Other",
                                         "in_reply_to": "<test-b@example.invalid>"})
        self.assertEqual(existing_reply.thread_id, second_thread)
        tag_a = self.manager_rpc.mailbox_tag_save(self.a.id, False, "Afiliacion A", "#047857")
        tag_b = self.manager_rpc.mailbox_tag_save(self.a.id, False, "Afiliacion B", "#2563eb")
        self.editor_rpc.mailbox_classify([self.first.id], [tag_a], [], "pending", self.manager.id)
        self.editor_rpc.mailbox_classify([self.second.id], [tag_b], [], "resolved", self.editor.id)
        note = self.editor_rpc.mailbox_note_change(self.second.id, False, "Source note")["rows"][0]["id"]
        self.reader_rpc.mailbox_thread_preference(self.second.id, "pinned", True)
        self.reader_rpc.mailbox_thread_preference(self.first.id, "muted", True)
        Folder = self.env["steg.mail.folder"].sudo()
        inbox = Folder.create({"account_id": self.a.id, "name": "INBOX", "wire_key": "INBOX", "is_inbox": True})
        archive = Folder.create({"account_id": self.a.id, "name": "Archive", "wire_key": "Archive"})
        Location = self.env["steg.mail.message.location"].sudo()
        loc_a = Location.create({"message_id": self.first.id, "folder_id": inbox.id,
                                 "uidvalidity": "0000000001", "uid": "0000000001", "is_seen": True})
        loc_b = Location.create({"message_id": self.second.id, "folder_id": archive.id,
                                 "uidvalidity": "0000000001", "uid": "0000000002", "is_flagged": True})
        fields_to_check = ["message_id", "folder_id", "uid", "uidvalidity", "is_seen", "is_deleted", "is_flagged", "remote_present"]
        locations_before = (loc_a | loc_b).read(fields_to_check)
        # Input order differs from the chosen principal. The source also has a
        # message not visible in the selected row; the entire thread moves.
        result = self.editor_rpc.mailbox_merge_threads(
            [[self.second.id, second_thread.id], [self.first.id, first_thread.id]], self.first.id)
        self.assertEqual(result, {"message_id": self.first.id, "thread_id": first_thread.id, "merged_threads": 2})
        self.assertEqual(second_thread.merged_into_id, first_thread)
        self.assertEqual(set(first_thread.message_ids.ids), {self.first.id, self.second.id, existing_reply.id})
        self.assertFalse((self.first | self.second | existing_reply).mapped("merged_into_id"))
        self.assertEqual(set(first_thread.tag_ids.ids), {tag_a, tag_b})
        self.assertEqual(first_thread.work_state, "pending")
        self.assertEqual(first_thread.responsible_id, self.manager)
        self.assertEqual(self.reader_rpc.mailbox_notes(self.first.id)["rows"][0]["id"], note)
        self.assertEqual((loc_a | loc_b).read(fields_to_check), locations_before)
        prefs = self.reader_rpc._mail_thread_preferences([first_thread.id])
        self.assertTrue(prefs[first_thread.id]["pinned"])
        self.assertTrue(prefs[first_thread.id]["muted"])
        # Future replies referencing either of the original Message-IDs join
        # the same conversation, not the old alias.
        follow_a = Message.create({"account_id": self.a.id, "in_reply_to": "<test-a@example.invalid>"})
        follow_b = Message.create({"account_id": self.a.id, "references_header": "<test-b@example.invalid>"})
        self.assertEqual(follow_a.thread_id, first_thread)
        self.assertEqual(follow_b.thread_id, first_thread)
        rows = self.reader_rpc.mailbox_list(mode="all", grouped=True)["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["thread_id"], first_thread.id)
        self.assertEqual(rows[0]["thread_count"], 5)
        self.assertFalse(Thread.search([("id", "=", second_thread.id), ("merged_into_id", "=", False)]))

    def test_manual_merge_rejects_cross_mailbox_read_only_and_stale_selection(self):
        first_thread, second_thread = self.first.thread_id, self.second.thread_id
        valid = [[self.first.id, first_thread.id], [self.second.id, second_thread.id]]
        mixed = [[self.first.id, first_thread.id], [self.secret.id, self.secret.thread_id.id]]
        with self.assertRaises(AccessError):
            self.reader_rpc.mailbox_merge_threads(valid, self.first.id)
        with self.assertRaises(AccessError):
            self.outside_rpc.mailbox_merge_threads(valid, self.first.id)
        with self.assertRaises(AccessError):
            self.editor_rpc.mailbox_merge_threads(mixed, self.first.id)
        with self.assertRaises(UserError):
            self.manager_rpc.mailbox_merge_threads(mixed, self.first.id)
        with self.assertRaises(UserError):
            self.editor_rpc.mailbox_merge_threads(valid, self.secret.id)
        with self.assertRaises(UserError):
            self.editor_rpc.mailbox_merge_threads([[self.first.id, first_thread.id], [True, second_thread.id]], self.first.id)
        self.assertFalse(first_thread.merged_into_id)
        self.assertFalse(second_thread.merged_into_id)
        third = self.env["steg.mail.message"].sudo().create({
            "account_id": self.a.id, "subject": "Third", "message_id_header": "<third@example.invalid>"})
        third_thread = third.thread_id
        # Indexing can change the selected threads after the confirmation
        # dialog opens. The expected IDs guard against an unintended merge.
        second_thread._merge_into(third_thread)
        with self.assertRaises(UserError):
            self.editor_rpc.mailbox_merge_threads(valid, self.first.id)
        self.assertEqual(self.second.thread_id, third_thread)
        self.assertNotEqual(self.first.thread_id, third_thread)
        self.assertFalse(first_thread.merged_into_id)
        self.assertFalse(third_thread.merged_into_id)
