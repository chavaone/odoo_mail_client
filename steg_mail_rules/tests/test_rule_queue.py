from unittest.mock import MagicMock
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestRuleQueue(TransactionCase):
    def test_new_uid_rule_and_backfill(self):
        admin = self.env["res.users"].with_context(no_reset_password=True).create({
            "name":"Rules admin","login":"steg-rules-admin",
            "groups_id":[(6,0,[self.env.ref("steg_mail.group_steg_mail_admin").id])]})
        account = self.env["steg.mail.account"].sudo().create({
            "name":"Rules account","email":"rules@example.invalid","imap_host":"mail.example.invalid",
            "imap_login":"rules@example.invalid","imap_secret_env":"STEG_MAIL_SECRET_TEST",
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
