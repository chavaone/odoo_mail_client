"""Public RPC surface for the read-only OWL client; account membership at every entry point."""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.osv import expression

from ..services import imap_readonly as transport
from ..services.search import quick_search
from ..services.mime import reader_html, visible_headers, unsubscribe_link
from .message import uid_string

USER = "steg_mail.group_steg_mail_user"
ADMIN = "steg_mail.group_steg_mail_admin"
PAGE_SIZE = 30
REMOTE_LIMIT = 100


class MailClient(models.Model):
    _inherit = "steg.mail.message"

    @api.model
    def _client_accounts_with_roles(self):
        if not self.env.user.active or self.env.user.share or not self.env.user.has_group(USER):
            raise AccessError(_("You do not have access to the mail client."))
        # Explicit membership even when the ordinary configuration rule lets an
        # administrator inspect ALL account settings. Never cache across RPCs.
        memberships = self.env["steg.mail.account.access"].sudo().search([("user_id", "=", self.env.uid)])
        roles = {member.account_id.id: member.role for member in memberships}
        accounts = self.env["steg.mail.account"].search([("id", "in", list(roles)), ("active", "=", True)])
        return accounts, roles

    @api.model
    def _client_accounts(self):
        return self._client_accounts_with_roles()[0]

    @api.model
    def _client_editable_accounts(self):
        accounts, roles = self._client_accounts_with_roles()
        return accounts.filtered(lambda account: roles.get(account.id) in ("editor", "manager"))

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
        accounts, roles = self._client_accounts_with_roles()
        folders = self.env["steg.mail.folder"].search([
            ("account_id", "in", accounts.ids), ("present", "=", True)], order="account_id, name")
        counts = self.env["steg.mail.message.location"]._read_group([
            ("folder_id", "in", folders.ids), ("remote_present", "=", True), ("is_deleted", "=", False),
            ("is_seen", "=", False)], ["folder_id"], ["message_id:count_distinct"])
        unread = {folder.id: count for folder, count in counts}
        result = []
        folder_ids_by_account = {}
        for folder in folders:
            folder_ids_by_account.setdefault(folder.account_id.id, []).append(folder.id)
        for account in accounts:
            account_folders = folders.browse(folder_ids_by_account.get(account.id, []))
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
                    "trash": folder.is_trash, "junk": folder.is_junk, "special": folder.is_special, "unread": unread.get(folder.id, 0),
                })
            formatted.sort(key=lambda f: (not f["inbox"], f["name"].casefold()))
            result.append({"id": account.id, "name": account.name, "email": account.email, "role": roles[account.id],
                           "status": account.sync_status, "last_sync": fields.Datetime.to_string(account.last_sync) if account.last_sync else False,
                           "folders": formatted, "can_sync": roles[account.id] in ("editor", "manager")})
        return {"accounts": result, "can_configure": self.env.user.has_group(ADMIN),
                "inbox_unread": sum(f["unread"] for a in result for f in a["folders"] if f["inbox"])}

    @api.model
    def _client_available_domain(self, mode):
        return [] if mode == "pinned" else [("remote_available", "=", True)]

    @api.model
    def _client_sent_domain(self, live):
        return [("location_ids", "any", live + [("folder_id.is_sent", "=", True), ("folder_id.present", "=", True)])]

    @api.model
    def _client_special_domain(self, mode, accounts, live):
        field = {"trash":"is_trash","archive":"is_archive","junk":"is_junk"}[mode]
        return [("location_ids","any",live+[("folder_id."+field,"=",True),("folder_id.present","=",True)])]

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
        elif mode in ("trash", "archive", "junk"):
            domain = expression.AND([domain,self._client_special_domain(mode,accounts,live)])
        elif mode == "pinned":
            pins = self.env["steg.mail.thread.preference"].sudo().search([
                ("user_id", "=", self.env.uid), ("account_id", "in", accounts.ids), ("pinned", "=", True)])
            domain.append(("thread_id", "in", pins.thread_id.ids))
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
            "snippet": self.preview_snippet or "",
            "size": self.size_bytes, "attachment_count": self.attachment_count_actual or self.attachment_count_hint,
            "attachment_known": self.preview_complete or bool(self.attachment_count_actual) or self.attachment_index_state in ("hint", "confirmed"),
            "attachment_hint": self.attachment_index_state == "hint",
            "thread_count": thread_count,
        }

    def _client_rows(self, counts=None, folder_id=False):
        if not self:
            return []
        names = ["thread_id", "subject", "email_from", "email_to", "message_date", "account_id",
                 "is_read", "is_flagged", "remote_available", "preview_snippet", "size_bytes",
                 "attachment_count_actual", "attachment_count_hint", "preview_complete", "attachment_index_state"]
        if "local_origin" in self._fields:
            names.append("local_origin")
        # Odoo 18 fetches these stored columns in one query; large body fields
        # are explicitly non-prefetched, and remain available in the detail view.
        self.fetch(names)
        self.mapped("account_id").fetch(["name"])
        rows = [msg._client_row((counts or {}).get(msg.id, 1)) for msg in self]
        if folder_id:
            # One message may have different flag values in different folders.
            # Display the flags of the selected remote folder, not the global
            # aggregate used by unified views and the advanced search.
            grouped = self.env["steg.mail.message.location"]._read_group([
                ("message_id", "in", self.ids), ("folder_id", "=", folder_id),
                ("remote_present", "=", True), ("is_deleted", "=", False)],
                ["message_id", "is_seen", "is_flagged"], ["id:count"])
            flags = {}
            for msg, seen, starred, _count in grouped:
                prior = flags.get(msg.id, (True, False))
                flags[msg.id] = (prior[0] and bool(seen), prior[1] or bool(starred))
            for row in rows:
                if row["id"] in flags:
                    row["read"], row["flagged"] = flags[row["id"]]
        return rows

    @api.model
    def _client_grouped_rows(self, domain, offset, folder_id=False):
        # Query 1: the page of conversation keys and latest visible dates.
        groups_page = self._read_group(domain, ["thread_id"], ["message_date:max", "id:count", "id:max"],
                                       offset=offset, limit=PAGE_SIZE + 1,
                                       order="message_date:max DESC, id:max DESC")
        page = groups_page[:PAGE_SIZE]
        if not page:
            return [], False
        # Query 2: choose the maximum ID *at the maximum matching date* for
        # all page conversations. MAX(id) alone is not the latest message.
        # Avoid one ORM search per conversation and keep the original domain.
        # MAX ignores NULL dates when the conversation contains dated messages.
        candidates = expression.OR([
            [("thread_id", "=", thread.id or False), ("message_date", "=", latest or False)]
            for thread, latest, _count, _id in page])
        winners = self._read_group(expression.AND([domain, candidates]), ["thread_id"], ["id:max"])
        ids = {thread.id or False: rid for thread, rid in winners}
        ordered = [ids[key] for thread, _date, _count, _id in page
                   for key in [thread.id or False] if key in ids]
        # A folder/search determines which conversations appear and which
        # message represents each one, not the size of the conversation.
        # Count all canonical indexed messages (including sent/local history)
        # in those account-scoped threads, just as the reader does.
        thread_ids = [thread.id for thread, *_ in page if thread]
        representatives = self.browse(ordered)
        full_groups = self._read_group([
            ("account_id", "in", representatives.mapped("account_id").ids),
            ("thread_id", "in", thread_ids), ("merged_into_id", "=", False),
        ], ["thread_id"], ["id:count"])
        totals = {thread.id: count for thread, count in full_groups}
        counts = {ids[key]: totals.get(key, count) for thread, _date, count, _id in page
                  for key in [thread.id or False] if key in ids}
        rows = representatives._client_rows(counts, folder_id=folder_id)

        # A conversation remains unread/starred if any matching message is.
        # In a physical folder use the flags of that folder only.
        matching_domain = expression.AND([domain, [("thread_id", "in", thread_ids)]])
        flags = {}
        if folder_id:
            matching = self.search(matching_domain)
            matching.fetch(["thread_id"])
            by_message = {msg.id: msg.thread_id.id for msg in matching}
            groups = self.env["steg.mail.message.location"]._read_group([
                ("message_id", "in", matching.ids), ("folder_id", "=", folder_id),
                ("remote_present", "=", True), ("is_deleted", "=", False),
            ], ["message_id", "is_seen", "is_flagged"], ["id:count"])
            flag_groups = [(by_message[msg.id], seen, starred) for msg, seen, starred, _ in groups]
        else:
            groups = self._read_group(matching_domain, ["thread_id", "is_read", "is_flagged"], ["id:count"])
            flag_groups = [(thread.id, seen, starred) for thread, seen, starred, _ in groups]
        for thread_id, seen, starred in flag_groups:
            prior = flags.get(thread_id, (True, False))
            flags[thread_id] = (prior[0] and bool(seen), prior[1] or bool(starred))
        for row in rows:
            if row["thread_id"] in flags:
                row["read"], row["flagged"] = flags[row["thread_id"]]
        return rows, len(groups_page) > PAGE_SIZE

    @api.model
    def mailbox_list(self, mode="inbox", account_id=False, folder_id=False, query="", offset=0, grouped=True, advanced=None):
        if type(offset) is not int or offset < 0 or offset > 100000 or type(grouped) is not bool:
            raise UserError(_("Invalid page."))
        try:
            text, operators = quick_search(query or "")
        except ValueError as exc:
            raise UserError(str(exc)) from None
        domain = self._client_advanced_domain(advanced) if advanced is not None else self._client_domain(mode, account_id, folder_id, text)
        if operators:
            domain = expression.AND([domain, self._client_advanced_domain(operators)])
        selected_folder = folder_id if advanced is None and mode == "folder" else False
        if grouped:
            rows, more = self._client_grouped_rows(domain, offset, selected_folder)
        else:
            records = self.search(domain, order="message_date desc, id desc", offset=offset, limit=PAGE_SIZE + 1)
            rows = records[:PAGE_SIZE]._client_rows(folder_id=selected_folder)
            more = len(records) > PAGE_SIZE
        return {"rows": rows, "more": more, "page_size": PAGE_SIZE}

    @api.model
    def mailbox_search_remote(self, folder_id, query, offset=0):
        return self.mailbox_search_remote_many([folder_id], query, offset)

    @api.model
    def mailbox_search_remote_many(self, folder_ids, query, offset=0):
        """Bounded multi-folder IMAP TEXT; paginate remote locations in folder/UID order."""
        if not isinstance(query, str) or not 2 <= len(query.strip()) <= 200:
            raise UserError(_("Enter at least two characters to search on the server."))
        if (not isinstance(folder_ids, list) or not 1 <= len(folder_ids) <= 5
                or any(type(fid) is not int or fid <= 0 for fid in folder_ids)
                or len(set(folder_ids)) != len(folder_ids) or type(offset) is not int or not 0 <= offset <= 100000):
            raise UserError(_("Select up to five folders and a valid page."))
        accounts = self._client_accounts()
        folders = [self._client_folder(fid, accounts).sudo() for fid in folder_ids]
        account = folders[0].account_id
        if any(f.account_id != account for f in folders):
            raise UserError(_("Search folders in a single mailbox."))
        if not account._lock():
            raise UserError(_("This account is being synchronized. Try again later."))
        rows, total, seen = [], 0, set()
        try:
            with account._connection() as session:
                for folder in folders:
                    validity, _remote = folder._verify_generation(session)
                    matches = sorted(session.search_text(query.strip()), reverse=True)
                    start = max(0, offset - total)
                    end = max(0, offset + PAGE_SIZE - total)
                    uids = matches[start:end]
                    total += len(matches)
                    if not uids:
                        continue
                    existing = self.env["steg.mail.message.location"].sudo().search([
                        ("folder_id", "=", folder.id), ("uidvalidity", "=", validity),
                        ("uid", "in", [uid_string(uid) for uid in uids])])
                    known = {int(loc.uid): loc for loc in existing}
                    _count, fetched = folder._index_headers(session, validity, uids, known)
                    self._client_folder(folder.id, self._client_accounts())
                    ids = [known[uid].message_id.id for uid in uids if uid in fetched and uid in known
                           and known[uid].remote_present and not known[uid].is_deleted]
                    records = self.search([("id", "in", ids), ("merged_into_id", "=", False)])
                    by_id = {row["id"]: row for row in records._client_rows(folder_id=folder.id)}
                    for mid in ids:
                        if mid in by_id and mid not in seen:
                            row = by_id[mid]
                            row["remote_folder_id"] = folder.id
                            row["remote_folder"] = folder.name
                            rows.append(row)
                            seen.add(mid)
        except transport.MailError as exc:
            raise UserError(str(exc)) from None
        return {"rows": rows, "more": offset + PAGE_SIZE < total, "limited": False,
                "matched": total, "page_size": PAGE_SIZE}

    @api.model
    def mailbox_message(self, message_id, refresh=False):
        message = self._client_record(message_id)
        error = False
        upgrade_preview=bool(message.preview_html and not message.preview_reader_html)
        if (not message.preview_complete or refresh or upgrade_preview) and message.remote_available:
            try:
                # A failed load should not invalidate the entire RPC or leave a partial index.
                with self.env.cr.savepoint():
                    message = message._load_payload(refresh=bool(refresh or upgrade_preview))
            except UserError as exc:
                error = str(exc)
        message.check_access("read")
        if message.thread_id:
            thread_domain = [
                ("account_id", "=", message.account_id.id),
                ("thread_id", "=", message.thread_id.id), ("merged_into_id", "=", False)]
            conversation = self.search(thread_domain, order="message_date desc, id desc", limit=101)
            thread_count = self.search_count(thread_domain) if len(conversation) > 100 else len(conversation)
        else:
            conversation = message
            thread_count = 1
        items = conversation[:100]._client_rows()
        if message.id not in {m["id"] for m in items}:
            items.append(message._client_row())
        items.sort(key=lambda item: (item["date"] or "", item["id"]))
        cid_urls, ambiguous_cids = {}, set()
        for attachment in message.attachment_ids:
            if attachment.content_id and attachment.mimetype in ("image/png", "image/jpeg", "image/gif", "image/webp"):
                # URLs generated by the server, not from email-controlled attributes.
                if attachment.content_id in cid_urls:
                    ambiguous_cids.add(attachment.content_id)
                cid_urls[attachment.content_id] = "/steg_mail/inline/" + str(attachment.id)
        for cid in ambiguous_cids:
            cid_urls.pop(cid,None)
        return dict(message._client_row(thread_count), cc=message.email_cc or "", reply_to=message.reply_to or "",
                    list_id=message.list_id or "", unsubscribe_url=unsubscribe_link(message.list_unsubscribe),
                    body_text=message.preview_text or "", body_html=reader_html(message.preview_reader_html or message.preview_html or "", cid_urls),
                    body_loaded=bool(message.preview_cached_at), body_error=error,
                    cached_at=fields.Datetime.to_string(message.preview_cached_at) if message.preview_cached_at else False,
                    conversation=items, conversation_limited=len(conversation) > 100,
                    folders=message.location_ids.filtered(lambda loc: loc.remote_present and not loc.is_deleted).mapped("folder_id.name"),
                    attachments=[{"id": a.id, "name": a.name, "size": a.size_bytes, "type": a.mimetype,
                                  "inline": a.inline} for a in message.attachment_ids])

    @api.model
    def mailbox_headers(self, message_id):
        message = self._client_record(message_id)
        if not message.account_id._steg_can_eml(self._client_accounts_with_roles()[1].get(message.account_id.id)):
            raise AccessError(_("Header export is disabled for this mailbox."))
        raw = message._fetch_complete_raw()
        import hashlib
        if message.content_sha256 and hashlib.sha256(raw).hexdigest() != message.content_sha256:
            raise UserError(_("The message has changed."))
        message=self._client_record(message_id)
        if not message.account_id._steg_can_eml(self._client_accounts_with_roles()[1].get(message.account_id.id)):
            raise AccessError(_("Header export is disabled for this mailbox."))
        return visible_headers(raw)

    @api.model
    def mailbox_sync_diagnostics(self, account_id):
        accounts, roles = self._client_accounts_with_roles()
        if type(account_id) is not int or account_id not in accounts.ids:
            raise AccessError(_("Mailbox unavailable."))
        account = accounts.browse(account_id).sudo()
        folders = account.folder_ids.filtered("present")
        return {"name": account.name, "status": account.sync_status, "enabled": account.sync_enabled,
                "since": fields.Date.to_string(account.sync_since), "last_sync": fields.Datetime.to_string(account.last_sync) if account.last_sync else "",
                "can_repair": roles[account_id] == "manager",
                "folders": [{"id": f.id, "name": f.name, "enabled": f.sync_enabled, "pending": f.pending_count,
                             "retry": f.retry_count, "backfill": f.backfill_pending,
                             "last_sync": fields.Datetime.to_string(f.last_sync) if f.last_sync else "",
                             "error": bool(f.last_error)} for f in folders]}

    @api.model
    def mailbox_sync_now(self, account_id, repair_folder=False):
        accounts, roles = self._client_accounts_with_roles()
        if type(account_id) is not int or account_id not in accounts.ids or roles[account_id] not in ("editor", "manager"):
            raise AccessError(_("Mailbox editor access required."))
        account = accounts.browse(account_id).sudo()
        if not account.sync_enabled:
            raise UserError(_("Synchronization is disabled."))
        if not account._lock():
            raise UserError(_("Synchronization already running."))
        if repair_folder is not False:
            if roles[account_id] != "manager":
                raise AccessError(_("Mailbox manager access required."))
            folder = self._client_folder(repair_folder, accounts).sudo()
            if folder.account_id != account or not folder.sync_enabled:
                raise UserError(_("Folder is not enabled for this mailbox."))
            # Reconcile inventory on the next bounded pass. No history or
            # locations are deleted, and the original sync date is retained.
            folder.write({"last_attempt": False, "last_reconcile": False})
        return account._sync_account(locked=True)

    @api.model
    def mailbox_sync_stamp(self):
        accounts = self._client_accounts()
        return [[a.id, fields.Datetime.to_string(a.last_sync) if a.last_sync else False] for a in accounts]
