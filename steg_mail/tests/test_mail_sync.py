from datetime import date

from odoo.tests import TransactionCase, tagged


class SimulatedMailbox:
    validity = 1

    def __init__(self):
        self.uids = {2, 5}
        self.seen = True

    def examine(self, key):
        return self.validity

    def search(self, since=None):
        return set(self.uids)

    def headers(self, uids):
        return {uid: ({"subject": f"Message {uid}", "size_bytes": 100},
                      self.flags([uid])[uid]) for uid in uids if uid in self.uids}

    def flags(self, uids):
        return {uid: {"is_seen": self.seen, "is_flagged": False, "is_deleted": False}
                for uid in uids if uid in self.uids}


@tagged("post_install", "-at_install")
class TestMailSync(TransactionCase):
    def test_uid_dedup_and_validity_change(self):
        account = self.env["steg.mail.account"].sudo().create({
            "name": "Simulated", "email": "test@example.invalid", "imap_host": "mail.example.invalid",
            "imap_login": "test", "imap_secret_env": "STEG_MAIL_SECRET_TEST",
        })
        folder = self.env["steg.mail.folder"].sudo().create({
            "account_id": account.id, "name": "INBOX", "wire_key": "SU5CT1g=", "sync_enabled": True,
        })
        remote = SimulatedMailbox()
        since = date(2026, 1, 1)
        Location = self.env["steg.mail.message.location"].sudo()
        domain = [("folder_id", "=", folder.id)]
        self.assertEqual(folder._sync_folder(remote, since, 1), 1)
        self.assertEqual(folder.pending_count, 1)
        self.assertEqual(folder._sync_folder(remote, since, 1), 1)
        self.assertEqual(folder._sync_folder(remote, since, 1), 0)
        self.assertEqual(Location.search_count(domain), 2)
        remote.uids.remove(2)
        remote.seen = False
        folder._sync_folder(remote, since, 10)
        self.assertEqual(Location.search_count(domain + [("remote_present", "=", True)]), 1)
        self.assertFalse(Location.search(domain + [("remote_present", "=", True)]).is_seen)
        remote.validity = 2
        self.assertEqual(folder._sync_folder(remote, since, 10), 1)
        self.assertEqual(Location.search_count(domain), 3)
        self.assertEqual(Location.search_count(domain + [("remote_present", "=", True)]), 1)
