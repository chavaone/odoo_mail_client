from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError, UserError

from odoo.addons.steg_mail_partner.models.address import extract_addresses
from odoo.addons.steg_mail.models.collaboration import STATES
from ..services import matching

ADMIN = "steg_mail.group_steg_mail_admin"


class Account(models.Model):
    _inherit = "steg.mail.account"

    rules_enabled = fields.Boolean(default=False, groups=ADMIN, string="Enable automatic inbox rules")


class Rule(models.Model):
    _name = "steg.mail.rule"
    _description = "Automatic incoming email rule"
    _order = "sequence, id"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    account_id = fields.Many2one("steg.mail.account", required=True, index=True, ondelete="cascade")
    actor_id = fields.Many2one("res.users", required=True, readonly=True, index=True, ondelete="restrict",
                               default=lambda self: self.env.user)
    active = fields.Boolean(default=False)
    logic = fields.Selection([("all", "All conditions (AND)"), ("any", "Any condition (OR)")], required=True, default="all")
    condition_ids = fields.One2many("steg.mail.rule.condition", "rule_id", string="Conditions")
    move_folder_id = fields.Many2one("steg.mail.folder", ondelete="restrict")
    seen_action = fields.Selection([("keep", "Do not change"), ("read", "Mark read"), ("unread", "Mark unread")],
                                   required=True, default="keep")
    star_action = fields.Selection([("keep", "Do not change"), ("star", "Star"), ("unstar", "Unstar")],
                                   required=True, default="keep")
    stop_processing = fields.Boolean(default=False)
    add_tag_ids = fields.Many2many("steg.mail.tag", "steg_mail_rule_add_tag_rel", "rule_id", "tag_id")
    remove_tag_ids = fields.Many2many("steg.mail.tag", "steg_mail_rule_remove_tag_rel", "rule_id", "tag_id")
    work_state_action = fields.Selection([("keep", "Do not change")] + STATES, default="keep", required=True)
    overwrite_work_state = fields.Boolean(default=False, help="Otherwise set only an unclassified conversation.")
    responsible_action = fields.Selection([("keep", "Do not change"), ("assign", "Assign"), ("clear", "Unassign")],
                                         default="keep", required=True)
    responsible_id = fields.Many2one("res.users", ondelete="restrict")
    overwrite_responsible = fields.Boolean(default=False, help="Otherwise assign only when unassigned.")
    eligible_responsible_ids = fields.Many2many("res.users", compute="_compute_eligible_responsible")
    @api.depends("account_id")
    def _compute_eligible_responsible(self):
        for rec in self:
            rec.eligible_responsible_ids = rec.account_id._steg_responsibles() if rec.account_id else self.env["res.users"]


    @api.model
    def _assert_account(self, account_id):
        if not self.env.user.has_group(ADMIN) or account_id not in self.env["steg.mail.message"]._client_editable_accounts().ids:
            raise AccessError(_("Automatic rules require a mailbox administrator with Editor or Manager membership."))

    def _assert_owner(self):
        for rec in self:
            if rec.actor_id.id != self.env.uid:
                raise AccessError(_("Only the rule owner can modify it. An administrator may archive it."))
            self._assert_account(rec.account_id.id)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not self.env.su:
                self._assert_account(vals.get("account_id"))
                vals["actor_id"] = self.env.uid
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            if vals != {"active": False}:
                self._assert_owner()
            if "account_id" in vals or "actor_id" in vals:
                raise UserError(_("Create a new rule to change its mailbox or owner."))
        return super().write(vals)

    def unlink(self):
        if not self.env.su:
            self._assert_owner()
        return super().unlink()

    @api.constrains("account_id", "move_folder_id", "active", "condition_ids", "seen_action", "star_action", "stop_processing",
                    "add_tag_ids", "remove_tag_ids", "work_state_action", "responsible_action", "responsible_id")
    def _check_rule(self):
        for rec in self:
            if rec.move_folder_id and (rec.move_folder_id.account_id != rec.account_id or rec.move_folder_id.is_inbox):
                raise ValidationError(_("Choose a non-INBOX destination in the same mailbox."))
            if rec.active and (not rec.condition_ids or len(rec.condition_ids) > 20):
                raise ValidationError(_("An active rule requires 1–20 conditions."))
            if any(t.account_id != rec.account_id for t in (rec.add_tag_ids | rec.remove_tag_ids)):
                raise ValidationError(_("Choose labels from the same mailbox."))
            if rec.add_tag_ids & rec.remove_tag_ids:
                raise ValidationError(_("A rule cannot add and remove the same label."))
            if rec.active and any(not t.active for t in rec.with_context(active_test=False).add_tag_ids):
                raise ValidationError(_("An active rule cannot add an archived label."))
            if rec.responsible_action == "assign" and (not rec.responsible_id or rec.responsible_id not in rec.account_id._steg_responsibles()):
                raise ValidationError(_("Choose an authorized responsible user."))
            if rec.active and not (rec.move_folder_id or rec.seen_action != "keep" or rec.star_action != "keep" or rec.stop_processing
                or rec.add_tag_ids or rec.remove_tag_ids or rec.work_state_action != "keep" or rec.responsible_action != "keep"):
                raise ValidationError(_("An active rule requires an action."))

    def _actor_authorized(self):
        self.ensure_one()
        actor = self.actor_id
        if not actor.active:
            return False
        caller = self.with_user(actor)
        try:
            caller._assert_account(self.account_id.id)
            return True
        except AccessError:
            return False

    def _match(self, message):
        self.ensure_one()
        message.check_access("read")
        return matching.combines([line._matches(message) for line in self.condition_ids], self.logic)

    def _action_values(self):
        self.ensure_one()
        return {"name": self.name, "seen": {"read": True, "unread": False}.get(self.seen_action),
                "star": {"star": True, "unstar": False}.get(self.star_action),
                "move": self.move_folder_id.id or False, "stop": self.stop_processing,
                "classification": {
                    "add": self.with_context(active_test=False).add_tag_ids.ids,
                    "remove": self.with_context(active_test=False).remove_tag_ids.ids,
                    "state": self.work_state_action if self.work_state_action != "keep" else None,
                    "responsible": self.responsible_id.id if self.responsible_action == "assign" else False if self.responsible_action == "clear" else None,
                    "only_unclassified": not self.overwrite_work_state,
                    "only_unassigned": self.responsible_action == "assign" and not self.overwrite_responsible,
                }}

    def action_simulate(self):
        self.ensure_one()
        self._assert_owner()
        messages = self.env["steg.mail.message"].search([
            ("account_id", "=", self.account_id.id), ("merged_into_id", "=", False),
            ("location_ids", "any", [("folder_id.is_inbox", "=", True), ("remote_present", "=", True), ("is_deleted", "=", False)])],
            limit=100, order="message_date desc, id desc")
        hits = messages.filtered(lambda row: self._match(row))
        return {"type": "ir.actions.act_window", "name": _("Simulation — %s of %s messages", len(hits), len(messages)),
                "res_model": "steg.mail.message", "view_mode": "list,form",
                "domain": [("id", "in", hits.ids)], "context": {"search_default_available": 0}}

    def action_apply_existing(self):
        self.ensure_one()
        self._assert_owner()
        account=self.account_id.sudo()
        if not self.active or not account.rules_enabled:
            raise UserError(_("Enable this rule and mailbox rule processing first."))
        if not account._lock():
            raise UserError(_("Mailbox busy. Try again."))
        messages = self.env["steg.mail.message"].search([
            ("account_id","=",account.id),("merged_into_id","=",False),
            ("location_ids","any",[("folder_id.is_inbox","=",True),("remote_present","=",True),("is_deleted","=",False)])],
            limit=100, order="message_date desc,id desc")
        Job=self.env["steg.mail.rule.job"].sudo()
        key="manual:"+str(self.id)
        locations=messages.filtered(lambda m:self._match(m)).location_ids.filtered(lambda l:l.remote_present and not l.is_deleted and l.folder_id.is_inbox and l.folder_id.present)
        # One unambiguous Inbox location per message; each manual rule may
        # run once per location. Uncertain/claimed jobs are never replayed.
        by_message={}
        for loc in locations:
            by_message.setdefault(loc.message_id.id,[]).append(loc.id)
        ids=[vals[0] for vals in by_message.values() if len(vals)==1]
        existing=set(Job.search([("location_id","in",ids),"|",("run_key","=",key),("state","in",["pending","processing","uncertain"])]).location_id.ids)
        vals=[{"account_id":account.id,"location_id":lid,"manual_rule_id":self.id,"run_key":key} for lid in ids if lid not in existing]
        if vals:
            Job.create(vals)
        return {"type":"ir.actions.client","tag":"display_notification","params":{
            "title":_("Rule queued"),"message":_("%s existing Inbox messages queued.",len(vals)),"type":"success"}}


class Condition(models.Model):
    _name = "steg.mail.rule.condition"
    _description = "Mail rule condition"
    _order = "id"

    rule_id = fields.Many2one("steg.mail.rule", required=True, ondelete="cascade", index=True)
    field = fields.Selection([("from", "Sender address"), ("domain", "Sender domain"), ("to", "To"),
                              ("cc", "Cc"), ("subject", "Subject"), ("contact", "Recognized contact"),
                              ("affiliate", "Affiliation profile field")], required=True, default="from")
    operator = fields.Selection([("equals", "Equals"), ("contains", "Contains"), ("starts", "Starts with"),
                                 ("ends", "Ends with")], required=True, default="equals")
    value = fields.Char(required=True, help="For recognized contact use yes or no; affiliation compares the approved field display value.")
    profile_id = fields.Many2one("steg.mail.partner.profile", ondelete="restrict")
    profile_field_id = fields.Many2one("ir.model.fields", ondelete="set null")
    profile_field_ids = fields.Many2many(related="profile_id.field_ids", readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            self.env["steg.mail.rule"].browse([v["rule_id"] for v in vals_list])._assert_owner()
        result = super().create(vals_list)
        result.mapped("rule_id")._check_rule()
        return result

    def write(self, vals):
        if not self.env.su:
            self.mapped("rule_id")._assert_owner()
            if "rule_id" in vals:
                raise UserError(_("Create a new condition instead of changing its rule."))
        return super().write(vals)

    def unlink(self):
        if not self.env.su:
            self.mapped("rule_id")._assert_owner()
        rules = self.mapped("rule_id")
        result = super().unlink()
        rules.exists()._check_rule()
        return result

    @api.constrains("field", "operator", "value", "profile_id", "profile_field_id")
    def _check_condition(self):
        for row in self:
            if not row.value or not row.value.strip() or len(row.value) > 500:
                raise ValidationError(_("Enter a nonempty condition value (maximum 500 characters)."))
            if row.field == "contact" and (row.operator != "equals" or row.value.strip().lower() not in ("yes", "no")):
                raise ValidationError(_("Recognized contact requires Equals and yes or no."))
            if row.field == "affiliate" and (not row.profile_id or not row.profile_field_id or row.profile_field_id not in row.profile_id.field_ids):
                raise ValidationError(_("Choose an approved field from the selected affiliation profile."))

    def _unique_sender(self, message):
        keys = extract_addresses(message.email_from or "")
        Partner = self.env["res.partner"].with_context(active_test=False)
        if len(keys) != 1 or not Partner.has_access("read"):
            return Partner.browse()
        candidates = Partner.search([("steg_mail_email_key", "=", keys[0])], limit=2)
        return candidates if len(candidates) == 1 and candidates._steg_mail_unique_address() else Partner.browse()

    def _matches(self, message):
        self.ensure_one()
        if self.field == "contact":
            return bool(self._unique_sender(message)) == (self.value.strip().lower() == "yes")
        if self.field == "affiliate":
            # Metadata may disappear when a field is removed from Odoo.
            if not self.profile_id or not self.profile_field_id:
                return False
            partner = self._unique_sender(message)
            if not partner:
                return False
            profiles = self.env["steg.mail.partner.profile"]._steg_mail_profiles_for_partner(partner)
            values = [item["value"] for p in profiles if p.get("profile_id") == self.profile_id.id
                      for item in p["fields"] if item.get("technical") == self.profile_field_id.name]
            return len(values) == 1 and matching.matches(values, self.operator, self.value)
        if self.field == "subject":
            values = [message.subject or ""]
        else:
            field_name = {"from": "email_from", "domain": "email_from", "to": "email_to", "cc": "email_cc"}[self.field]
            values = extract_addresses(message[field_name] or "")
            if self.field == "domain":
                values = [addr.rsplit("@", 1)[-1] for addr in values]
        return matching.matches(values, self.operator, self.value)
