"""Standard library tests; no SMTP connection, no Odoo runtime."""
import base64
import importlib.util
import pathlib
import sys
import types
import smtplib
import unittest
from email import policy
from email.parser import BytesParser
from unittest.mock import patch, MagicMock

path = pathlib.Path(__file__).resolve().parents[1] / "steg_mail_send/services/outgoing.py"
package = types.ModuleType("steg_send_test")
package.__path__ = [str(path.parent)]
sys.modules[package.__name__] = package
spec = importlib.util.spec_from_file_location("steg_send_test.outgoing", path)
outgoing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(outgoing)


class TestOutgoing(unittest.TestCase):
    def setUp(self):
        self.data = {"to": "Ada <ada@example.org>", "cc": "cc@example.org", "bcc": "hidden@example.org",
                     "subject": "Asunto", "body": "Ola, probando o correo.", "attachments": []}

    def test_bcc_only_envelope_and_reply(self):
        raw, sender, envelope = outgoing.build("mail@example.org", self.data,
            references=["<first@example.org>"], in_reply_to="<first@example.org>")
        message = BytesParser(policy=policy.default).parsebytes(raw)
        self.assertEqual(sender, "mail@example.org")
        self.assertIn("hidden@example.org", envelope)
        self.assertNotIn(b"hidden@example.org", raw)
        self.assertIsNone(message["Bcc"])
        self.assertEqual(message["In-Reply-To"], "<first@example.org>")
        self.assertIn("Ola", message.get_content())

    def test_injection_and_invalid_recipient(self):
        with self.assertRaises(outgoing.ComposeError):
            outgoing.build("mail@example.org", dict(self.data, subject="Ola\nBcc: other@example.org"))
        with self.assertRaises(outgoing.ComposeError):
            outgoing.build("mail@example.org", dict(self.data, to="bad address"))
        with self.assertRaises(outgoing.ComposeError):
            outgoing.build("mail@example.org", dict(self.data, to="a@example.org\nBcc: b@example.org"))

    def test_attachment_bytes(self):
        raw, _, _ = outgoing.build("mail@example.org", dict(self.data, attachments=[
            {"name": "proba.txt", "data": base64.b64encode(b"hello").decode()}]))
        message = BytesParser(policy=policy.default).parsebytes(raw)
        self.assertEqual(list(message.iter_attachments())[0].get_payload(decode=True), b"hello")

    def test_smtp_outcomes(self):
        for effect, expected in [
            ({}, "sent"), ({"bad@example.org": (550, b"no")}, "partial"),
            (smtplib.SMTPRecipientsRefused({}), "failed"),
            (smtplib.SMTPDataError(554, b"refused"), "failed"),
            (smtplib.SMTPServerDisconnected(), "uncertain"),
        ]:
            with self.subTest(expected=expected), patch.object(outgoing.smtplib, "SMTP_SSL") as smtp:
                client = smtp.return_value
                if isinstance(effect, Exception):
                    client.sendmail.side_effect = effect
                else:
                    client.sendmail.return_value = effect
                state, _ = outgoing.deliver("mail.example.org", 465, "ssl", "user", "secret",
                    "mail@example.org", ["ada@example.org"], b"message")
                self.assertEqual(state, expected)
                client.sendmail.assert_called_once()

    def test_no_send_after_failed_authentication(self):
        with patch.object(outgoing.smtplib, "SMTP_SSL") as smtp:
            smtp.return_value.login.side_effect = smtplib.SMTPAuthenticationError(535, b"no")
            state, _ = outgoing.deliver("mail.example.org", 465, "ssl", "user", "secret",
                "mail@example.org", ["ada@example.org"], b"message")
            self.assertEqual(state, "failed")
            smtp.return_value.sendmail.assert_not_called()
