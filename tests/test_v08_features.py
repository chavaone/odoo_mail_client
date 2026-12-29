"""Regression tests for the v0.8 reader, search and outbound MIME."""
import base64
import importlib.util
from io import BytesIO
from pathlib import Path
from unittest import TestCase
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser

from PIL import Image
from test_mime import m as mime
from test_imap_metadata import outgoing

spec = importlib.util.spec_from_file_location("quick_search", Path(__file__).resolve().parents[1] / "steg_mail/services/search.py")
search = importlib.util.module_from_spec(spec)
spec.loader.exec_module(search)


def png():
    output = BytesIO()
    Image.new("RGB", (4, 4), "red").save(output, "PNG")
    return output.getvalue()


class ReaderTests(TestCase):
    def test_reader_preserves_safe_formatting_links_and_blocks_network(self):
        html = """<p style="color:#ff0000;background:url(https://evil.invalid);position:fixed" onclick="bad()">Hello
        <a href="https://example.invalid/path">Link</a><a href="javascript:bad()">Bad</a>
        <img src="https://example.invalid/pixel" onerror="bad()">
        <img src="cid:test"><img src="data:image/svg+xml,bad">
        <script>bad()</script><iframe src="https://evil.invalid"></iframe></p>"""
        cached = mime.reader_html(html)
        self.assertIn('style="color: #ff0000"', cached)
        self.assertIn('href="https://example.invalid/path"', cached)
        self.assertIn('rel="noopener noreferrer"', cached)
        self.assertIn('data-steg-remote="https://example.invalid/pixel"', cached)
        self.assertNotIn('src="https:', cached)
        self.assertNotIn('position:', cached)
        self.assertNotIn('javascript:', cached)
        self.assertNotIn("onerror", cached)
        self.assertNotIn("bad()",cached)
        rendered = mime.reader_html(cached, {"test":"/steg_mail/inline/42"})
        self.assertIn('src="/steg_mail/inline/42"', rendered)
        self.assertNotIn('src="https:', rendered)
        self.assertNotIn("evil.invalid", rendered)

    def test_mime_list_headers_and_cid(self):
        msg=EmailMessage()
        msg["List-Id"]="Example <example.invalid>"
        msg["List-Unsubscribe"]="<https://example.invalid/unsub>"
        msg["Bcc"]="private@example.invalid"
        msg.set_content("plain")
        msg.add_alternative("<img src='cid:test'>", subtype="html")
        msg.get_payload()[1].add_related(png(),maintype="image",subtype="png",cid="<test>")
        raw=msg.as_bytes(policy=policy.SMTP)
        payload=mime.inspect_message(raw)
        self.assertEqual(payload["attachments"][0]["content_id"],"test")
        self.assertIn('data-steg-cid="test"',payload["reader_html"])
        self.assertEqual(mime.unsubscribe_link(payload["list_unsubscribe"]),"https://example.invalid/unsub")
        self.assertNotIn("private@example.invalid",mime.visible_headers(raw))
        self.assertFalse(mime.unsubscribe_link("<javascript:evil()>"))

    def test_quick_search_operators_and_ordinary_phrase(self):
        self.assertEqual(search.quick_search("ordinary words"),("ordinary words",{}))
        text, filters=search.quick_search('from:sender@example.invalid subject:"meeting notes" has:attachment after:2026-12-01 budget')
        self.assertEqual(text,"budget")
        self.assertEqual(filters,{"from":"sender@example.invalid","subject":"meeting notes","attachment":"yes","date_from":"2026-12-01"})
        for value in ("after:invalid","from:","is:read is:unread",'subject:"unfinished'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                search.quick_search(value)


class OutgoingV08Tests(TestCase):
    def test_inline_images_create_related_mime_and_keep_attachments(self):
        raw_image=base64.b64encode(png()).decode()
        ids=["steg-"+char*32+"@inline" for char in ("a","b")]
        data={"to":"x@example.invalid","subject":"images",
              "body_html":"".join(f'<p><img src="cid:{cid}"></p>' for cid in ids),
              "attachments":[{"name":"file.txt","data":"eA=="}]+[{"name":"pic.png","data":raw_image,"cid":cid,"mimetype":"image/png"} for cid in ids]}
        raw,_,_=outgoing.build("me@example.invalid",data)
        msg=BytesParser(policy=policy.default).parsebytes(raw)
        rich=msg.get_body(("html",)).get_content()
        for cid in ids:
            self.assertIn("cid:"+cid,rich)
            part=next(p for p in msg.walk() if p.get("Content-ID")=="<"+cid+">")
            self.assertEqual(part.get_content_type(),"image/png")
            self.assertEqual(part.get_content_disposition(),"inline")
        self.assertTrue(any(p.get_filename()=="file.txt" for p in msg.walk()))
        with self.assertRaises(outgoing.ComposeError):
            outgoing.normalized(dict(data,attachments=[]))

    def test_signature_image_is_related_in_smtp_not_chatter(self):
        logo=base64.b64encode(png()).decode()
        data={"to":"x@example.invalid","body_html":"<p>Message</p>",
              "signature_html":f'<p>STEG<img src="data:image/png;base64,{logo}"></p>'}
        normalized=outgoing.normalized(data)
        self.assertNotIn("data:image",outgoing.combined_body(normalized)[1])
        raw,_,_=outgoing._build_normalized("me@example.invalid",normalized)
        msg=BytesParser(policy=policy.default).parsebytes(raw)
        self.assertIn("cid:steg-",msg.get_body(("html",)).get_content())
        self.assertTrue(any(p.get_content_type()=="image/png" and p.get_content_disposition()=="inline" for p in msg.walk()))
        self.assertNotIn("data:image",msg.get_body(("html",)).get_content())

    def test_mailbox_attachment_limit_server_side(self):
        data={"attachments":[{"name":"large.txt","data":base64.b64encode(b"x"*1025).decode()}]}
        with self.assertRaises(outgoing.ComposeError):
            outgoing.normalized(data,max_attachment_bytes=1024)
        self.assertEqual(len(outgoing.normalized(data,max_attachment_bytes=2048)["attachments"]),1)
