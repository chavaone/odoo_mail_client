"""Public RPC surface for the read-only OWL client; account membership at every entry point."""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.osv import expression

from ..services import imap_readonly as transport
from ..services.mime import inert_html
from .message import uid_string

USER = "steg_mail.group_steg_mail_user"
ADMIN = "steg_mail.group_steg_mail_admin"
PAGE_SIZE = 30
REMOTE_LIMIT = 100


class MailClient(models.Model):
    _inherit = "steg.mail.message"

    @api.model
    def _client_accounts(self):
        if not self.env.user.has_group(USER):
            raise AccessError(_("You do not have access to the mail client."))
        # Explicit membership even when the ordinary configuration rule lets an
        # administrator inspect ALL account settings. Return only allowed IDs.
        memberships = self.env["steg.mail.account.access"].sudo().search([("user_id", "=", self.env.uid)])
        return self.env["steg.mail.account"].search([("id", "in", memberships.mapped("account_id").ids), ("active", "=", True)])

    @api.model
    def _client_editable_accounts(self):
        accounts = self._client_accounts()
        memberships = self.env["steg.mail.account.access"].sudo().search([
            ("user_id", "=", self.env.uid), ("account_id", "in", accounts.ids),
            ("role", "in", ["editor", "manager"])])
        return accounts.filtered(lambda account: account.id in memberships.mapped("account_id").ids)

    @api.model
    def _client_record(self, message_id, editing=False):
        if type(message_id) is not int or message_id <= 0:
            raise UserError(_("Invalid message."))
        accounts = self._client_editable_accounts() if editing else self._client_accounts()
        message = self.search([("id", "=", message_id), ("account_id", "in", accounts.ids)], limit=1)
        if not message:
            raise AccessError(_("This message is not available for this operation."))
        message = message._canonical()
        message.check_access("read")
        return message

    def _client_alias_ids(self):
        self.ensure_one()
        canonical = self._canonical()
        return [canonical.id] + self.search([
            ("account_id", "=", canonical.account_id.id),
            ("merged_into_id", "=", canonical.id)]).ids

    @api.model
    def _client_open_action(self, message_id):
        message = self._client_record(message_id)
        return {"type": "ir.actions.client", "tag": "steg_mail.mail_client",
                "name": _("Mail"), "target": "current",
                "params": {"message_id": message.id}}

    @api.model
    def mailbox_open(self, message_id):
        return self._client_open_action(message_id)

    def action_open_mail_client(self):
        self.ensure_one()
        return self._client_open_action(self.id)

    @api.model
    def _client_folder(self, folder_id, accounts):
        if type(folder_id) is not int or folder_id <= 0:
            raise UserError(_("Select a mailbox folder."))
        folder = self.env["steg.mail.folder"].search([
            ("id", "=", folder_id), ("account_id", "in", accounts.ids),
            ("present", "=", True), ("selectable", "=", True)], limit=1)
        if not folder:
            raise AccessError(_("This mailbox folder is not available."))
        folder.check_access("read")
        return folder

    @api.model
    def mailbox_state(self):
        accounts = self._client_accounts()
        folders = self.env["steg.mail.folder"].search([
            ("account_id", "in", accounts.ids), ("present", "=", True)], order="account_id, name")
        counts = self.env["steg.mail.message.location"]._read_group([
            ("folder_id", "in", folders.ids), ("remote_present", "=", True), ("is_deleted", "=", False),
            ("is_seen", "=", False)], ["folder_id"], ["message_id:count_distinct"])
        unread = {folder.id: count for folder, count in counts}
        result = []
        for account in accounts:
            account_folders = folders.filtered(lambda folder: folder.account_id == account)
            names = set(account_folders.mapped("name"))
            formatted = []
            for folder in account_folders:
                parts = folder.name.split(folder.delimiter) if folder.delimiter else [folder.name]
                depth = 0
                if folder.delimiter:
                    for i in range(1, len(parts)):
                        if folder.delimiter.join(parts[:i]) in names:
                            depth += 1
                formatted.append({
                    "id": folder.id, "name": folder.name, "label": parts[-1] if depth else folder.name,
                    "depth": min(depth, 8), "selectable": folder.selectable, "sync_enabled": folder.sync_enabled,
                    "inbox": folder.is_inbox, "sent": folder.is_sent, "archive": folder.is_archive,
                    "trash": folder.is_trash, "special": folder.is_special, "unread": unread.get(folder.id, 0),
                })
            formatted.sort(key=lambda f: (not f["inbox"], f["name"].casefold()))
            result.append({"id": account.id, "name": account.name, "email": account.email,
                           "status": account.sync_status, "last_sync": fields.Datetime.to_string(account.last_sync) if account.last_sync else False,
                           "folders": formatted})
        return {"accounts": result, "can_configure": self.env.user.has_group(ADMIN),
                "inbox_unread": sum(f["unread"] for a in result for f in a["folders"] if f["inbox"])}

    @api.model
    def _client_available_domain(self, mode):
        return [("remote_available", "=", True)]

    @api.model
    def _client_sent_domain(self, live):
        return [("location_ids", "any", live + [("folder_id.is_sent", "=", True), ("folder_id.present", "=", True)])]

    @api.model
    def _client_domain(self, mode, account_id, folder_id, query):
        accounts = self._client_accounts()
        if account_id:
            if type(account_id) is not int or account_id not in accounts.ids:
                raise AccessError(_("This mailbox is not available."))
            accounts = accounts.filtered(lambda a: a.id == account_id)
        domain = expression.AND([[("account_id", "in", accounts.ids), ("merged_into_id", "=", False)],
                                 self._client_available_domain(mode)])
        live = [("remote_present", "=", True), ("is_deleted", "=", False)]
        if mode == "folder":
            folder = self._client_folder(folder_id, accounts)
            domain.append(("location_ids", "any", live + [("folder_id", "=", folder.id)]))
        elif mode == "inbox":
            domain.append(("location_ids", "any", live + [("folder_id.is_inbox", "=", True), ("folder_id.present", "=", True)]))
        elif mode == "sent":
            domain = expression.AND([domain, self._client_sent_domain(live)])
        elif mode == "unread":
            domain.append(("is_read", "=", False))
        elif mode == "flagged":
            domain.append(("is_flagged", "=", True))
        elif mode != "all":
            raise UserError(_("Unknown mailbox view."))
        query = (query or "").strip() if isinstance(query, str) else ""
        if query:
            query = query[:200]
            domain = expression.AND([domain, expression.OR([
                [(field, "ilike", query)] for field in ("subject", "email_from", "email_to", "email_cc", "preview_text")
            ])])
        return domain

    def _client_row(self, thread_count=1):
        self.ensure_one()
        return {
            "id": self.id, "thread_id": self.thread_id.id or False,
            "subject": self.subject or _("(No subject)"), "from": self.email_from or "",
            "to": self.email_to or "", "date": fields.Datetime.to_string(self.message_date) if self.message_date else False,
            "account": self.account_id.name, "account_id": self.account_id.id,
            "read": self.is_read, "flagged": self.is_flagged, "available": self.remote_available,
            "snippet": " ".join((self.preview_text or "").split())[:160],
            "size": self.size_bytes, "attachment_count": len(self.attachment_ids) or self.attachment_count_hint,
            "attachment_known": self.preview_complete or bool(self.attachment_ids) or self.attachment_index_state in ("hint", "confirmed"),
            "attachment_hint": self.attachment_index_state == "hint",
            "thread_count": thread_count,
        }

    @api.model
    def mailbox_list(self, mode="inbox", account_id=False, folder_id=False, query="", offset=0, grouped=True, advanced=None):
        if type(offset) is not int or offset < 0 or offset > 100000:
            raise UserError(_("Invalid page."))
        domain = self._client_advanced_domain(advanced) if advanced is not None else self._client_domain(mode, account_id, folder_id, query)
        rows = []
        if grouped:
            groups = self._read_group(domain, ["thread_id"], ["message_date:max", "id:count", "id:max"],
                                      offset=offset, limit=PAGE_SIZE + 1,
                                      order="message_date:max DESC, id:max DESC")
            for thread, _date, count, _id in groups[:PAGE_SIZE]:
                latest = self.search(expression.AND([domain, [("thread_id", "=", thread.id or False)]]),
                                     order="message_date desc, id desc", limit=1)
                if latest:
                    rows.append(latest._client_row(count))
            more = len(groups) > PAGE_SIZE
        else:
            records = self.search(domain, order="message_date desc, id desc", offset=offset, limit=PAGE_SIZE + 1)
            rows = [msg._client_row() for msg in records[:PAGE_SIZE]]
            more = len(records) > PAGE_SIZE
        return {"rows": rows, "more": more, "page_size": PAGE_SIZE}

    @api.model
    def mailbox_search_remote(self, folder_id, query):
        """One selected folder, at most 100 results, metadata only, read-only IMAP."""
        if not isinstance(query, str) or not 2 <= len(query.strip()) <= 200:
            raise UserError(_("Enter at least two characters to search on the server."))
        folder = self._client_folder(folder_id, self._client_accounts())
        protected = folder.sudo()
        account = protected.account_id
        if not account._lock():
            raise UserError(_("This account is being synchronized. Try again later."))
        try:
            with account._connection() as session:
                validity, _remote = protected._verify_generation(session)
                matches = session.search_text(query.strip())
                uids = sorted(matches, reverse=True)[:REMOTE_LIMIT]
                existing = self.env["steg.mail.message.location"].sudo().search([
                    ("folder_id", "=", folder.id), ("uidvalidity", "=", validity),
                    ("uid", "in", [uid_string(uid) for uid in uids])])
                known = {int(loc.uid): loc for loc in existing}
                _count, fetched = protected._index_headers(session, validity, uids, known)
                # Reconfirm membership; return only entries actually fetched now.
                self._client_folder(folder_id, self._client_accounts())
                ids = {known[uid].message_id.id for uid in fetched
                       if uid in known and known[uid].remote_present and not known[uid].is_deleted}
        except transport.MailError as exc:
            raise UserError(str(exc)) from None
        messages = self.search([("id", "in", list(ids)), ("merged_into_id", "=", False)], order="message_date desc, id desc")
        return {"rows": [msg._client_row() for msg in messages], "more": False,
                "limited": len(matches) > REMOTE_LIMIT, "matched": len(matches), "page_size": REMOTE_LIMIT}

    @api.model
    def mailbox_message(self, message_id, refresh=False):
        if type(message_id) is not int or message_id <= 0:
            raise UserError(_("Invalid message."))
        accounts = self._client_accounts()
        message = self.search([("id", "=", message_id), ("account_id", "in", accounts.ids)], limit=1)
        if not message:
            raise AccessError(_("This message is not available."))
        message = message._canonical()
        error = False
        if (not message.preview_complete or refresh) and message.remote_available:
            try:
                # A failed load should not invalidate the entire RPC or leave a partial index.
                with self.env.cr.savepoint():
                    message = message._load_payload(refresh=bool(refresh))
            except UserError as exc:
                error = str(exc)
        message.check_access("read")
        if message.thread_id:
            conversation = self.search([("thread_id", "=", message.thread_id.id), ("merged_into_id", "=", False)],
                                       order="message_date desc, id desc", limit=101)
        else:
            conversation = message
        items = [m._client_row() for m in conversation[:100]]
        if message.id not in {m["id"] for m in items}:
            items.append(message._client_row())
        return dict(message._client_row(), cc=message.email_cc or "", reply_to=message.reply_to or "",
                    body_text=message.preview_text or "", body_html=inert_html(message.preview_html or ""),
                    body_loaded=bool(message.preview_cached_at), body_error=error,
                    cached_at=fields.Datetime.to_string(message.preview_cached_at) if message.preview_cached_at else False,
                    conversation=items, conversation_limited=len(conversation) > 100,
                    folders=message.location_ids.filtered(lambda loc: loc.remote_present and not loc.is_deleted).mapped("folder_id.name"),
                    attachments=[{"id": a.id, "name": a.name, "size": a.size_bytes, "type": a.mimetype,
                                  "inline": a.inline} for a in message.attachment_ids])
