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
