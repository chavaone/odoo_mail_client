from odoo import _, api, models
from odoo.exceptions import AccessError, UserError

from .address import partner_key


class MailPartnerClient(models.Model):
    _inherit = "steg.mail.message"

    def _steg_mail_partner_context(self):
        message = self._canonical()
        Partner = self.env["res.partner"].with_context(active_test=False)
        editable = message.account_id.id in self._client_editable_accounts().ids
        if not Partner.has_access("read"):
            return {"can_link": False, "contacts": []}
        own = partner_key(message.account_id.email)
        participants = message.steg_mail_participant_ids.filtered(lambda p: p.address != own)
        by_address = {}
        for participant in participants:
            by_address.setdefault(participant.address, set()).add(participant.role)
        keys = list(by_address)
        candidates = Partner.search([("steg_mail_email_key", "in", keys)], limit=100) if keys else Partner.browse()
        links = self.env["steg.mail.partner.link"].sudo().search([
            ("account_id", "=", message.account_id.id), ("message_id", "in", message._client_alias_ids())])
        link_ids = set(links.mapped("partner_id").ids)
        manual = Partner.search([("id", "in", list(link_ids))]) if link_ids else Partner.browse()
        result = []
        for partner in (manual | candidates):
            roles = sorted(by_address.get(partner.steg_mail_email_key, set()))
            unique = bool(roles and partner._steg_mail_unique_address())
            is_manual = partner.id in link_ids
            result.append({
                "id": partner.id, "name": partner.display_name, "email": partner.email or "",
                "roles": roles, "manual": is_manual, "matched": unique,
                "profiles": self.env["steg.mail.partner.profile"]._steg_mail_profiles_for_partner(partner)
                            if unique or is_manual else [],
            })
        result.sort(key=lambda partner: (not partner["manual"], not partner["matched"],
                    "from" not in partner["roles"], partner["name"].casefold()))
        return {"can_link": editable, "contacts": result[:30], "limited": len(result) > 30}

    def _client_rows(self, counts=None, folder_id=False):
        rows = super()._client_rows(counts, folder_id=folder_id)
        if not rows:
            return rows
        Partner = self.env["res.partner"].with_context(active_test=False)
        addresses = [(partner_key(row["from"]), partner_key(row["to"])) for row in rows]
        own_addresses = {account.id: partner_key(account.email) for account in self.mapped("account_id")}
        for row, (sender, _recipient) in zip(rows, addresses):
            row["sent_by_account"] = bool(sender and sender == own_addresses.get(row["account_id"]))
        if not Partner.has_access("read") or "image_128" not in Partner.fields_get(["image_128"]):
            return rows
        keys = {key for pair in addresses for key in pair if key}
        if not keys:
            return rows
        domain = [("steg_mail_email_key", "in", list(keys))]
        # Count hidden/archived duplicates too; never return a guessed identity.
        # Only the normal user's readable active contact can supply the image.
        unique = {key for key, count in Partner.sudo()._read_group(domain, ["steg_mail_email_key"], ["id:count"])
                  if count == 1}
        if not unique:
            return rows
        contacts = Partner.search([("steg_mail_email_key", "in", list(unique)), ("active", "=", True)])
        photos = {contact["steg_mail_email_key"]: contact["id"]
                  for contact in contacts.with_context(bin_size=True).read(["steg_mail_email_key", "image_128"])
                  if contact["image_128"]}
        for row, (sender, recipient) in zip(rows, addresses):
            row["avatar_from_id"] = photos.get(sender, False)
            row["avatar_to_id"] = photos.get(recipient, False)
        return rows

    @api.model
    def mailbox_message(self, message_id, refresh=False):
        result = super().mailbox_message(message_id, refresh=refresh)
        result["partner_context"] = self._client_record(result["id"])._steg_mail_partner_context()
        return result

    @api.model
    def mailbox_partner_search(self, message_id, query):
        self._client_record(message_id, editing=True)
        if not isinstance(query, str) or not 2 <= len(query.strip()) <= 200:
            return []
        Partner = self.env["res.partner"].with_context(active_test=False)
        if not Partner.has_access("read"):
            return []
        matches = Partner.search(["|", ("name", "ilike", query.strip()), ("email", "ilike", query.strip())],
                                 order="name, id", limit=20)
        return [{"id": partner.id, "name": partner.display_name, "email": partner.email or ""} for partner in matches]

    @api.model
    def mailbox_partner_link(self, message_id, partner_id):
        message = self._client_record(message_id, editing=True)
        if type(partner_id) is not int or partner_id <= 0:
            raise UserError(_("Invalid contact."))
        partner = self.env["res.partner"].with_context(active_test=False).search([("id", "=", partner_id)], limit=1)
        if not partner:
            raise AccessError(_("This contact is not available."))
        partner.check_access("read")
        if not message.account_id.sudo()._lock():
            raise UserError(_("This mailbox is busy. Try again later."))
        Link = self.env["steg.mail.partner.link"].sudo()
        if not Link.search_count([("message_id", "in", message._client_alias_ids()), ("partner_id", "=", partner.id)]):
            Link.create({"message_id": message.id, "partner_id": partner.id})
        return message._steg_mail_partner_context()

    @api.model
    def mailbox_partner_unlink(self, message_id, partner_id):
        message = self._client_record(message_id, editing=True)
        if type(partner_id) is not int or partner_id <= 0:
            raise UserError(_("Invalid contact."))
        partner = self.env["res.partner"].with_context(active_test=False).search([("id", "=", partner_id)], limit=1)
        if not partner:
            raise AccessError(_("This contact is not available."))
        partner.check_access("read")
        if not message.account_id.sudo()._lock():
            raise UserError(_("This mailbox is busy. Try again later."))
        self.env["steg.mail.partner.link"].sudo().search([
            ("account_id", "=", message.account_id.id), ("message_id", "in", message._client_alias_ids()),
            ("partner_id", "=", partner.id)]).unlink()
        return message._steg_mail_partner_context()

    @api.model
    def mailbox_partner_history(self, message_id, partner_id):
        message = self._client_record(message_id)
        if type(partner_id) is not int or partner_id <= 0:
            raise UserError(_("Invalid contact."))
        # Arbitrary normal-user contact history is allowed from Contacts; the panel
        # only offers contacts associated with the selected message.
        allowed = {item["id"] for item in message._steg_mail_partner_context()["contacts"]}
        if partner_id not in allowed:
            raise AccessError(_("This contact is not available for this message."))
        partner = self.env["res.partner"].with_context(active_test=False).browse(partner_id)
        return partner.action_steg_mail_history()

    @api.model
    def mailbox_state(self):
        result = super().mailbox_state()
        result["contact_search"] = self.env["res.partner"].has_access("read")
        return result

    @api.model
    def _client_contact_domain(self, contact_id, accounts):
        contact = self.env["res.partner"].with_context(active_test=False).search([("id", "=", contact_id)], limit=1)
        if not contact:
            raise AccessError(_("This contact is unavailable."))
        return contact._steg_mail_history_domain(accounts.ids)

    @api.model
    def mailbox_contact_search(self, query):
        self._client_accounts()
        return self.env["res.partner"]._steg_mail_recipient_candidates(query, for_recipient=False)
