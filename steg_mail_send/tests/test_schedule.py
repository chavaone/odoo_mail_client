import os
import uuid
from unittest.mock import patch

from odoo.tests import tagged
from odoo.addons.steg_mail.tests.common import EncryptedMailCase
from odoo.exceptions import AccessError, UserError


@tagged("post_install", "-at_install")
class TestSchedule(EncryptedMailCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        User = cls.env["res.users"].with_context(no_reset_password=True)
        group = cls.env.ref("steg_mail.group_steg_mail_user")
        cls.editor = User.create({"name":"Schedule editor", "login":"steg-schedule-editor", "tz":"Europe/Madrid",
                                  "groups_id":[(6,0,[group.id])]})
        cls.other = User.create({"name":"Schedule other", "login":"steg-schedule-other",
                                 "groups_id":[(6,0,[group.id])]})
        cls.account = cls.env["steg.mail.account"].sudo().create({
            "name":"Schedule test", "email":"schedule@example.invalid", "imap_host":"mail.example.invalid",
            "imap_login":"schedule@example.invalid", "imap_password": "test-imap-password",
            "smtp_enabled":True,"smtp_host":"mail.example.invalid","smtp_login":"schedule@example.invalid",
            "smtp_password": "test-smtp-password","access_ids":[(0,0,{"user_id":cls.editor.id,"role":"editor"}),
                (0,0,{"user_id":cls.other.id,"role":"editor"})]})

    def test_schedule_edit_and_cancel_without_delivery(self):
        Draft = self.env["steg.mail.outbox"].with_user(self.editor)
        token = str(uuid.uuid4())
        data = {"to":"target@example.invalid","subject":"Scheduled","body_html":"<b>Ola</b>"}
        with patch.dict(os.environ, {"STEG_MAIL_ALLOWED_DB": self.env.cr.dbname}):
            saved = Draft.draft_save(self.account.id, token, data, queue=True, scheduled_at="2099-12-01T10:00")
            read = Draft.draft_read(saved["id"])
            self.assertEqual(read["scheduled_at"], "2099-12-01T10:00")
            self.assertEqual(Draft.draft_list()[0]["state"], "scheduled")
            with self.assertRaises(AccessError):
                Draft.with_user(self.other).draft_read(saved["id"])
            changed = Draft.draft_save(self.account.id, token, data, queue=True, scheduled_at="2099-12-02T11:00",
                                       expected_revision=read["revision"])
            self.assertGreater(changed["revision"], read["revision"])
            with self.assertRaises(UserError):
                Draft.draft_save(self.account.id, token, data, queue=True, scheduled_at="2099-12-03T11:00",
                                 expected_revision=read["revision"])
            Draft.draft_cancel(saved["id"])
        row = self.env["steg.mail.outbox"].sudo().browse(saved["id"])
        self.assertEqual(row.state, "cancelled")
        self.assertFalse(row.sent_message_id)

    def test_undo_send_before_claim_restores_private_draft(self):
        Draft=self.env["steg.mail.outbox"].with_user(self.editor)
        self.account.sudo().smtp_undo_seconds=60
        data={"to":"target@example.invalid","subject":"Undo","body_html":"<p>Text</p>"}
        with patch.dict(os.environ, {"STEG_MAIL_ALLOWED_DB":self.env.cr.dbname}):
            saved=Draft.draft_save(self.account.id,str(uuid.uuid4()),data,queue=True)
            with self.assertRaises(AccessError):
                Draft.with_user(self.other).draft_undo(saved["id"])
            self.assertEqual(Draft.draft_undo(saved["id"]),saved["id"])
            self.assertEqual(Draft.draft_read(saved["id"])["data"]["subject"],"Undo")
            with self.assertRaises(UserError):
                Draft.draft_undo(saved["id"])
