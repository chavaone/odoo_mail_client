import importlib
from email import policy
from email.parser import BytesParser
from unittest import TestCase

from test_imap_metadata import outgoing
from test_richtext_templates_rules import matching

export = importlib.import_module("steg_test_core_services.export")


class TestPreviewAndExport(TestCase):
    def test_allowlisted_magic(self):
        for mime, data, kind in [
            ("application/pdf", b"%PDF-1.7\n...", "pdf"),
            ("image/png", b"\x89PNG\r\n\x1a\n...", "image/png"),
            ("image/jpeg", b"\xff\xd8\xff...", "image/jpeg"),
            ("image/gif", b"GIF89a...", "image/gif"),
            ("image/webp", b"RIFF\x00\x00\x00\x00WEBP...", "image/webp"),
            ("text/csv", b"A,B\n1,2", "text/plain"),
        ]:
            with self.subTest(mime=mime):
                self.assertEqual(export.preview_kind(mime, data), kind)

    def test_never_preview_active_html_svg_office_or_spoofed_pdf(self):
        for mime, data in [
            ("image/svg+xml", b"<svg/>"), ("text/html", b"<script>bad</script>"),
            ("application/pdf", b"<html>not a PDF</html>"), ("image/png", b"<svg/>"),
            ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"PK..."),
        ]:
            self.assertIsNone(export.preview_kind(mime, data))

    def test_preview_size_and_binary_text(self):
        self.assertIsNone(export.preview_kind("text/plain", b"x" * (export.TEXT_LIMIT + 1)))
        self.assertIsNone(export.preview_kind("application/pdf", b"%PDF-1.7" + b"x" * export.PREVIEW_LIMIT))
        self.assertIsNone(export.preview_kind("text/plain", b"a\0b"))

    def test_eml_exact_no_bcc_original(self):
        raw = b"From: a@example.invalid\r\nTo: b@example.invalid\r\nSubject: Ola\r\n\r\nBody"
        self.assertTrue(export.eml_exportable(raw))
        self.assertFalse(export.eml_exportable(raw.replace(b"Subject:", b"Bcc: c@example.invalid\r\nSubject:")))
        self.assertFalse(export.eml_exportable(raw.replace(b"Subject:", b"Resent-Bcc: c@example.invalid\r\nSubject:")))
        self.assertFalse(export.eml_exportable(raw.replace(b"Subject:", b"bCc: c@example.invalid\r\nSubject:")))
        # A Bcc-like string in the body is not a header.
        self.assertTrue(export.eml_exportable(raw + b"\r\nBcc: discussion only"))
        self.assertFalse(export.eml_exportable(b"unparseable"))
        self.assertFalse(export.eml_exportable(b"Subject: X\r\nMalformed line\r\n\r\nbody"))


class TestSignatures(TestCase):
    def test_snapshot_is_combined_once_and_not_mutated(self):
        draft = {"to":"to@example.invalid", "subject":"test", "body_html":"<p>Message</p>",
                 "signature_id":12, "signature_html":"<p>Signature <b>STEG</b></p>"}
        normalized = outgoing.normalized(draft, require_recipient=True)
        self.assertNotIn("Signature", normalized["body_html"])
        raw, sender, envelope = outgoing._build_normalized("from@example.invalid", normalized)
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        text = msg.get_body(("plain",)).get_content()
        html = msg.get_body(("html",)).get_content()
        self.assertEqual(text.count("Signature STEG"), 1)
        self.assertEqual(html.count("Signature"), 1)
        self.assertIn("Message", html)
        self.assertNotIn("Signature", normalized["body_html"])
        self.assertEqual(envelope, ["to@example.invalid"])
        self.assertIn("Signature", outgoing.combined_body(normalized)[1])

    def test_signature_is_sanitized_and_invalid_selection_rejected(self):
        draft = {"to":"a@example.invalid", "body_html":"<b>Ola</b>",
                 "signature_id":5, "signature_html":"<script>bad()</script><p onclick='bad()'>STEG</p>"}
        values = outgoing.normalized(draft)
        self.assertNotIn("bad", values["signature_html"])
        self.assertIn("STEG", values["signature_html"])
        no_signature = outgoing.normalized({"body_html": "<p>Ola</p>"})
        self.assertEqual(outgoing.combined_body(no_signature)[1], no_signature["body_html"])
        with self.assertRaises(outgoing.ComposeError):
            outgoing.normalized({"signature_id": -1})
        with self.assertRaises(outgoing.ComposeError):
            outgoing.normalized({"signature_html":"x"*16001})


class TestLocalRulePlanning(TestCase):
    def test_local_actions_order_and_terminal_move(self):
        add = {"add":[7],"remove":[],"state":"pending","responsible":None,"only_unclassified":True,"only_unassigned":True}
        remove = {"add":[],"remove":[7],"state":None,"responsible":False,"only_unclassified":True,"only_unassigned":False}
        plan = matching.plan_actions([{"name":"first","classification":add},
            {"name":"second","classification":remove,"move":6}, {"name":"never","classification":add}])
        self.assertEqual(plan["classifications"], [add,remove])
        self.assertEqual(plan["move"],6)
        self.assertEqual(plan["matched"],["first","second"])

    def test_keep_only_is_not_local_action(self):
        self.assertEqual(matching.plan_actions([{"name":"no change","classification":{
            "add":[],"remove":[],"state":None,"responsible":None}}])["classifications"],[])
