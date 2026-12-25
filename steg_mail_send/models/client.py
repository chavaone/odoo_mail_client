import base64
from email.utils import getaddresses

from odoo import _, api, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.steg_mail.services import imap_readonly as transport
from odoo.addons.steg_mail_partner.models.address import partner_key
from ..services import outgoing, imap_write, richtext


class Client(models.Model):
    _inherit = "steg.mail.message"

    @api.model
    def mailbox_state(self):
        result = super().mailbox_state()
        editable = {a["id"] for a in result["accounts"] if a["role"] in ("editor", "manager")}
        accounts = self.env["steg.mail.account"].sudo().browse([a["id"] for a in result["accounts"]])
        by_id = {a.id: a for a in accounts}
        for item in result["accounts"]:
            account = by_id[item["id"]]
            item.update(can_send=item["id"] in editable and account.smtp_enabled,
                        can_write_imap=item["id"] in editable and account.imap_write_enabled,
                        can_publish=item["id"] in editable and account.chatter_publish_sent)
        return result

    @api.model
    def compose_defaults(self, account_id, mode="new", source_id=False):
        account = self.env["steg.mail.outbox"]._account(account_id)
        if mode not in ("new", "reply", "reply_all", "forward"):
            raise UserError(_("Invalid compose operation."))
        data = {"to": "", "cc": "", "bcc": "", "subject": "", "body": "", "attachments": []}
        source = self.browse()
        if mode != "new":
            source = self._client_record(source_id)
            if source.account_id != account:
                raise AccessError(_("Use the same mailbox as the original message."))
            detail = self.mailbox_message(source.id)
            if not detail["body_loaded"]:
                raise UserError(_("Load the original message before replying or forwarding."))
            own = partner_key(account.email)
            def clean(values):
                result = []
                for _, addr in getaddresses(values):
                    try:
                        result += outgoing.addresses(addr)
                    except outgoing.ComposeError:
                        continue
                return list(dict.fromkeys(a for a in result if partner_key(a) != own))
            sender = clean([source.reply_to or source.email_from or ""])
            # Replying to a message sent by oneself addresses the original To list.
            if not sender and partner_key(source.email_from) == own:
                sender = clean([source.email_to or ""])
            subject = source.subject or ""
            if mode != "forward":
                data["to"] = ", ".join(sender)
                if mode == "reply_all":
                    data["cc"] = ", ".join(a for a in clean([source.email_to or "", source.email_cc or ""]) if a not in sender)
                data["subject"] = subject if subject.lower().startswith("re:") else "Re: " + subject
            else:
                data["subject"] = subject if subject.lower().startswith(("fwd:", "fw:")) else "Fwd: " + subject
            quote = "\n".join("> " + line for line in (detail["body_text"] or "").splitlines())
            data["body"] = ("\n\n" + _("Original email") + ":\n" + (source.email_from or "") +
                            "\n" + (source.subject or "") + "\n" + quote)[:outgoing.MAX_BODY]
        signature = account.sudo().smtp_signature or ""
        rich_signature = account.sudo().smtp_signature_html or ""
        if rich_signature:
            try:
                signature = richtext.to_plain(richtext.sanitize(str(rich_signature)))
                data["body_html"] = "<p><br/></p>" + richtext.sanitize(str(rich_signature)) + richtext.plain_to_html(data["body"])
            except ValueError:
                raise UserError(_("The configured HTML signature is too large.")) from None
        elif signature:
            data["body"] = ("\n\n" + signature + data["body"])[:outgoing.MAX_BODY]
        if "body_html" not in data:
            data["body_html"] = richtext.plain_to_html(data["body"])
        return {"data": data, "source_id": source.id or False, "mode": mode,
                "targets": self.compose_targets(account_id, data["to"], source.id or False)}

    @api.model
    def compose_forward_original(self, account_id, source_id):
        account = self.env["steg.mail.outbox"]._account(account_id)
        source = self._client_record(source_id)
        if source.account_id != account:
            raise AccessError(_("Source mailbox mismatch."))
        raw = source._fetch_complete_raw()
        if len(raw) > outgoing.MAX_ATTACHMENT_BYTES:
            raise UserError(_("Original message exceeds the attachment limit."))
        return {"name": "forwarded.eml", "data": base64.b64encode(raw).decode("ascii")}

    @api.model
    def compose_targets(self, account_id, recipient, source_id=False):
        account = self.env["steg.mail.outbox"]._account(account_id)
        Outbox = self.env["steg.mail.outbox"]
        Link = self.env["steg.mail.document.link"]
        if not account.sudo().chatter_publish_sent:
            return []
        rows = {}
        def add(model, rid):
            try:
                target = Outbox._target(account, model, rid)
                if target:
                    doc = target[1]
                    rows[(model, rid)] = {"model": model, "id": rid, "name": doc.display_name}
            except AccessError:
                pass
        if source_id:
            source = self._client_record(source_id)
            if source.account_id != account:
                raise AccessError(_("Source mailbox mismatch."))
            for link in Link._client_link_info(source)["links"]:
                add(link["model"], link["res_id"])
        try:
            addresses = outgoing.addresses(recipient)
        except outgoing.ComposeError:
            addresses = []
        # Suggest exactly one unique To contact. Never infer a publication target
        # for multiple To addresses or rely on message header display names.
        if len(addresses) == 1:
            key = partner_key(addresses[0])
            if key and key != partner_key(account.email):
                partners = self.env["res.partner"].with_context(active_test=False).search([("steg_mail_email_key", "=", key)], limit=2)
                if len(partners) == 1 and partners._steg_mail_unique_address():
                    add("res.partner", partners.id)
        return list(rows.values())[:30]

    @api.model
    def compose_document_search(self, account_id, query):
        account = self.env["steg.mail.outbox"]._account(account_id)
        if not account.sudo().chatter_publish_sent or not isinstance(query, str) or not 2 <= len(query.strip()) <= 200:
            return []
        Outbox = self.env["steg.mail.outbox"]
        result = []
        for policy in self.env["steg.mail.document.policy"].sudo().search([
                ("active", "=", True), ("publish_client_sent", "=", True)], limit=20):
            model = policy.model_id.model
            if model not in self.env or not self.env[model].has_access("read"):
                continue
            for rid, _label in self.env[model].name_search(query.strip(), limit=10):
                try:
                    _p, doc = Outbox._target(account, model, rid)
                    result.append({"model": model, "id": rid, "name": doc.display_name, "label": policy.model_id.name})
                except AccessError:
                    pass
        return result[:40]

    @api.model
    def mailbox_imap_edit(self, message_id, location_id, operation, value):
        message = self._client_record(message_id, editing=True)
        account = message.account_id.sudo()
        if not account.imap_write_enabled:
            raise AccessError(_("IMAP changes are disabled for this mailbox."))
        if type(location_id) is not int:
            raise UserError(_("Select a specific remote location."))
        location = message.location_ids.filtered(lambda l: l.id == location_id and l.remote_present and not l.is_deleted and l.folder_id.present)
        if not location:
            raise AccessError(_("Remote location unavailable."))
        location = location.sudo()
        if not account._lock():
            raise UserError(_("Mailbox busy. Try again."))
        if operation in ("Seen", "Flagged") and type(value) is bool:
            try:
                with account._connection() as session:
                    flags = imap_write.set_flag(session, location.folder_id.wire_key, location.uidvalidity,
                                                location.uid, operation, value)
                changes = {key: value for key, value in flags.items() if location[key] != value}
                if changes:
                    location.write(changes)
            except transport.MailError as exc:
                raise UserError(_("%(reason)s Verify the remote mailbox before retrying.", reason=str(exc))) from None
        elif operation == "MOVE" and type(value) is int:
            destination = self._client_folder(value, self._client_accounts()).sudo()
            if destination.account_id != account or destination == location.folder_id:
                raise UserError(_("Choose another folder in this mailbox."))
            try:
                with account._connection() as session:
                    imap_write.move(session, location.folder_id.wire_key, location.uidvalidity, location.uid, destination.wire_key)
                location.remote_present = False
                destination.last_attempt = False
                # A verified destination UID will be discovered during normal sync.
            except transport.MailError as exc:
                raise UserError(_("%(reason)s Verify the remote mailbox before retrying.", reason=str(exc))) from None
        else:
            raise UserError(_("Invalid IMAP operation."))
        return self.mailbox_message(message.id)

    @api.model
    def mailbox_message(self, message_id, refresh=False):
        result = super().mailbox_message(message_id, refresh=refresh)
        message = self._client_record(result["id"])
        account = message.account_id.sudo()
        editable = account.id in self._client_editable_accounts().ids
        result["can_send"] = editable and account.smtp_enabled
        result["can_write_imap"] = editable and account.imap_write_enabled
        result["locations"] = [{
            "id": l.id, "folder_id": l.folder_id.id, "name": l.folder_id.name, "seen": l.is_seen, "flagged": l.is_flagged,
        } for l in message.location_ids.filtered(lambda l: l.remote_present and not l.is_deleted)]
        return result

    @api.model
    def compose_recipient_search(self, account_id, query):
        self.env["steg.mail.outbox"]._account(account_id)
        result = []
        for item in self.env["res.partner"]._steg_mail_recipient_candidates(query):
            try:
                email = outgoing.addresses(item["email"], required=True)
                if len(email) == 1:
                    result.append(dict(item, email=email[0]))
            except outgoing.ComposeError:
                continue
        return result
