"""Regression cases for maintenance 0.6.1 without Odoo or external servers."""
import importlib
from email.message import EmailMessage
from unittest import TestCase
from unittest.mock import MagicMock, patch

from test_imap_metadata import ro, bs, PDF, outgoing, writing, transport
from test_mime import m

plan = importlib.import_module("steg_test_core_services.sync_plan")


class TestScanPlan(TestCase):
    def test_uid_window_is_bounded_and_can_advance_over_empty_range(self):
        self.assertEqual(plan.scan_end(100, 1000000, 10), 5100)
        self.assertEqual(plan.scan_end(100, 150, 100), 150)
        self.assertIsNone(plan.scan_end(100, None, 100))
        self.assertEqual(plan.advance(100, [], [], set(), [], 5100), 5100)

    def test_retry_gap_does_not_block_recent_uid(self):
        gaps = []
        self.assertEqual(plan.advance(5, [6, 7], [6, 7], {7}, gaps, 7), 7)
        self.assertEqual(gaps, [6])
        self.assertEqual(plan.rotate_retries(gaps, [6], {6}), [])

    def test_full_retry_queue_cannot_skip_untracked_gap(self):
        gaps = list(range(1, plan.MAX_RETRIES + 1))
        uid = plan.MAX_RETRIES + 1
        self.assertEqual(plan.advance(uid - 1, [uid, uid + 1], [uid, uid + 1], {uid + 1}, gaps, uid + 1), uid - 1)
        self.assertEqual(len(gaps), plan.MAX_RETRIES)

    def test_round_robin_batch_one_visits_all_lanes(self):
        turn, visits = 0, []
        for _ in range(5):
            chosen, turn = plan.allocate([100], [10], [50], 1, turn)
            self.assertEqual(sum(map(len, chosen.values())), 1)
            visits.extend(key for key, values in chosen.items() if values)
        self.assertEqual(visits.count("recent"), 3)
        self.assertIn("history", visits)
        self.assertIn("retry", visits)

    def test_retry_queue_rotation_and_validation(self):
        self.assertEqual(plan.retry_queue([7, -1, True, 7, "8", 8]), [7, 8])
        self.assertEqual(plan.rotate_retries([1, 2, 3], [1, 2], {2}), [3, 1])

    def test_partial_batch_does_not_advance_past_unselected_uid(self):
        self.assertEqual(plan.advance(5, [6, 7, 12], [6, 7], {6, 7}, [], 15), 7)


class TestTransportRobustness(TestCase):
    def test_missing_search_is_not_empty(self):
        for data in ([], [None], [b"invalid"], [b"0"], [b"4294967296"]):
            with self.subTest(data=data), self.assertRaises(ro.MailError):
                ro.ReadOnlyIMAP._search_uids(data)
        self.assertEqual(ro.ReadOnlyIMAP._search_uids([b""]), set())

    def test_uidnext_optional(self):
        conn = MagicMock()
        conn.select.return_value = ("OK", [])
        conn.response.side_effect = [("UIDVALIDITY", [b"5"]), ("UIDNEXT", [b"987"]),
                                     ("UIDVALIDITY", [b"5"]), ("UIDNEXT", [None])]
        session = ro.ReadOnlyIMAP(conn)
        self.assertEqual(session.examine(ro.wire_key(b"INBOX")), 5)
        self.assertEqual(session.uidnext, 987)
        session.examine(ro.wire_key(b"INBOX"))
        self.assertIsNone(session.uidnext)

    def test_bad_header_does_not_drop_later_valid_header(self):
        conn = MagicMock()
        conn.uid.return_value = ("OK", [
            (b"1 (UID 6 FLAGS (\\Seen) BODY[HEADER] {12}", b"Subject: X\r\n"), b")",
            (b"2 (UID 7 FLAGS () RFC822.SIZE 100 BODY[HEADER] {14}", b"Subject: Good\r\n"), b")",
        ])
        result = ro.ReadOnlyIMAP(conn).headers([6, 7])
        self.assertEqual(set(result), {7})
        self.assertEqual(result[7][0]["subject"], "Good")
        self.assertIn("<0.", conn.uid.call_args.args[-1])

    def test_bodystructure_reassembles_literal(self):
        literal = b"documento.pdf"
        data = [(b'1 (UID 9 BODYSTRUCTURE ' + PDF.replace(b'"documento.pdf"', b'{13}', 1).split(b'{13}', 1)[0] + b'{13}', literal),
                PDF.replace(b'"documento.pdf"', b'{13}', 1).split(b'{13}', 1)[1] + b")"]
        entries = list(bs.fetch_entries(data))
        self.assertEqual([bs.fetch_hint(entry) for entry in entries], [(9, [("documento.pdf", "application/pdf")])])
        data[0] = (data[0][0], b"x")
        self.assertEqual(list(bs.fetch_entries(data)), [])

    def test_bodystructure_extended_filename_and_incomplete_entry(self):
        extended = PDF.replace(b'"FILENAME" "documento.pdf"', b'"FILENAME*0*" "utf-8\'\'formaci%C3" "FILENAME*1*" "%B3n.pdf"')
        self.assertEqual(bs.fetch_hint(b"1 (UID 9 BODYSTRUCTURE " + extended + b")"),
                         (9, [("formación.pdf", "application/pdf")]))
        self.assertIsNone(bs.fetch_hint(b"1 (UID 9 BODYSTRUCTURE " + extended))
        self.assertIsNone(bs.fetch_hint(b"1 (UID 9 BODYSTRUCTURE " + extended.replace(b'FILENAME*1*', b'FILENAME*2*') + b")"))


class TestWriteReuse(TestCase):
    def setUp(self):
        self.session = MagicMock()
        self.session.conn.select.return_value = ("OK", [])
        self.session.conn.response.side_effect = [
            ("UIDVALIDITY", [b"123"]), ("UIDVALIDITY", [None]),
            ("UIDVALIDITY", [b"321"]),
        ]
        self.session.flags.side_effect = lambda uids: {
            uid: {"is_seen": True, "is_flagged": False, "is_deleted": False} for uid in uids}
        self.key = transport.wire_key(b"INBOX")

    def test_reuse_selection_noop_and_generation_change(self):
        writer = writing.SelectedMailbox(self.session)
        for uid in (4, 5):
            remote_uid, flags = writer.prepare(self.key, 123, uid)
            self.assertEqual(writer.flag(remote_uid, flags, "Seen", True), flags)
        self.session.conn.select.assert_called_once()
        self.session.conn.uid.assert_not_called()
        with self.assertRaises(transport.MailError):
            writer.prepare(self.key, 123, 6)
        self.assertIsNone(writer.selected)
        self.session.conn.uid.assert_not_called()

    def test_store_success_without_confirmation_is_uncertain(self):
        writer = writing.SelectedMailbox(self.session)
        self.session.conn.uid.return_value = ("OK", [])
        uid, flags = writer.prepare(self.key, 123, 4)
        with self.assertRaises(transport.MailError):
            writer.flag(uid, flags, "Flagged", True)
        self.assertIsNone(writer.selected)
        self.session.conn.uid.assert_called_once()


class TestMimeAndAddress(TestCase):
    def test_invalid_recipient_never_silently_removed(self):
        for text in ("bad", "valid@example.org, bad", "Group: valid@example.org;",
                     "a@-example.org", "a@example..org", "a@x" + "x"*63 + ".org"):
            with self.subTest(text=text), self.assertRaises(outgoing.ComposeError):
                outgoing.addresses(text)
        self.assertEqual(outgoing.addresses('"Surname, Name" <A@EXAMPLE.ORG>, a@example.org'), ["A@example.org"])

    def test_metadata_only_and_selected_attachment_decode(self):
        msg = EmailMessage()
        msg.set_content("Body")
        msg.add_attachment(b"one", maintype="application", subtype="octet-stream", filename="one.bin")
        msg.add_attachment(b"two", maintype="application", subtype="octet-stream", filename="two.bin")
        raw = msg.as_bytes()
        attachments = m.inspect_message(raw, include_data=False)["attachments"]
        self.assertEqual([part["size_bytes"] for part in attachments], [3, 3])
        self.assertTrue(all("data" not in part for part in attachments))
        with patch.object(m, "_bytes_for", wraps=m._bytes_for) as decoder:
            self.assertEqual(m.extract_attachment(raw, attachments[1]["part_key"]), ("two.bin", b"two"))
            decoder.assert_called_once()

    def test_small_cached_preview(self):
        self.assertEqual(m.preview_snippet("  First\n\n second\t third "), "First second third")
        self.assertLessEqual(len(m.preview_snippet("a" * 10000)), 200)
