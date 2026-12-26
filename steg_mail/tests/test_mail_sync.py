from datetime import date

from odoo.tests import tagged
from odoo.addons.steg_mail.tests.common import EncryptedMailCase


class SimulatedMailbox:
    validity = 1
    uidnext = None

    def __init__(self):
        self.uids = {2, 5}
        self.seen = True
        self.full_searches = 0
        self.failed_uids = set()

    def examine(self, key):
        return self.validity

    def search(self, since=None):
        self.full_searches += 1
        return set(self.uids)

    def search_range(self, low, high=None, since=None):
        return {uid for uid in self.uids if uid >= low and (high is None or uid <= high)}

    def search_exact(self, uids):
        return self.uids & set(uids)

    def headers(self, uids):
        return {uid: ({"subject": f"Message {uid}", "size_bytes": 100},
                      self.flags([uid])[uid]) for uid in uids if uid in self.uids and uid not in self.failed_uids}

    def attachment_hints(self, uids):
        return {uid: [] for uid in uids if uid in self.uids}

    def flags(self, uids):
        return {uid: {"is_seen": self.seen, "is_flagged": False, "is_deleted": False}
                for uid in uids if uid in self.uids}


@tagged("post_install", "-at_install")
class TestMailSync(EncryptedMailCase):
    def test_uid_dedup_and_validity_change(self):
        account = self.env["steg.mail.account"].sudo().create({
            "name": "Simulated", "email": "test@example.invalid", "imap_host": "mail.example.invalid",
            "imap_login": "test", "imap_password": "test-imap-password",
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

    def test_incremental_fast_path_and_unfetched_gap(self):
        account = self.env["steg.mail.account"].sudo().create({
            "name": "Incremental", "email": "incremental@example.invalid", "imap_host": "mail.example.invalid",
            "imap_login": "test", "imap_password": "test-imap-password",
        })
        folder = self.env["steg.mail.folder"].sudo().create({
            "account_id": account.id, "name": "INBOX", "wire_key": "SU5CT1g=", "sync_enabled": True,
        })
        remote = SimulatedMailbox()
        since = date(2026, 1, 1)
        folder._sync_folder(remote, since, 10)
        before = remote.full_searches
        remote.uids |= {6, 7}
        remote.failed_uids = {6}
        self.assertEqual(folder._sync_folder(remote, since, 10), 1)
        self.assertEqual(int(folder.incremental_uid), 7)
        self.assertEqual(folder.retry_uids, [6])
        self.assertEqual(folder.retry_count, 1)
        remote.uids.add(8)
        self.assertEqual(folder._sync_folder(remote, since, 10), 1)
        self.assertEqual(int(folder.incremental_uid), 8)
        self.assertEqual(folder.retry_uids, [6])
        remote.failed_uids.clear()
        self.assertEqual(folder._sync_folder(remote, since, 10), 1)
        self.assertEqual(int(folder.incremental_uid), 8)
        self.assertEqual(folder.retry_uids, [])
        self.assertEqual(folder.retry_count, 0)
        self.assertEqual(remote.full_searches, before)
