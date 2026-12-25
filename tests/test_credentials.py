"""Authenticated credentials and transport guard; no Odoo or external server."""
import importlib.util
import os
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from cryptography.fernet import Fernet
from test_imap_readonly import FakeIMAP, m as transport

spec = importlib.util.spec_from_file_location(
    "steg_credentials", Path(__file__).resolve().parents[1] / "steg_mail/services/credentials.py")
credentials = importlib.util.module_from_spec(spec)
spec.loader.exec_module(credentials)


class TestCredentials(TestCase):
    def setUp(self):
        self.key = Fernet.generate_key().decode("ascii")
        self.binding = [17, "imap", "mail.example.invalid", 993, "ssl", "test@example.invalid"]

    def test_roundtrip_randomized_and_not_plaintext(self):
        with patch.dict(os.environ, {"STEG_MAIL_MASTER_KEY": self.key}, clear=True):
            password = " Contraseña compleja $123 "
            token = credentials.encrypt_password(password, self.binding)
            self.assertNotEqual(token, credentials.encrypt_password(password, self.binding))
            self.assertNotIn(password, token)
            self.assertEqual(credentials.decrypt_password(token, self.binding), password)

    def test_wrong_key_or_tampered_token_fails_without_exposing_secrets(self):
        with patch.dict(os.environ, {"STEG_MAIL_MASTER_KEY": self.key}, clear=True):
            token = credentials.encrypt_password("private-password", self.binding)
            # Change a character inside the authenticated ciphertext.
            idx = len(token) // 2
            tampered = token[:idx] + ("A" if token[idx] != "A" else "B") + token[idx+1:]
            with self.assertRaises(credentials.CredentialError) as ctx:
                credentials.decrypt_password(tampered, self.binding)
            self.assertNotIn(token, str(ctx.exception))
            self.assertNotIn("private-password", str(ctx.exception))
        with patch.dict(os.environ, {"STEG_MAIL_MASTER_KEY": Fernet.generate_key().decode()}, clear=True):
            with self.assertRaises(credentials.CredentialError):
                credentials.decrypt_password(token, self.binding)

    def test_missing_and_invalid_key(self):
        for env in ({}, {"STEG_MAIL_MASTER_KEY": "not-a-key"},
                    {"STEG_MAIL_MASTER_KEY": self.key + "invalid"}):
            with self.subTest(env=bool(env)), patch.dict(os.environ, env, clear=True):
                with self.assertRaises(credentials.CredentialError):
                    credentials.encrypt_password("password", self.binding)

    def test_bound_to_account_protocol_and_endpoint(self):
        with patch.dict(os.environ, {"STEG_MAIL_MASTER_KEY": self.key}, clear=True):
            token = credentials.encrypt_password("private", self.binding)
            for index, value in enumerate([18, "smtp", "other.invalid", 995, "starttls", "other"]):
                altered = list(self.binding)
                altered[index] = value
                with self.assertRaises(credentials.CredentialError):
                    credentials.decrypt_password(token, altered)

    def test_invalid_password(self):
        with patch.dict(os.environ, {"STEG_MAIL_MASTER_KEY": self.key}, clear=True):
            for value in (False, "", "a\0b", "a\nb", "a\rb", "x" * 4097, 42):
                with self.assertRaises(credentials.CredentialError):
                    credentials.encrypt_password(value, self.binding)

    def test_decrypted_password_passes_to_imap_and_database_guard_still_applies(self):
        fake = FakeIMAP()
        login_calls = []
        fake.login = lambda username, password: login_calls.append((username, password))
        fake.logout = lambda: None
        with patch.dict(os.environ, {"STEG_MAIL_MASTER_KEY": self.key, "STEG_MAIL_ALLOWED_DB": "authorized"}, clear=True):
            token = credentials.encrypt_password("test-only", self.binding)
            password = credentials.decrypt_password(token, self.binding)
            with patch.object(transport.imaplib, "IMAP4_SSL", return_value=fake) as connect:
                with self.assertRaises(transport.MailError):
                    with transport.connect("clone", "mail.invalid", 993, "ssl", "test", password=password):
                        pass
                connect.assert_not_called()
                with transport.connect("authorized", "mail.invalid", 993, "ssl", "test", password=password):
                    pass
        self.assertEqual(login_calls, [("test", "test-only")])
