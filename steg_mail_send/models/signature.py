"""Private personal and shared per-mailbox signatures. Body snapshots are independent of configuration."""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from ..services import richtext


class Signature(models.Model):
    _name = "steg.mail.signature"
    _description = "Mailbox or personal signature"
    _order = "name, id"
    account_id = fields.Many2one("steg.mail.account", required=True, index=True, ondelete="cascade")
    owner_id = fields.Many2one("res.users", index=True, ondelete="cascade")
    name = fields.Char(required=True, size=100)
    body_html = fields.Text(required=True, prefetch=False)
    is_default = fields.Boolean(default=False)
    active = fields.Boolean(default=True)


class Client(models.Model):
    _inherit = "steg.mail.message"

    @api.model
    def _steg_signature_account(self, account_id):
        account = self.env["steg.mail.outbox"]._account(account_id)
        role = self._client_accounts_with_roles()[1].get(account_id)
        return account, role

    @api.model
    def _steg_signature_rows(self, account, role):
        Signature = self.env["steg.mail.signature"].sudo()
        records = Signature.search([("account_id", "=", account.id), "|",
                                    ("owner_id", "=", False), ("owner_id", "=", self.env.uid)])
        records.fetch(["name","body_html","owner_id","is_default"])
        return [{"id": s.id, "name": s.name, "html": s.body_html, "personal": bool(s.owner_id),
                 "default": s.is_default, "can_edit": s.owner_id.id == self.env.uid or (not s.owner_id and role == "manager")}
                for s in records]

    @api.model
    def _steg_signature_options(self, account, role):
        rows = self._steg_signature_rows(account, role)
        default = next((s for s in rows if s["personal"] and s["default"]), None)
        default = default or next((s for s in rows if not s["personal"] and s["default"]), None)
        return {"rows": rows, "default_id": default["id"] if default else 0,
                "default_html": default["html"] if default else "", "can_share": role == "manager"}

    @api.model
    def compose_signatures(self, account_id):
        account, role = self._steg_signature_account(account_id)
        return self._steg_signature_options(account, role)

    @api.model
    def compose_signature_save(self, account_id, signature_id, name, html, personal=True, default=False):
        account, role = self._steg_signature_account(account_id)
        if type(personal) is not bool or type(default) is not bool or not isinstance(name, str) or not name.strip() or len(name) > 100 or "\0" in name:
            raise UserError(_("Invalid signature."))
        if not personal and role != "manager":
            raise AccessError(_("Only mailbox managers can manage shared signatures."))
        if not isinstance(html, str) or len(html) > 16000:
            raise UserError(_("Signature is too large."))
        try:
            html = richtext.sanitize_signature(html)
            if len(html) > 16000 or not richtext.to_plain(html).strip():
                raise ValueError
        except (ValueError, TypeError):
            raise UserError(_("Enter a valid signature.")) from None
        if not account.sudo()._lock():
            raise UserError(_("Mailbox busy. Try again."))
        account, role = self._steg_signature_account(account_id)
        if not personal and role != "manager":
            raise AccessError(_("Only mailbox managers can manage shared signatures."))
        Signature = self.env["steg.mail.signature"].sudo()
        owner = self.env.uid if personal else False
        domain = [("account_id", "=", account.id), ("owner_id", "=", owner)]
        vals = {"name": name.strip(), "body_html": html, "is_default": default}
        if signature_id is False:
            if Signature.search_count(domain) >= 30:
                raise UserError(_("Maximum 30 active signatures per scope and mailbox."))
            row = Signature.create(dict(vals, account_id=account.id, owner_id=owner))
        else:
            if type(signature_id) is not int:
                raise UserError(_("Invalid signature."))
            row = Signature.search(domain + [("id", "=", signature_id)], limit=1)
            if not row:
                raise AccessError(_("Signature unavailable."))
            row.write(vals)
        if default:
            Signature.search(domain + [("id", "!=", row.id), ("is_default", "=", True)]).write({"is_default": False})
        return self.compose_signatures(account_id)

    @api.model
    def compose_signature_archive(self, account_id, signature_id):
        account, role = self._steg_signature_account(account_id)
        if type(signature_id) is not int or signature_id <= 0:
            raise UserError(_("Invalid signature."))
        if not account.sudo()._lock():
            raise UserError(_("Mailbox busy. Try again."))
        account, role = self._steg_signature_account(account_id)
        row = self.env["steg.mail.signature"].sudo().search([
            ("account_id","=",account.id),("id","=",signature_id),"|",
            ("owner_id","=",self.env.uid),("owner_id","=",False)],limit=1)
        if not row or (not row.owner_id and role != "manager"):
            raise AccessError(_("Signature unavailable."))
        row.write({"active":False,"is_default":False})
        return self.compose_signatures(account_id)
