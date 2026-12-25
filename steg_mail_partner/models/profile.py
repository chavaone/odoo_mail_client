from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

_ALLOWED = {"char", "selection", "boolean", "integer", "float", "date", "datetime", "many2one"}


class PartnerProfile(models.Model):
    _name = "steg.mail.partner.profile"
    _description = "Approved contact or affiliation profile"
    _order = "sequence, id"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    model_id = fields.Many2one("ir.model", required=True, ondelete="restrict",
                               help="Contact or a persistent model related to res.partner.")
    model_name = fields.Char(related="model_id.model", readonly=True)
    partner_field_id = fields.Many2one("ir.model.fields", ondelete="restrict",
                                      help="Stored Many2one to res.partner; leave blank for res.partner.")
    field_ids = fields.Many2many("ir.model.fields", string="Approved display fields",
                                 help="Only fields readable by the current user are displayed.")

    recipient_identifier_id = fields.Many2one("ir.model.fields", ondelete="restrict",
        help="Optional approved affiliation number/identifier: searchable in autocomplete; displayed only with record and field read access.")

    @api.constrains("recipient_identifier_id", "field_ids", "model_id")
    def _check_recipient_identifier(self):
        for profile in self:
            item = profile.recipient_identifier_id
            if item and (item not in profile.field_ids or item.model != profile.model_id.model
                         or item.ttype not in ("char", "integer") or not item.store):
                raise ValidationError(_("Select an approved stored text or integer field from this profile."))

    @api.constrains("model_id", "partner_field_id", "field_ids")
    def _check_configuration(self):
        for profile in self:
            name = profile.model_id.model
            if name not in self.env or self.env[name].is_transient() or not self.env[name]._auto:
                raise ValidationError(_("Choose an installed persistent data model."))
            link = profile.partner_field_id
            if name == "res.partner":
                if link:
                    raise ValidationError(_("Leave the related-contact field empty for res.partner."))
            elif not link or link.model != name or link.ttype != "many2one" or link.relation != "res.partner" or not link.store:
                raise ValidationError(_("Select a stored Many2one field to res.partner."))
            if any(f.model != name or not f.store or f.ttype not in _ALLOWED for f in profile.field_ids):
                raise ValidationError(_("Select stored scalar or Many2one fields belonging to the configured model."))
            if len(profile.field_ids) > 15:
                raise ValidationError(_("Choose at most 15 fields per profile."))

    @api.model
    def _steg_mail_profiles_for_partner(self, partner):
        """Admin-approved configuration, normal-user record/field access only."""
        partner.check_access("read")
        result = []
        for config in self.sudo().search([("active", "=", True)], limit=10):
            name = config.model_id.model
            if name not in self.env:
                continue
            model = self.env[name]
            if model.is_transient() or not model._auto:
                continue
            names = config.field_ids.mapped("name")
            if name == "res.partner":
                records = partner
            else:
                relation = config.partner_field_id.name
                if relation not in model._fields or not model.has_access("read"):
                    continue
                try:
                    records = model.search([(relation, "=", partner.id)], limit=4)
                except AccessError:
                    continue
            for record in records[:3]:
                if not record.has_access("read"):
                    continue
                descriptors = record.fields_get(names, attributes=["string", "type", "relation", "selection"])
                information = []
                for field_name in names:
                    desc = descriptors.get(field_name)
                    if not desc or desc.get("type") not in _ALLOWED:
                        continue
                    try:
                        value = record.read([field_name], load=None)[0].get(field_name)
                        if desc["type"] == "many2one":
                            if not value:
                                continue
                            rid = value[0] if isinstance(value, (tuple, list)) else value
                            related = self.env[desc["relation"]].browse(rid).exists()
                            if not related or not related.has_access("read"):
                                continue
                            value = related.read(["display_name"])[0]["display_name"]
                        elif desc["type"] == "selection":
                            value = dict(desc.get("selection") or []).get(value, value)
                        elif desc["type"] == "boolean":
                            value = _("Yes") if value else _("No")
                        if value is False or value is None or value == "":
                            continue
                        information.append({"label": desc["string"], "technical": field_name, "value": str(value)})
                    except (AccessError, KeyError, IndexError):
                        continue
                if information:
                    result.append({"label": config.name, "profile_id": config.id, "model": name, "id": record.id,
                                   "name": record.read(["display_name"])[0]["display_name"],
                                   "fields": information})
        return result
