from odoo import _, api, fields, models
from odoo.exceptions import AccessError
from odoo.osv import expression

from .address import partner_key

MAIL_USER = "steg_mail.group_steg_mail_user"


class ResPartner(models.Model):
    _inherit = "res.partner"

    steg_mail_email_key = fields.Char(compute="_compute_steg_mail_email_key", store=True, index=True, copy=False)
    steg_mail_message_count = fields.Integer(compute="_compute_steg_mail_message_count", compute_sudo=False,
                                            groups=MAIL_USER, string="Emails")

    @api.depends("email")
    def _compute_steg_mail_email_key(self):
        for partner in self:
            partner.steg_mail_email_key = partner_key(partner.email) or False

    def _steg_mail_unique_address(self):
        self.ensure_one()
        self.check_access("read")
        if not self.steg_mail_email_key:
            return False
        # Archived contacts count as possible collisions. No hidden partner's
        # existence or details are returned to the frontend.
        count = self.sudo().with_context(active_test=False).search_count([
            ("steg_mail_email_key", "=", self.steg_mail_email_key)], limit=2)
        return self.steg_mail_email_key if count == 1 else False

    def _steg_mail_history_domain(self, account_ids=None):
        self.ensure_one()
        self.check_access("read")
        Message = self.env["steg.mail.message"]
        accounts = Message._client_accounts()
        if account_ids is not None:
            accounts = accounts.filtered(lambda a: a.id in account_ids)
        # Explicit links are private; only project IDs from authorized mailboxes.
        links = self.env["steg.mail.partner.link"].sudo().search([
            ("partner_id", "=", self.id), ("account_id", "in", accounts.ids)])
        ids = {link.message_id.merged_into_id.id or link.message_id.id for link in links}
        domains = [[("id", "in", list(ids))]]
        key = self._steg_mail_unique_address()
        if key:
            external_accounts = accounts.filtered(lambda account: partner_key(account.email) != key)
            domains.append([("account_id", "in", external_accounts.ids),
                            ("steg_mail_participant_ids", "any", [("address", "=", key)])])
        return expression.AND([
            [("account_id", "in", accounts.ids), ("merged_into_id", "=", False)],
            expression.OR(domains),
        ])

    @api.depends_context("uid")
    def _compute_steg_mail_message_count(self):
        Message = self.env["steg.mail.message"]
        for partner in self:
            partner.steg_mail_message_count = 0
            if partner.id and partner.has_access("read") and self.env.user.has_group(MAIL_USER):
                partner.steg_mail_message_count = Message.search_count(partner._steg_mail_history_domain())

    def action_steg_mail_history(self):
        self.ensure_one()
        self.check_access("read")
        if not self.env.user.has_group(MAIL_USER):
            raise AccessError(_("You do not have access to mail history."))
        # Also returned by mailbox_partner_history through a direct ORM RPC
        # and consumed by doAction(), without the button-action normalization.
        return {"type": "ir.actions.act_window", "name": _("Emails"),
                "res_model": "steg.mail.message", "view_mode": "list,form",
                "views": [(False, "list"), (False, "form")],
                "domain": self._steg_mail_history_domain(),
                "context": {"search_default_available": 0}, "target": "current"}

    @api.model
    def _steg_mail_recipient_candidates(self, query, for_recipient=True):
        """Normal ACLs and approved affiliation identifiers only, bounded queries."""
        if not self.has_access("read") or not isinstance(query, str) or not 2 <= len(query.strip()) <= 200:
            return []
        query = query.strip()
        self = self.with_context(active_test=for_recipient)
        domain = [("active", "=", True)] if for_recipient else []
        if for_recipient:
            domain.append(("steg_mail_email_key", "!=", False))
        email_key = partner_key(query)
        exact = self.search(expression.AND([domain, [("steg_mail_email_key", "=", email_key)]]),
                            order="name, id", limit=20) if email_key else self.browse()
        matches = self.search(expression.AND([domain, expression.OR([
            [("name", "ilike", query)], [("email", "ilike", query)]])]), order="name, id", limit=20)
        profile_exact = self.browse()
        profile_partial = self.browse()
        profile_matches = {}
        # Search only the explicitly selected identifier field from the profile.
        profiles = self.env["steg.mail.partner.profile"].sudo().search([
                ("active", "=", True), ("recipient_identifier_id", "!=", False)], limit=10)
        searchable = []
        for profile in profiles:
            name = profile.model_id.model
            identifier = profile.recipient_identifier_id.name
            if name not in self.env:
                continue
            Model = self.env[name]
            relation = profile.partner_field_id.name if name != "res.partner" else False
            if not Model.has_access("read") or not Model.fields_get([identifier], attributes=["type"]).get(identifier):
                continue
            if relation and not Model.fields_get([relation], attributes=["type"]).get(relation):
                continue
            field = Model._fields[identifier]
            if field.type not in ("integer", "char"):
                continue
            searchable.append((profile, Model, identifier, relation))
            if field.type == "integer":
                if not query.isascii() or not query.isdecimal() or len(query) > 10 or int(query) > 2147483647:
                    continue
                criteria = [(identifier, "=", int(query))]
            elif field.type == "char":
                criteria = [(identifier, "=", query), (identifier, "ilike", query)]
            else:
                continue
            try:
                for index, criterion in enumerate(criteria):
                    records = Model.search([criterion], limit=20)
                    partner_ids = records.mapped(relation).ids if relation else records.ids
                    partners = self.search(expression.AND([domain, [("id", "in", partner_ids)]]), limit=20)
                    if index == 0:
                        profile_exact |= partners
                    else:
                        profile_partial |= partners
            except AccessError:
                continue
        matches = (exact | profile_exact | matches | profile_partial)[:20]
        # Batch read only the approved identifier, not the other profile fields.
        match_ids = set(matches.ids)
        for profile, Model, identifier, relation in searchable:
            try:
                records = Model.search([(relation or "id", "in", matches.ids)], limit=80)
                for data in records.read([identifier] + ([relation] if relation else []), load=None):
                    pid = data[relation] if relation else data["id"]
                    if isinstance(pid, (list, tuple)):
                        pid = pid[0]
                    value = data[identifier]
                    if pid in match_ids and value not in (False, None, "", 0):
                        profile_matches.setdefault(pid, []).append(
                            {"label": profile.name, "identifier": str(value)[:100]})
            except AccessError:
                continue
        return [{"id": partner.id, "name": partner.display_name,
                 "email": partner.steg_mail_email_key or partner.email or "",
                 "affiliations": profile_matches.get(partner.id, [])[:3]} for partner in matches]
