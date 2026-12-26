"""Pure transport and MIME metadata tests (no network or Odoo instance)."""
import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from test_imap_write import writing, transport
from test_outgoing import outgoing

package = types.ModuleType("steg_test_core_services")
package.__path__ = [str(Path(__file__).resolve().parents[1] / "steg_mail" / "services")]
sys.modules[package.__name__] = package
ro = importlib.import_module("steg_test_core_services.imap_readonly")
bs = importlib.import_module("steg_test_core_services.bodystructure")

TEXT = b'("TEXT" "PLAIN" ("CHARSET" "UTF-8") NIL NIL "7BIT" 30 3 NIL NIL NIL NIL)'
PDF = b'("APPLICATION" "PDF" ("NAME" "documento.pdf") NIL NIL "BASE64" 100 NIL ("ATTACHMENT" ("FILENAME" "documento.pdf")) NIL NIL)'


class TestIMAPMetadata(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.session = ro.ReadOnlyIMAP(self.conn)

    def test_modified_utf7_roundtrip(self):
        for value in ("Formación & Acción", "Ourense/Envíos", "日本語", 'Comillas " y barra \\'):
            self.assertEqual(ro.decode_name(ro.encode_name(value)), value)
        with self.assertRaises(ro.MailError):
            ro.encode_name("name\r\nRENAME")
        self.assertEqual(ro.encode_name("a&b"), b"a&-b")

    def test_incremental_reversed_star_range(self):
        self.conn.uid.return_value = ("OK", [b"7 11"])
        self.assertEqual(self.session.search_range(12), set())
        self.conn.uid.assert_called_with("SEARCH", None, "UID", "12:*")
        self.conn.uid.return_value = ("OK", [b"7 11 12 13"])
        self.assertEqual(self.session.search_range(12, 12), {12})

    def test_exact_uid_search_and_max(self):
        self.conn.uid.return_value = ("OK", [b"3 4 9"])
        self.assertEqual(self.session.search_exact([4, 9]), {4,9})
        self.conn.uid.assert_called_with("SEARCH", None, "UID", "4,9")
        self.conn.uid.reset_mock()
        self.assertEqual(self.session.search_range(4294967296), set())
        self.conn.uid.assert_not_called()

    def test_bodystructure_no_attachment_and_pdf(self):
        self.assertEqual(bs.fetch_hint(b"1 (UID 1 BODYSTRUCTURE " + TEXT + b")"), (1, []))
        mixed = b'(' + TEXT + PDF + b' "MIXED" ("BOUNDARY" "a") NIL NIL NIL)'
        self.assertEqual(bs.fetch_hint(b"1 (UID 8 BODYSTRUCTURE " + mixed + b")"), (8,[("documento.pdf","application/pdf")]))
        self.assertEqual(bs.fetch_hint(b"1 (BODYSTRUCTURE " + mixed + b" UID 8)"), (8,[("documento.pdf","application/pdf")]))

    def test_bodystructure_unknown_and_spoofed_uid(self):
        self.assertIsNone(bs.fetch_hint(b'1 (UID 2 BODYSTRUCTURE ("TEXT" "PLAIN" NIL NIL NIL "7BIT" 2 1))'))
        self.assertIsNone(bs.fetch_hint(b'1 (UID 2 BODYSTRUCTURE ("TEXT" "PLAIN" {3}'))
        self.assertIsNone(bs.fetch_hint(b'1 (BODYSTRUCTURE ' + PDF.replace(b'documento.pdf',b'UID 55') + b')'))
        self.assertIsNone(bs.fetch_hint(b"1 (BODYSTRUCTURE " + b"("*300 + b")"*300 + b")"))

    def test_attachment_metadata_read_only(self):
        self.conn.uid.return_value = ("OK", [b"1 (UID 9 BODYSTRUCTURE " + PDF + b")",
                                                b"2 (UID 99 BODYSTRUCTURE " + TEXT + b")"])
        self.assertEqual(self.session.attachment_hints([9]), {9:[("documento.pdf","application/pdf")]})
        self.conn.uid.assert_called_once_with("FETCH","9","(UID BODYSTRUCTURE)")

    def test_special_use_flags(self):
        folders = ro.parse_list([b'(\\Archive) "/" Archive',b'(\\Trash) "/" Trash',b'(\\Drafts) "/" Drafts'])
        self.assertTrue(folders[0]["is_archive"])
        self.assertTrue(folders[1]["is_trash"])
        self.assertTrue(all(f["is_special"] for f in folders))

    def test_create_and_rename_only(self):
        session = MagicMock()
        session.conn.create.return_value = ("OK", [])
        session.conn.rename.return_value = ("OK", [])
        old = transport.wire_key(transport.encode_name("A & B"))
        dest = transport.wire_key(transport.encode_name("Formación"))
        writing.create_folder(session, old)
        writing.rename_folder(session, old, dest)
        session.conn.create.assert_called_once_with(transport.mailbox_arg(old))
        session.conn.rename.assert_called_once_with(transport.mailbox_arg(old), transport.mailbox_arg(dest))
        session.conn.uid.assert_not_called()

    def test_reject_cross_field_duplicate_on_send_not_draft(self):
        data = {"to":"user@example.org", "bcc":"USER@example.org", "subject":"Test","body":"Hi"}
        self.assertEqual(outgoing.normalized(data)["bcc"],"USER@example.org")
        with self.assertRaises(outgoing.ComposeError):
            outgoing.normalized(data, require_recipient=True)
