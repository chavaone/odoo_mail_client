import importlib.util
import pathlib
import sys
import types
import unittest
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser

BASE = pathlib.Path(__file__).resolve().parents[1]
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, BASE / path)
    result = importlib.util.module_from_spec(spec)
    sys.modules[name] = result
    spec.loader.exec_module(result)
    return result

package = types.ModuleType("steg_test_rich_send")
package.__path__ = [str(BASE / "steg_mail_send/services")]
sys.modules[package.__name__] = package
rich = load("steg_test_rich_send.richtext", "steg_mail_send/services/richtext.py")
outgoing = load("steg_test_rich_send.outgoing", "steg_mail_send/services/outgoing.py")
rendering = load("steg_test_render", "steg_mail_template/services/rendering.py")
matching = load("steg_test_rules", "steg_mail_rules/services/matching.py")


class RichMailTests(unittest.TestCase):
    def test_strip_active_content(self):
        value = rich.sanitize('<p onclick="bad()">Hello <b>world</b><script>alert(1)</script>'
                              '<img src="https://tracking.invalid/pixel"><a href="javascript:bad()">bad</a>'
                              '<a href="https://example.org/a?b=1&amp;c=2">OK</a>'
                              '<span style="font-weight: bold; background-image: url(x)">text</span></p>')
        self.assertIn("<b>world</b>", value)
        self.assertIn('href="https://example.org/a?b=1&amp;c=2"', value)
        self.assertIn('style="font-weight: bold"', value)
        for forbidden in ("onclick", "<script", "alert", "tracking", "javascript", "background-image"):
            self.assertNotIn(forbidden, value)

    def test_html_plain_mime_alternatives_and_scheduled_date(self):
        data = {"to": "recipient@example.org", "bcc": "hidden@example.org", "subject": "Formatted",
                "body": "unused", "body_html": '<p><b>Ola</b> <a href="https://example.org">Link</a></p>'}
        raw, sender, envelope = outgoing.build("mail@example.org", data,
            send_date=datetime(2099, 1, 1, 12, 0, tzinfo=timezone.utc))
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        self.assertEqual(msg.get_content_type(), "multipart/alternative")
        self.assertIn("Ola", msg.get_body(("plain",)).get_content())
        self.assertIn("https://example.org", msg.get_body(("plain",)).get_content())
        self.assertIn("<b>Ola</b>", msg.get_body(("html",)).get_content())
        self.assertEqual(msg["Date"].datetime.year, 2099)
        self.assertIn("hidden@example.org", envelope)
        self.assertNotIn(b"hidden@example.org", raw)

    def test_table_and_unsupported_links(self):
        value = rich.sanitize('<table><tr><td colspan="2" rowspan="100"><u>x</u></td></tr></table>'
                              '<a href="//evil.invalid">x</a><a href="mailto:test@example.org">mail</a>')
        self.assertIn('colspan="2"', value)
        self.assertNotIn("rowspan", value)
        self.assertNotIn("evil.invalid", value)
        self.assertIn("mailto:test@example.org", value)


class TemplateTests(unittest.TestCase):
    def test_safe_expand_and_missing_variables(self):
        subject, body, missing = rendering.render("Hello {{ contacto.nombre }}",
            "<p>{{ contacto.nombre }} {{ afiliado.sede }}</p>", {"contacto.nombre": '<img src="evil">'})
        self.assertEqual(subject, 'Hello <img src="evil">')
        self.assertIn("&lt;img", body)
        self.assertNotIn("<img", body)
        self.assertEqual(missing, ["afiliado.sede"])

    def test_no_expressions_or_attributes(self):
        for body in ("<p>{{ usuario.password }}</p>", "<p>{{ __import__('os') }}</p>",
                     '<a href="https://x/{{ contacto.nombre }}">bad</a>'):
            with self.assertRaises(ValueError):
                rendering.validate("", body)
        self.assertNotIn("href", rich.sanitize('<a href="https://x/{{contacto.nombre}}">bad</a>'))

    def test_subject_newlines_removed(self):
        subject, _, missing = rendering.render("{{ contacto.nombre }}", "", {"contacto.nombre": "A\nB"})
        self.assertEqual(subject, "A B")
        self.assertFalse(missing)


class RuleTests(unittest.TestCase):
    def test_matching_and_and_or(self):
        self.assertTrue(matching.matches(["ADA@EXAMPLE.ORG"], "ends", "@example.org"))
        self.assertFalse(matching.matches(["ada@example.org", "other@example.org"], "equals", "bad@example.org"))
        self.assertFalse(matching.combines([True, False], "all"))
        self.assertTrue(matching.combines([True, False], "any"))
        self.assertFalse(matching.combines([], "all"))

    def test_priority_and_move_terminal(self):
        plan = matching.plan_actions([{"name":"first", "seen":True}, {"name":"second", "seen":False, "star":True, "move":7},
                                      {"name":"never", "move":9}])
        self.assertEqual(plan, {"seen":False, "star":True, "move":7, "matched":["first","second"], "classifications":[]})
        self.assertEqual(matching.plan_actions([{"name":"stop", "stop":True}, {"name":"never","move":9}])["move"], False)
