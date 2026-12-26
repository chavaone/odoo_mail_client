from unittest.mock import MagicMock
from odoo.tests import tagged
from odoo.addons.steg_mail.tests.common import EncryptedMailCase


@tagged("post_install", "-at_install")
class TestNotice(EncryptedMailCase):
    def test_optin_and_single_consumption(self):
        group = self.env.ref("steg_mail.group_steg_mail_user")
        User = self.env["res.users"].with_context(no_reset_password=True)
        member = User.create({"name":"Notify member","login":"steg-notify-member","groups_id":[(6,0,[group.id])]})
        other = User.create({"name":"Notify other","login":"steg-notify-other","groups_id":[(6,0,[group.id])]})
        account = self.env["steg.mail.account"].sudo().create({
            "name":"Notice account","email":"notice@example.invalid","imap_host":"mail.example.invalid",
            "imap_login":"notice@example.invalid","imap_password": "test-imap-password",
            "access_ids":[(0,0,{"user_id":member.id}),(0,0,{"user_id":other.id})]})
        folder = self.env["steg.mail.folder"].sudo().create({
            "account_id":account.id,"name":"INBOX","wire_key":"SU5CT1g=","is_inbox":True,
            "uidvalidity":"0000000001","baseline_uid":"0000000100"})
        self.env["steg.mail.notify.preference"].with_user(member).notification_set(account.id,True)
        session = MagicMock()
        flags = {"is_seen":False,"is_flagged":False,"is_deleted":False}
        session.headers.return_value = {99:({"subject":"Old","size_bytes":10,"message_id_header":"<old@example.invalid>"},flags),
                                        101:({"subject":"New","size_bytes":10,"message_id_header":"<new@example.invalid>"},flags)}
        folder._index_headers(session, "0000000001", [99,101], {})
        notice = self.env["steg.mail.notify.notice"]
        self.assertEqual(notice.with_user(other).notification_consume(), [])
        result = notice.with_user(member).notification_consume()
        self.assertEqual(result, [{"account_id":account.id,"name":account.name,"count":1}])
        self.assertEqual(notice.with_user(member).notification_consume(), [])
