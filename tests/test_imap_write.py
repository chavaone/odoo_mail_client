"""Mock IMAP writes: exact UID/generation, no destructive fallback."""
import importlib.util
import pathlib
import sys
import unittest
from unittest.mock import MagicMock, patch

base = pathlib.Path(__file__).resolve().parents[1]
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result
transport = load("steg_transport", base / "steg_mail/services/imap_readonly.py")
with patch.dict(sys.modules, {"odoo.addons.steg_mail.services.imap_readonly": transport}):
    writing = load("steg_writing", base / "steg_mail_send/services/imap_write.py")


class TestImapWrite(unittest.TestCase):
    def setUp(self):
        self.session = MagicMock()
        self.session.conn.select.return_value = ("OK", [])
        self.session.conn.response.return_value = ("UIDVALIDITY", [b"123"])
        self.session.flags.return_value = {4: {"is_seen": True, "is_flagged": False, "is_deleted": False}}
        self.session.conn.uid.return_value = ("OK", [])
        self.session.conn.capabilities = ("IMAP4rev1", "MOVE")
        self.key = transport.wire_key(b"INBOX")
        self.dest = transport.wire_key(b"Archive")

    def test_flag_is_uid_store_only(self):
        self.session.flags.side_effect = [
            {4: {"is_seen": False, "is_flagged": False, "is_deleted": False}},
            {4: {"is_seen": True, "is_flagged": False, "is_deleted": False}},
        ]
        writing.set_flag(self.session, self.key, 123, 4, "Seen", True)
        self.session.conn.uid.assert_called_once_with("STORE", "4", "+FLAGS.SILENT", "(\\Seen)")

    def test_generation_mismatch_never_writes(self):
        with self.assertRaises(transport.MailError):
            writing.set_flag(self.session, self.key, 999, 4, "Seen", True)
        self.session.conn.uid.assert_not_called()

    def test_move_capability_no_fallback(self):
        self.session.conn.capabilities = ("IMAP4rev1",)
        with self.assertRaises(transport.MailError):
            writing.move(self.session, self.key, 123, 4, self.dest)
        self.session.conn.uid.assert_not_called()
        self.session.conn.capabilities = ("IMAP4rev1", "MOVE")
        writing.move(self.session, self.key, 123, 4, self.dest)
        self.session.conn.uid.assert_called_once_with("MOVE", "4", transport.mailbox_arg(self.dest))

    def test_explicit_copy_does_not_move_or_delete(self):
        writer=writing.SelectedMailbox(self.session)
        uid,_=writer.prepare(self.key,123,4)
        writer.copy(uid,self.dest)
        self.session.conn.uid.assert_called_once_with("COPY","4",transport.mailbox_arg(self.dest))
