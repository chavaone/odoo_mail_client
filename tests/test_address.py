"""Pure-Python tests: conservative email matching."""
import importlib.util
import pathlib
import unittest

path = pathlib.Path(__file__).resolve().parents[1] / "steg_mail_partner/models/address.py"
spec = importlib.util.spec_from_file_location("steg_address", path)
address = importlib.util.module_from_spec(spec)
spec.loader.exec_module(address)


class TestAddress(unittest.TestCase):
    def test_exact_matching(self):
        self.assertEqual(address.partner_key(" Ana <ANA@EXAMPLE.ORG> "), "ana@example.org")
        self.assertEqual(address.extract_addresses("Ana <ana@example.org>, ANA@example.org, b@example.org"),
                         ["ana@example.org", "b@example.org"])

    def test_preserve_address_tags(self):
        self.assertNotEqual(address.partner_key("a+b@example.org"), address.partner_key("a@example.org"))
        self.assertNotEqual(address.partner_key("a.b@example.org"), address.partner_key("ab@example.org"))

    def test_international_domain(self):
        self.assertEqual(address.normalize_address("ana@mañana.example"), "ana@xn--maana-pta.example")

    def test_invalid_addresses(self):
        for value in ("", "a@", "@example.org", "a@invalid..org", "a@-example.org",
                      "a b@example.org", "a..b@example.org", "a@example.org\nBCC: x@example.org"):
            self.assertEqual(address.normalize_address(value), "", value)

    def test_ambiguous_contact_email(self):
        self.assertEqual(address.partner_key("a@example.org,b@example.org"), "")
        self.assertEqual(address.partner_key("Friend without email"), "")
