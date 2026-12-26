from unittest.mock import MagicMock
from odoo.tests import tagged
from odoo.addons.steg_mail.tests.common import EncryptedMailCase


@tagged("post_install", "-at_install")
class TestRuleQueue(EncryptedMailCase):
    def test_new_uid_rule_and_backfill(self):
        admin = self.env["res.users"].with_context(no_reset_password=True).create({
            "name":"Rules admin","login":"steg-rules-admin",
            "groups_id":[(6,0,[self.env.ref("steg_mail.group_steg_mail_admin").id])]})
        account = self.env["steg.mail.account"].sudo().create({
            "name":"Rules account","email":"rules@example.invalid","imap_host":"mail.example.invalid",
            "imap_login":"rules@example.invalid","imap_password": "test-imap-password",
            "sync_enabled":True,"imap_write_enabled":True,"rules_enabled":True,
            "access_ids":[(0,0,{"user_id":admin.id,"role":"editor"})]})
        folder = self.env["steg.mail.folder"].sudo().create({
            "account_id":account.id,"name":"INBOX","wire_key":"SU5CT1g=","is_inbox":True,
            "uidvalidity":"0000000001","baseline_uid":"0000000100"})
        self.env["steg.mail.rule"].with_user(admin).create({
            "name":"Stop on query","account_id":account.id,"active":True,"stop_processing":True,
            "condition_ids":[(0,0,{"field":"subject","operator":"contains","value":"query"})]})
        session = MagicMock()
        flags = {"is_seen":False,"is_flagged":False,"is_deleted":False}
        session.headers.return_value = {99:({"subject":"Old query","size_bytes":10,"message_id_header":"<old@example.invalid>"},flags),
                                        101:({"subject":"New query","size_bytes":10,"message_id_header":"<new@example.invalid>"},flags)}
        folder._index_headers(session, "0000000001", [99,101], {})
        jobs = self.env["steg.mail.rule.job"].sudo().search([("account_id","=",account.id)])
        self.assertEqual(len(jobs),1)
        self.assertEqual(jobs.location_id.uid,"0000000101")
        self.assertTrue(jobs._process())  # Stop-only rule does not contact IMAP.
        self.assertEqual(jobs.state,"done")

    def test_local_rule_without_imap_write(self):
        admin = self.env["res.users"].with_context(no_reset_password=True).create({
            "name":"Local rules admin","login":"steg-v07-local-rule-admin",
            "groups_id":[(6,0,[self.env.ref("steg_mail.group_steg_mail_admin").id])]})
        account = self.env["steg.mail.account"].sudo().create({
            "name":"Local rules","email":"local@example.invalid","imap_host":"mail.example.invalid",
            "imap_login":"local","imap_password": "test-imap-password","sync_enabled":True,
            "imap_write_enabled":False,"rules_enabled":True,
            "access_ids":[(0,0,{"user_id":admin.id,"role":"manager"})]})
        folder=self.env["steg.mail.folder"].sudo().create({
            "account_id":account.id,"name":"INBOX","wire_key":"SU5CT1g=","is_inbox":True,
            "uidvalidity":"0000000001","baseline_uid":"0000000000"})
        Message=self.env["steg.mail.message"].with_user(admin)
        tag=Message.mailbox_tag_save(account.id,False,"Legal","#047857")
        self.env["steg.mail.rule"].with_user(admin).create({
            "name":"Classify query","account_id":account.id,"active":True,
            "condition_ids":[(0,0,{"field":"subject","operator":"contains","value":"query"})],
            "add_tag_ids":[(6,0,[tag])],"work_state_action":"pending","responsible_action":"assign","responsible_id":admin.id})
        session=MagicMock()
        flags={"is_seen":False,"is_flagged":False,"is_deleted":False}
        session.headers.return_value={1:({"subject":"New query","size_bytes":10,"message_id_header":"<local@example.invalid>"},flags)}
        folder._index_headers(session,"0000000001",[1],{})
        jobs=self.env["steg.mail.rule.job"].sudo().search([("account_id","=",account.id)])
        self.assertEqual(len(jobs),1)
        self.assertTrue(jobs._process())
        self.assertEqual(jobs.state,"done")
        thread=jobs.location_id.message_id.thread_id
        self.assertEqual(thread.tag_ids.ids,[tag])
        self.assertEqual(thread.work_state,"pending")
        self.assertEqual(thread.responsible_id,admin)
