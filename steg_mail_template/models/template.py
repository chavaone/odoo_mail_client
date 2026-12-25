"""Private template store; public operations check scopes and mailbox membership."""
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.steg_mail_partner.models.address import partner_key
from odoo.addons.steg_mail_send.services import outgoing, richtext
from ..services import rendering

ADMIN = "steg_mail.group_steg_mail_admin"


class Template(models.Model):
    _name = "steg.mail.template"
    _description = "Reusable email template"
    _order = "category, name, id"

    name = fields.Char(required=True)
    category = fields.Char()
    scope = fields.Selection([("personal", "Personal"), ("mailbox", "Mailbox"), ("shared", "Shared")],
                             required=True, index=True, default="personal")
    owner_id = fields.Many2one("res.users", required=True, index=True, ondelete="restrict")
    account_id = fields.Many2one("steg.mail.account", index=True, ondelete="cascade")
    subject = fields.Char()
    body_html = fields.Text(required=True)

    @api.model
    def _account(self, account_id):
        return self.env["steg.mail.outbox"]._account(account_id)

    @api.model
    def _domain(self, account):
        return ["|", "|", "&", ("scope", "=", "personal"), ("owner_id", "=", self.env.uid),
                "&", ("scope", "=", "mailbox"), ("account_id", "=", account.id), ("scope", "=", "shared")]

    @api.model
    def _can_edit(self, row, account):
        if row.scope == "personal":
            return row.owner_id.id == self.env.uid
        if row.scope == "mailbox":
            return row.account_id.id == account.id  # _account already verifies editor/manager
        return row.scope == "shared" and self.env.user.has_group(ADMIN)

    @api.model
    def _record(self, account, template_id, edit=False):
        if type(template_id) is not int or template_id <= 0:
            raise AccessError(_("Template unavailable."))
        row = self.sudo().search(self._domain(account) + [("id", "=", template_id)], limit=1)
        if not row or (edit and not self._can_edit(row, account)):
            raise AccessError(_("Template unavailable."))
        return row

    @api.model
    def _row(self, record, account, body=True):
        result = {"id": record.id, "name": record.name, "category": record.category or "",
                  "scope": record.scope, "subject": record.subject or "", "can_edit": self._can_edit(record, account)}
        if body:
            result["body_html"] = record.body_html
        return result

    @api.model
    def template_list(self, account_id):
        account = self._account(account_id)
        rows = self.sudo().search(self._domain(account), limit=200)
        return {"rows": [self._row(row, account, body=False) for row in rows], "can_share": self.env.user.has_group(ADMIN)}

    @api.model
    def template_read(self, account_id, template_id):
        account = self._account(account_id)
        return self._row(self._record(account, template_id, edit=True), account)

    @api.model
    def template_save(self, account_id, template_id, data):
        account = self._account(account_id)
        if not isinstance(data, dict):
            raise UserError(_("Invalid template."))
        def string(key, limit):
            value = data.get(key, "")
            if not isinstance(value, str) or len(value) > limit or "\x00" in value:
                raise UserError(_("Invalid template field."))
            return value
        name, category, subject = string("name", 120).strip(), string("category", 80).strip(), string("subject", 500)
        scope = data.get("scope")
        if not name or "\r" in subject or "\n" in subject or scope not in ("personal", "mailbox", "shared"):
            raise UserError(_("Enter a name, valid subject and scope."))
        if scope == "shared" and not self.env.user.has_group(ADMIN):
            raise AccessError(_("Only mailbox administrators may create shared templates."))
        try:
            body = richtext.sanitize(string("body_html", richtext.MAX_HTML))
            rendering.validate(subject, body)
        except ValueError as exc:
            raise UserError(str(exc)) from None
        values = {"name": name, "category": category, "subject": subject, "body_html": body or "<p><br/></p>",
                  "scope": scope, "account_id": account.id if scope == "mailbox" else False}
        if template_id:
            row = self._record(account, template_id, edit=True)
            if row.scope != scope:
                raise UserError(_("Create a new template to change its sharing scope."))
            row.write(values)
        else:
            values["owner_id"] = self.env.uid
            row = self.sudo().create(values)
        return self._row(row, account)

    @api.model
    def template_delete(self, account_id, template_id):
        account = self._account(account_id)
        self._record(account, template_id, edit=True).unlink()
        return True

    @api.model
    def _variables(self, account, to):
        result = {"usuario.nombre": self.env.user.name or "", "usuario.email": self.env.user.email or "",
                  "cuenta.nombre": account.name or "", "cuenta.email": account.email or ""}
        try:
            addresses = outgoing.addresses(to)
        except outgoing.ComposeError:
            addresses = []
        if len(addresses) != 1:
            return result
        key = partner_key(addresses[0])
        if not key or key == partner_key(account.email):
            return result
        Partner = self.env["res.partner"].with_context(active_test=False)
        if not Partner.has_access("read"):
            return result
        candidates = Partner.search([("steg_mail_email_key", "=", key)], limit=2)
        if len(candidates) != 1 or not candidates._steg_mail_unique_address():
            return result
        result.update({"contacto.nombre": candidates.name or "", "contacto.email": candidates.email or ""})
        # The existing profile engine checks field-level and record-level access.
        # Only the admin-approved, visible profile fields are exposed; never
        # traverse arbitrary attributes from the template.
        values = defaultdict(list)
        for profile in self.env["steg.mail.partner.profile"]._steg_mail_profiles_for_partner(candidates):
            for item in profile["fields"]:
                field = item.get("technical")
                if field and rendering.valid_key("afiliado." + field):
                    values[field].append(item["value"])
        for field, matches in values.items():
            if len(matches) == 1:
                result["afiliado." + field] = matches[0]
        if "afiliado.numero_afiliado" in result and "afiliado.numero" not in result:
            result["afiliado.numero"] = result["afiliado.numero_afiliado"]
        if "afiliado.sede_id" in result and "afiliado.sede" not in result:
            result["afiliado.sede"] = result["afiliado.sede_id"]
        return result

    @api.model
    def template_variables(self, account_id, to):
        values = self._variables(self._account(account_id), to)
        return [{"key": k, "value": v} for k, v in sorted(values.items())]

    @api.model
    def template_render(self, account_id, template_id, to):
        account = self._account(account_id)
        row = self._record(account, template_id)
        values = self._variables(account, to)
        try:
            subject, body, missing = rendering.render(row.subject or "", row.body_html, values)
            body = richtext.sanitize(body)
        except ValueError as exc:
            raise UserError(str(exc)) from None
        if len(subject) > 500:
            raise UserError(_("Expanded subject is too long."))
        return {"subject": subject, "body_html": body, "missing": missing}
