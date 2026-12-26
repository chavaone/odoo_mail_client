"""Standard-library tests; no Odoo installation or real mailbox required."""
import importlib.util
import os
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch
from test_mime import m as mime

spec = importlib.util.spec_from_file_location("imap_readonly", Path(__file__).resolve().parents[1] / "steg_mail/services/imap_readonly.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class FakeIMAP:
    def __init__(self):
        self.calls = []
    def list(self, *args):
        self.calls.append(("LIST", *args))
        return "OK", [b'(\\HasNoChildren) "/" INBOX', b'(\\Sent) "/" "Enviados"']
    def select(self, name, readonly=False):
        self.calls.append(("EXAMINE" if readonly else "SELECT", name))
        return "OK", [b"2"]
    def response(self, code):
        return code, [b"4294967295"]
    def uid(self, command, *args):
        self.calls.append((command, *args))
        if command == "SEARCH":
            return "OK", [b"17 4294967295"]
        if "HEADER.FIELDS" in args[1]:
            raw = b"Subject: =?UTF-8?B?T2zDoQ==?=\r\nFrom: example@example.invalid\r\nMessage-ID: <a@example.invalid>\r\nDate: Tue, 1 Dec 2026 10:00:00 +0100\r\n\r\n"
            return "OK", [(b'1 (UID 17 RFC822.SIZE 123 INTERNALDATE "01-Dec-2026 10:00:00 +0100" BODY[HEADER.FIELDS (DATE SUBJECT)] {123}', raw),
                          b' FLAGS (\\Seen))']
        if "BODY.PEEK[]" in args[1]:
            return "OK", [(b"1 (BODY[]<0> {50}", b"Content-Type: text/plain\r\n\r\nOla"), b" UID 17)"]
        return "OK", [b"1 (UID 17 FLAGS (\\Flagged))"]


class TransportTests(unittest.TestCase):
    def test_database_guard_and_missing_password(self):
        with patch.dict(os.environ, {"STEG_MAIL_ALLOWED_DB": "one"}, clear=True):
            m.assert_allowed_db("one")
            for db in ("clone", "", None):
                with self.assertRaises(m.MailError):
                    m.assert_allowed_db(db)
            with patch.object(m.imaplib, "IMAP4_SSL") as connect:
                with self.assertRaises(m.MailError):
                    with m.connect("one", "mail.invalid", 993, "ssl", "name", password=""):
                        pass
                connect.assert_not_called()

    def test_guard_before_network(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(m.imaplib, "IMAP4_SSL") as connect:
            with self.assertRaises(m.MailError):
                with m.connect("clone", "mail.invalid", 993, "ssl", "name", password="test-password"):
                    pass
            connect.assert_not_called()

    def test_folders_and_quoted_names(self):
        rows = m.parse_list([b'(\\Noselect) "/" "Parent"', b'(\\Sent) "/" "Env&AO0-ados"',
                             (b'(\\HasNoChildren) NIL {7}', b'a"b\\c d'), b''])
        self.assertFalse(rows[0]["selectable"])
        self.assertEqual(rows[1]["name"], "Envíados")
        self.assertTrue(rows[1]["is_sent"])
        self.assertEqual(m.mailbox_arg(rows[2]["wire_key"]), b'"a\\"b\\\\c d"')
        with self.assertRaises(m.MailError):
            m.mailbox_arg(m.wire_key(b"foo\r\nbar"))

    def test_readonly_and_uid_search(self):
        conn = FakeIMAP()
        session = m.ReadOnlyIMAP(conn)
        self.assertEqual(len(session.folders()), 2)
        self.assertEqual(session.examine(m.wire_key(b"INBOX")), 4294967295)
        self.assertEqual(session.search(date(2026,12,1)), {17,4294967295})
        self.assertEqual(conn.calls[-1], ("SEARCH", None, "SINCE", "01-Dec-2026"))
        self.assertEqual(conn.calls[1][0], "EXAMINE")

    def test_headers_flags_and_preview_are_peek_only(self):
        conn = FakeIMAP()
        session = m.ReadOnlyIMAP(conn)
        result = session.headers([17])
        header, flags = result[17]
        self.assertEqual(header["subject"], "Olá")
        self.assertEqual(header["message_date"], datetime(2026,12,1,9))
        self.assertTrue(flags["is_seen"])
        self.assertTrue(session.flags([17])[17]["is_flagged"])
        self.assertEqual(mime.inspect_message(session.fetch_raw(17, 1000))["text"], "Ola")
        self.assertTrue(all(call[0] == "FETCH" for call in conn.calls))
        self.assertIn("BODY.PEEK[HEADER.FIELDS", conn.calls[0][2])
        self.assertIn("BODY.PEEK[]", conn.calls[2][2])

    def test_html_preview_no_remote_or_scripts(self):
        raw = b"Content-Type: text/html; charset=utf-8\r\n\r\n<html><head><style>hidden</style></head><body><p>Ola</p><img src='https://invalid.example/a'><script>alert(1)</script><p>Adeus</p></body></html>"
        preview = mime.inspect_message(raw)["text"]
        self.assertIn("Ola", preview)
        self.assertIn("Adeus", preview)
        self.assertNotIn("alert", preview)
        self.assertNotIn("https:", preview)
        self.assertNotIn("hidden", preview)

    def test_attachment_not_rendered_as_body(self):
        raw = b"Content-Type: multipart/mixed; boundary=X\r\n\r\n--X\r\nContent-Type: text/plain\r\n\r\nreal body\r\n--X\r\nContent-Type: text/plain\r\nContent-Disposition: attachment; filename=test.txt\r\n\r\nattachment content\r\n--X--\r\n"
        self.assertEqual(mime.inspect_message(raw)["text"], "real body")

    def test_preview_length_limit(self):
        session = m.ReadOnlyIMAP(FakeIMAP())
        with self.assertRaises(m.MailError):
            session.fetch_raw(17, 2)

    def test_logout_without_close(self):
        fake = FakeIMAP()
        fake.login = lambda *a: None
        fake.logout = lambda: fake.calls.append(("LOGOUT",))
        with patch.dict(os.environ, {"STEG_MAIL_ALLOWED_DB":"test"}, clear=True), patch.object(m.imaplib, "IMAP4_SSL", return_value=fake):
            with m.connect("test", "mail.invalid", 993, "ssl", "user", password="test-password") as session:
                session.examine(m.wire_key(b"INBOX"))
        self.assertEqual(fake.calls[-1], ("LOGOUT",))

    def test_remote_search_uses_literal_and_only_search(self):
        conn = FakeIMAP()
        session = m.ReadOnlyIMAP(conn)
        self.assertEqual(session.search_text('afiliación "Lugo"'), {17, 4294967295})
        self.assertEqual(conn.calls[-1], ("SEARCH", "CHARSET", "UTF-8", "TEXT"))
        self.assertIsNone(conn.literal)
        with self.assertRaises(m.MailError):
            session.search_text("bad\r\nQUERY")

    def test_raw_requires_complete_message_when_expected_size_known(self):
        session = m.ReadOnlyIMAP(FakeIMAP())
        raw = session.fetch_raw(17, 1000)
        self.assertEqual(session.fetch_raw(17, 1000, len(raw)), raw)
        with self.assertRaises(m.MailError):
            session.fetch_raw(17, 1000, len(raw) + 1)


if __name__ == "__main__":
    unittest.main()
