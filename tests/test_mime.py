import importlib.util
import unittest
from pathlib import Path
from email.message import EmailMessage
from email import policy

spec = importlib.util.spec_from_file_location("steg_mime", Path(__file__).resolve().parents[1] / "steg_mail/services/mime.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class TestMime(unittest.TestCase):
    def test_inert_html_blocks_resources_and_executable_attrs(self):
        raw = '''<html><head><style>@import url(https://evil.invalid);</style></head>
        <body><p onclick="evil()" style="background:url(https://evil.invalid)">Ola
        <img src="https://evil.invalid/pixel"><a href="javascript:evil()">Link</a>
        <script>bad()</script><svg><foreignObject>bad</foreignObject></svg>
        <iframe src="https://evil.invalid/">bad</iframe><b>Adeus</b></p></body></html>'''
        result = m.inert_html(raw)
        self.assertIn("<b>Adeus</b>", result)
        self.assertIn("Link", result)
        for token in ("evil", "onclick", "style", "src=", "<img", "<a ", "bad", "<svg", "<iframe"):
            self.assertNotIn(token, result)

    def test_html_escapes_text_and_corrects_malformed_structure(self):
        safe = m.inert_html("<p><b>&lt;script&gt; &amp; Ola</p>")
        self.assertEqual(safe, "<p><b>&lt;script&gt; &amp; Ola</b></p>")
        self.assertEqual(m.inert_html(safe), safe)

    def test_attachment_metadata_and_content(self):
        msg = EmailMessage()
        msg["Subject"] = "Example"
        msg.set_content("plain body")
        msg.add_alternative("<p>HTML body <img src='http://invalid.example/pixel'></p>", subtype="html")
        msg.add_attachment(b"%PDF-1.4 test", maintype="application", subtype="pdf", filename="../example.pdf")
        raw = msg.as_bytes(policy=policy.SMTP)
        data = m.inspect_message(raw)
        self.assertIn("plain body", data["text"])
        self.assertEqual(data["html"], "<p>HTML body </p>\n")
        attachment, = data["attachments"]
        self.assertEqual(attachment["name"], "example.pdf")
        self.assertEqual(attachment["data"], b"%PDF-1.4 test")
        self.assertEqual(attachment["size_bytes"], len(attachment["data"]))
        self.assertEqual(m.inspect_message(raw)["sha256"], data["sha256"])

    def test_inline_image_downloadable_but_not_embedded(self):
        msg = EmailMessage()
        msg.set_content("plain")
        msg.add_alternative("<p>image<img src='cid:test'></p>", subtype="html")
        rich = msg.get_payload()[1]
        rich.add_related(b"fake png", maintype="image", subtype="png", cid="<test>", filename="image.png")
        result = m.inspect_message(msg.as_bytes(policy=policy.SMTP))
        self.assertNotIn("cid:", result["html"])
        self.assertNotIn("<img", result["html"])
        self.assertEqual([x["name"] for x in result["attachments"]], ["image.png"])

    def test_html_only_to_plain_and_attachment(self):
        msg = EmailMessage()
        msg.set_content("<p>Ola</p><p>Adeus</p>", subtype="html")
        msg.add_attachment("data", filename="test.txt")
        data = m.inspect_message(msg.as_bytes(policy=policy.SMTP))
        self.assertIn("Ola", data["text"])
        self.assertIn("Adeus", data["text"])
        self.assertNotIn("data", data["text"])
        self.assertEqual(len(data["attachments"]), 1)

    def test_reference_tokens_not_subject_and_dedup(self):
        self.assertEqual(m.thread_tokens("<a@x> <b@y>", "<a@x>", "<c@z>"), ["<a@x>", "<b@y>", "<c@z>"])
        self.assertEqual(m.thread_tokens("Re: Meeting", "not a message id", "<bad space>"), [])

    def test_filename_no_path_or_control(self):
        self.assertEqual(m.safe_filename("..\\folder\\test\r\n.pdf", "fallback"), "test.pdf")
        self.assertEqual(m.safe_filename("..", "fallback"), "fallback")


if __name__ == "__main__":
    unittest.main()
