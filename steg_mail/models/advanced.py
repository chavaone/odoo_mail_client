"""Whitelist-only advanced local index search (no client-supplied ORM domain)."""
from datetime import datetime, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.osv import expression


def _text(filters, key):
    value = filters.get(key, "")
    if not isinstance(value, str) or len(value) > 200:
        raise UserError(_("Invalid search text."))
    return value.strip()


def _ids(filters, key):
    value = filters.get(key, [])
    if not isinstance(value, list) or len(value) > 100 or any(type(i) is not int or i <= 0 for i in value):
        raise UserError(_("Invalid search selection."))
    return set(value)


class AdvancedSearch(models.Model):
    _inherit = "steg.mail.message"

    @api.model
    def _client_contact_domain(self, contact_id, accounts):
        # The partner module extends this hook without introducing a hard dependency.
        raise UserError(_("Contact search is not installed."))

    @api.model
    def _client_advanced_domain(self, filters):
        allowed = {"accounts", "folders", "from", "to", "subject", "body", "date_from", "date_to",
                   "attachment", "filename", "mimetype", "read", "star", "availability",
                   "direction", "min_kb", "max_kb", "contact_id", "tags", "work_state", "responsible_id"}
        if not isinstance(filters, dict) or set(filters) - allowed:
            raise UserError(_("Invalid advanced search filters."))
        accounts = self._client_accounts()
        account_ids = _ids(filters, "accounts")
        if account_ids - set(accounts.ids):
            raise AccessError(_("A selected mailbox is unavailable."))
        if account_ids:
            accounts = accounts.filtered(lambda a: a.id in account_ids)
        domain = [("account_id", "in", accounts.ids), ("merged_into_id", "=", False)]
        live = [("remote_present", "=", True), ("is_deleted", "=", False), ("folder_id.present", "=", True)]
        folder_ids = _ids(filters, "folders")
        if folder_ids:
            folders = self.env["steg.mail.folder"].search([("id", "in", list(folder_ids)),
                ("account_id", "in", accounts.ids), ("present", "=", True), ("selectable", "=", True)])
            if set(folders.ids) != folder_ids:
                raise AccessError(_("A selected folder is unavailable."))
            domain.append(("location_ids", "any", live + [("folder_id", "in", folders.ids)]))
        for key, field in (("from", "email_from"), ("subject", "subject"), ("body", "preview_text")):
            value = _text(filters, key)
            if value:
                domain.append((field, "ilike", value))
        recipient = _text(filters, "to")
        if recipient:
            domain = expression.AND([domain, expression.OR([[("email_to", "ilike", recipient)], [("email_cc", "ilike", recipient)]])])
        dates = {}
        for key in ("date_from", "date_to"):
            value = _text(filters, key)
            if value:
                try:
                    parsed = datetime.strptime(value, "%Y-%m-%d")
                    if parsed.strftime("%Y-%m-%d") != value:
                        raise ValueError
                    dates[key] = parsed
                    boundary = parsed + (timedelta(days=1) if key == "date_to" else timedelta())
                    zone = pytz.timezone(self.env.user.tz or "UTC")
                    utc = zone.localize(boundary, is_dst=False).astimezone(pytz.UTC).replace(tzinfo=None)
                except (ValueError, OverflowError, pytz.UnknownTimeZoneError):
                    raise UserError(_("Invalid date.")) from None
                domain.append(("message_date", "<" if key == "date_to" else ">=", fields.Datetime.to_string(utc)))
        if dates.get("date_from") and dates.get("date_to") and dates["date_from"] > dates["date_to"]:
            raise UserError(_("Start date must not be after end date."))
        sizes = {}
        for key, operator in (("min_kb", ">="), ("max_kb", "<=")):
            raw = filters.get(key, "")
            value = str(raw) if type(raw) is int else _text(filters, key)
            if value:
                if not value.isascii() or not value.isdecimal() or len(value) > 7 or int(value) > 2097151:
                    raise UserError(_("Invalid size in KB."))
                sizes[key] = int(value)
                domain.append(("size_bytes", operator, sizes[key] * 1024))
        if "min_kb" in sizes and "max_kb" in sizes and sizes["min_kb"] > sizes["max_kb"]:
            raise UserError(_("Minimum size must not exceed maximum size."))
        for key, field in (("read", "is_read"), ("star", "is_flagged")):
            value = filters.get(key, "")
            if value not in ("", "yes", "no"):
                raise UserError(_("Invalid status filter."))
            if value:
                domain.append((field, "=", value == "yes"))
        availability = filters.get("availability", "")
        if availability not in ("", "live", "historical"):
            raise UserError(_("Invalid availability."))
        if availability:
            domain.append(("remote_available", "=", availability == "live"))
        direction = filters.get("direction", "")
        if direction not in ("", "sent", "not_sent"):
            raise UserError(_("Invalid direction."))
        if direction:
            sent = self._client_sent_domain(live)
            domain = expression.AND([domain, sent if direction == "sent" else ["!"] + expression.normalize_domain(sent)])
        has = expression.OR([[("attachment_ids", "!=", False)],
            [("attachment_index_state", "in", ["hint", "confirmed"]), ("attachment_count_hint", ">", 0)]])
        known = expression.OR([[("preview_complete", "=", True)], [("attachment_ids", "!=", False)],
                             [("attachment_index_state", "in", ["hint", "confirmed"])]])
        attachment = filters.get("attachment", "")
        if attachment not in ("", "yes", "no", "unknown"):
            raise UserError(_("Invalid attachment filter."))
        if attachment == "yes":
            domain = expression.AND([domain, has])
        elif attachment == "no":
            domain = expression.AND([domain, known, ["!"] + expression.normalize_domain(has)])
        elif attachment == "unknown":
            domain = expression.AND([domain, ["!"] + expression.normalize_domain(known)])
        for key, field, hint in (("filename", "name", "attachment_names_hint"),
                                 ("mimetype", "mimetype", "attachment_types_hint")):
            value = _text(filters, key)
            if value:
                domain = expression.AND([domain, expression.OR([
                    [("attachment_ids", "any", [(field, "ilike", value)])], [(hint, "ilike", value)]])])
        tags = _ids(filters, "tags")
        if tags:
            valid = self.env["steg.mail.tag"].search([("id", "in", list(tags)), ("account_id", "in", accounts.ids)])
            if set(valid.ids) != tags:
                raise AccessError(_("A selected label is unavailable."))
            domain.append(("thread_id.tag_ids", "in", list(tags)))
        state = filters.get("work_state", "")
        if state:
            from .collaboration import STATE_KEYS
            if not isinstance(state, str) or state not in STATE_KEYS:
                raise UserError(_("Invalid conversation state."))
            domain.append(("thread_id.work_state", "=", state))
        responsible = filters.get("responsible_id", "")
        if responsible == "unassigned":
            domain.append(("thread_id.responsible_id", "=", False))
        elif responsible not in ("", False):
            if type(responsible) is not int or responsible <= 0 or responsible not in {
                u.id for account in accounts for u in account._steg_responsibles()
            }:
                raise AccessError(_("A selected responsible user is unavailable."))
            domain.append(("thread_id.responsible_id", "=", responsible))
        contact_id = filters.get("contact_id", False)
        if contact_id is not False:
            if type(contact_id) is not int or contact_id <= 0:
                raise UserError(_("Invalid contact."))
            domain = expression.AND([domain, self._client_contact_domain(contact_id, accounts)])
        return domain
