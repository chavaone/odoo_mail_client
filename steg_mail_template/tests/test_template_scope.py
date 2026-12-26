from odoo.tests import tagged
from odoo.addons.steg_mail.tests.common import EncryptedMailCase
from odoo.exceptions import AccessError


@tagged("post_install", "-at_install")
class TestTemplateScope(EncryptedMailCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        User = cls.env["res.users"].with_context(no_reset_password=True)
        group = cls.env.ref("steg_mail.group_steg_mail_user")
        cls.a = User.create({"name":"Template author","login":"steg-template-a","groups_id":[(6,0,[group.id])]})
        cls.b = User.create({"name":"Template editor","login":"steg-template-b","groups_id":[(6,0,[group.id])]})
        cls.account = cls.env["steg.mail.account"].sudo().create({
            "name":"Template account","email":"template@example.invalid","imap_host":"mail.example.invalid",
            "imap_login":"template@example.invalid","imap_password": "test-imap-password",
            "smtp_enabled":True,"smtp_host":"mail.example.invalid","smtp_login":"template@example.invalid",
            "smtp_password": "test-smtp-password","access_ids":[(0,0,{"user_id":cls.a.id,"role":"editor"}),
                (0,0,{"user_id":cls.b.id,"role":"editor"})]})
        cls.partner = cls.env["res.partner"].create({"name":"Ada Example", "email":"ada@example.invalid"})

    def test_personal_and_mailbox_scope(self):
        model = self.env["steg.mail.template"]
        maker = model.with_user(self.a)
        personal = maker.template_save(self.account.id, False,
            {"name":"personal","scope":"personal","body_html":"<p>Personal</p>"})
        shared = maker.template_save(self.account.id, False,
            {"name":"mailbox","scope":"mailbox","subject":"Hello {{ contacto.nombre }}",
             "body_html":"<p>{{ contacto.nombre }}</p>"})
        reader = model.with_user(self.b)
        self.assertNotIn(personal["id"], [r["id"] for r in reader.template_list(self.account.id)["rows"]])
        self.assertIn(shared["id"], [r["id"] for r in reader.template_list(self.account.id)["rows"]])
        with self.assertRaises(AccessError):
            reader.template_render(self.account.id, personal["id"], self.partner.email)
        result = reader.template_render(self.account.id, shared["id"], self.partner.email)
        self.assertEqual(result["subject"], "Hello Ada Example")
        self.assertFalse(result["missing"])
        with self.assertRaises(AccessError):
            reader.template_save(self.account.id, False, {"name":"shared","scope":"shared","body_html":"<p>x</p>"})
        with self.assertRaises(AccessError):
            reader.search([])
