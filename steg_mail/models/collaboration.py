"""Private, mailbox-scoped collaboration and per-user saved searches."""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

STATES = [("unclassified", "Unclassified"), ("pending", "Pending"), ("working", "In progress"),
          ("waiting", "Waiting for reply"), ("resolved", "Resolved")]
STATE_KEYS = {key for key, _label in STATES}
COLORS = ("#64748b", "#2563eb", "#047857", "#b45309", "#be185d", "#7c3aed", "#b91c1c", "#0f766e")


def _ids(value, limit=100):
    if not isinstance(value, list) or len(value) > limit or any(type(i) is not int or i <= 0 for i in value):
        raise UserError(_("Invalid selection."))
    return list(dict.fromkeys(value))


def _short(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        raise UserError(_("Invalid text."))
    return value.strip()


class MailTag(models.Model):
    _name = "steg.mail.tag"
    _description = "Mailbox-specific conversation label"
    _order = "name, id"
    account_id = fields.Many2one("steg.mail.account", required=True, index=True, ondelete="cascade")
    name = fields.Char(required=True, size=80)
    name_key = fields.Char(required=True, readonly=True)
    color = fields.Char(required=True, default=COLORS[0])
    active = fields.Boolean(default=True)
    _sql_constraints = [("account_name_key", "unique(account_id, name_key)", "This label already exists in this mailbox.")]

    @api.constrains("color")
    def _check_color(self):
        if any(tag.color not in COLORS for tag in self):
            raise ValidationError(_("Choose an available label color."))


class MailNote(models.Model):
    _name = "steg.mail.note"
    _description = "Private conversation note"
    _order = "create_date, id"
    thread_id = fields.Many2one("steg.mail.thread", required=True, index=True, ondelete="cascade")
    account_id = fields.Many2one(related="thread_id.account_id", store=True, index=True)
    author_id = fields.Many2one("res.users", required=True, ondelete="restrict")
    body = fields.Text(required=True)
    edited = fields.Boolean(default=False)
    removed = fields.Boolean(default=False)


class MailFavorite(models.Model):
    _name = "steg.mail.favorite"
    _description = "Personal saved mail search"
    _order = "sequence, id"
    owner_id = fields.Many2one("res.users", required=True, index=True, ondelete="cascade")
    name = fields.Char(required=True, size=100)
    sequence = fields.Integer(default=10)
    criteria = fields.Json(required=True, prefetch=False)


class MailThreadPreference(models.Model):
    _name = "steg.mail.thread.preference"
    _description = "Private conversation preferences"
    _sql_constraints = [("one_user_thread", "unique(user_id, thread_id)", "Conversation preference already exists.")]
    user_id = fields.Many2one("res.users", required=True, index=True, ondelete="cascade")
    thread_id = fields.Many2one("steg.mail.thread", required=True, index=True, ondelete="cascade")
    account_id = fields.Many2one(related="thread_id.account_id", store=True, index=True)
    pinned = fields.Boolean(default=False)
    muted = fields.Boolean(default=False)


class Account(models.Model):
    _inherit = "steg.mail.account"
    eml_export = fields.Selection([("disabled", "Disabled"), ("editors", "Editors and managers"),
                                  ("members", "All mailbox members")], default="editors", required=True,
                                 groups="steg_mail.group_steg_mail_admin")

    def _steg_responsibles(self):
        self.ensure_one()
        return self.sudo().access_ids.filtered(lambda m: m.role in ("editor", "manager")
            and m.user_id.active and not m.user_id.share).mapped("user_id").filtered(
                lambda u: u.with_user(u).has_group("steg_mail.group_steg_mail_user"))

    def _steg_can_eml(self, role):
        self.ensure_one()
        return self.active and (self.sudo().eml_export == "members" or (
            self.sudo().eml_export == "editors" and role in ("editor", "manager")))


class Thread(models.Model):
    _inherit = "steg.mail.thread"
    tag_ids = fields.Many2many("steg.mail.tag", "steg_mail_thread_tag_rel", "thread_id", "tag_id", copy=False)
    work_state = fields.Selection(STATES, default="unclassified", required=True, index=True, copy=False)
    responsible_id = fields.Many2one("res.users", index=True, ondelete="set null", copy=False)

    def _merge_into(self, target):
        target = target.sudo()
        for other in self.sudo() - target:
            if other.account_id != target.account_id:
                raise ValidationError(_("Conversations from different accounts cannot be merged."))
            vals = {"tag_ids": [fields.Command.link(tag.id) for tag in other.with_context(active_test=False).tag_ids]}
            if target.work_state == "unclassified" and other.work_state != "unclassified":
                vals["work_state"] = other.work_state
            if not target.responsible_id and other.responsible_id in target.account_id._steg_responsibles():
                vals["responsible_id"] = other.responsible_id.id
            target.write(vals)
            self.env["steg.mail.note"].sudo().search([("thread_id", "=", other.id)]).write({"thread_id": target.id})
            self._steg_merge_extra(other, target)
        return super()._merge_into(target)

    def _steg_merge_extra(self, other, target):
        """Other addons can move transient data before merging the alias."""
        Preference = self.env["steg.mail.thread.preference"].sudo()
        for row in Preference.search([("thread_id", "=", other.id)]):
            existing = Preference.search([("thread_id", "=", target.id), ("user_id", "=", row.user_id.id)], limit=1)
            if existing:
                existing.write({"pinned": existing.pinned or row.pinned, "muted": existing.muted or row.muted})
                row.unlink()
            else:
                row.thread_id = target.id

    def _steg_apply_classification(self, add, remove, state=None, responsible=None,
                                   only_unclassified=False, only_unassigned=False, validate_only=False):
        self.ensure_one()
        record = self.sudo()
        account = record.account_id
        Tag = self.env["steg.mail.tag"].sudo().with_context(active_test=False)
        tags = Tag.browse(add + remove).exists()
        if set(tags.ids) != set(add + remove) or any(t.account_id != account for t in tags):
            raise AccessError(_("A selected label is unavailable."))
        if any(not t.active for t in tags if t.id in add):
            raise UserError(_("Archived labels cannot be added."))
        if state is not None and state not in STATE_KEYS:
            raise UserError(_("Invalid conversation state."))
        if responsible is not None and responsible is not False and responsible not in account._steg_responsibles().ids:
            raise AccessError(_("The selected responsible user cannot edit this mailbox."))
        vals = {}
        existing = set(record.with_context(active_test=False).tag_ids.ids)
        commands = [fields.Command.unlink(i) for i in remove if i in existing] + [
            fields.Command.link(i) for i in add if i not in existing]
        if commands:
            vals["tag_ids"] = commands
        if state is not None and state != record.work_state and (not only_unclassified or record.work_state == "unclassified"):
            vals["work_state"] = state
        if responsible is not None and responsible != (record.responsible_id.id or False) and (
                not only_unassigned or not record.responsible_id):
            vals["responsible_id"] = responsible
        if vals and not validate_only:
            record.write(vals)
        return bool(vals)

    def _steg_summary(self):
        """Called only for threads of messages already authorized by the client."""
        self=self.with_context(active_test=False)
        self.fetch(["work_state", "responsible_id", "tag_ids"])
        return {t.id: {"tags": [{"id": tag.id, "name": tag.name, "color": tag.color, "active": tag.active}
                               for tag in t.with_context(active_test=False).tag_ids],
                       "work_state": t.work_state or "unclassified",
                       "work_state_label": _(dict(STATES).get(t.work_state, "Unclassified")),
                       "responsible_id": t.responsible_id.id or False,
                       "responsible": t.responsible_id.name or ""} for t in self.sudo()}


class Collaboration(models.Model):
    _inherit = "steg.mail.message"

    @api.model
    def _steg_account(self, account_id, roles=None):
        accounts, membership = self._client_accounts_with_roles()
        if type(account_id) is not int or account_id not in accounts.ids or (roles and membership.get(account_id) not in roles):
            raise AccessError(_("This mailbox is unavailable for this operation."))
        return accounts.browse(account_id)

    @api.model
    def _steg_thread(self, message_id, editing=False, lock=False):
        message = self._client_record(message_id, editing=editing)
        if lock:
            if not message.account_id.sudo()._lock():
                raise UserError(_("Mailbox busy. Try again."))
            message.invalidate_recordset(["thread_id", "merged_into_id"])
            message = self._client_record(message_id, editing=editing)
        if not message.thread_id:
            raise UserError(_("Conversation unavailable."))
        return message.thread_id

    @api.model
    def mailbox_state(self):
        result = super().mailbox_state()
        accounts = self.env["steg.mail.account"].sudo().browse([a["id"] for a in result["accounts"]])
        tags = self.env["steg.mail.tag"].sudo().search([("account_id", "in", accounts.ids)])
        unread={}
        if accounts:
            self.env["steg.mail.message"].flush_model(["thread_id","account_id","remote_available","is_read","merged_into_id"])
            self.env["steg.mail.thread"].flush_model(["tag_ids"])
            self.env.cr.execute("""SELECT rel.tag_id, count(*) FROM steg_mail_thread_tag_rel rel
                JOIN steg_mail_message msg ON msg.thread_id=rel.thread_id
                WHERE msg.account_id=ANY(%s) AND msg.remote_available=true AND msg.is_read=false
                  AND msg.merged_into_id IS NULL GROUP BY rel.tag_id""", (accounts.ids,))
            unread=dict(self.env.cr.fetchall())
        by_account = {}
        for tag in tags:
            by_account.setdefault(tag.account_id.id, []).append({"id": tag.id, "name": tag.name, "color": tag.color, "active": True, "unread":unread.get(tag.id,0)})
        for item, account in zip(result["accounts"], accounts):
            item["tags"] = by_account.get(item["id"], [])
            item["responsibles"] = [{"id": u.id, "name": u.name} for u in account._steg_responsibles()]
            item["can_classify"] = item["role"] in ("editor", "manager")
            item["can_manage_labels"] = item["role"] == "manager"
            item["can_eml"] = account._steg_can_eml(item["role"])
        result["favorites"] = self.mailbox_favorites()
        result["work_states"] = [{"id": key, "name": _(label)} for key, label in STATES]
        return result

    @api.model
    def mailbox_tag_save(self, account_id, tag_id, name, color, active=True):
        account = self._steg_account(account_id, ("manager",))
        if not account.sudo()._lock():
            raise UserError(_("Mailbox busy. Try again."))
        self._steg_account(account_id, ("manager",))
        name = _short(name, 80)
        if color not in COLORS or type(active) is not bool:
            raise UserError(_("Invalid label color or status."))
        Tag = self.env["steg.mail.tag"].sudo().with_context(active_test=False)
        vals = {"name": name, "name_key": name.casefold(), "color": color, "active": active}
        if tag_id is False:
            if not active:
                raise UserError(_("Create an active label."))
            tag = Tag.create(dict(vals, account_id=account.id))
        else:
            if type(tag_id) is not int:
                raise UserError(_("Invalid label."))
            tag = Tag.search([("id", "=", tag_id), ("account_id", "=", account.id)], limit=1)
            if not tag:
                raise AccessError(_("Label unavailable."))
            tag.write(vals)
        return tag.id

    @api.model
    def mailbox_tags(self, account_id):
        account = self._steg_account(account_id, ("manager",))
        return [{"id": t.id, "name": t.name, "color": t.color, "active": t.active}
                for t in self.env["steg.mail.tag"].sudo().with_context(active_test=False).search([("account_id", "=", account.id)])]

    @api.model
    def mailbox_classify(self, message_ids, add=None, remove=None, state=None, responsible=None):
        ids = _ids(message_ids)
        add, remove = _ids(add or []), _ids(remove or [])
        if set(add) & set(remove) or (state is not None and (not isinstance(state, str) or state not in STATE_KEYS)):
            raise UserError(_("Invalid classification."))
        if responsible is not None and responsible is not False and (type(responsible) is not int or responsible <= 0):
            raise UserError(_("Invalid responsible user."))
        if not ids:
            raise UserError(_("Select messages."))
        accounts = self._client_editable_accounts()
        records = self.search([("id", "in", ids), ("account_id", "in", accounts.ids)])
        if set(records.ids) != set(ids):
            raise AccessError(_("A selected message is unavailable."))
        # Deterministic locks, shared with indexing and rules; no partial batch.
        for account in records.mapped("account_id").sorted("id"):
            if not account.sudo()._lock():
                raise UserError(_("Mailbox busy. Try again."))
        records.invalidate_recordset(["merged_into_id", "thread_id"])
        threads = self.env["steg.mail.thread"]
        for mid in ids:
            threads |= self._steg_thread(mid, editing=True)
        for thread in threads:
            thread._steg_apply_classification(add, remove, state, responsible)
        return len(threads)

    @api.model
    def mailbox_merge_threads(self, selection, target_message_id):
        """Join whole conversations in one editable mailbox, never IMAP messages.

        The caller supplies the displayed thread IDs as a concurrency guard:
        never merge a different conversation if indexing regrouped the rows
        while the confirmation dialog was open.
        """
        if (not isinstance(selection, list) or not 2 <= len(selection) <= 100
                or type(target_message_id) is not int or target_message_id <= 0):
            raise UserError(_("Select at least two different conversations."))
        expected = {}
        for pair in selection:
            if (not isinstance(pair, list) or len(pair) != 2
                    or any(type(value) is not int or value <= 0 for value in pair)
                    or pair[0] in expected):
                raise UserError(_("Invalid selection."))
            expected[pair[0]] = pair[1]
        if target_message_id not in expected or len(set(expected.values())) != len(expected):
            raise UserError(_("Select different conversations and a primary conversation."))

        # Resolve all messages under the caller's membership and ACLs before sudo.
        messages = {mid: self._client_record(mid, editing=True) for mid in expected}
        accounts = self.browse([msg.id for msg in messages.values()]).mapped("account_id")
        if len(accounts) != 1:
            raise UserError(_("Conversations from different accounts cannot be merged."))
        account = accounts[0]
        if not account.sudo()._lock():
            raise UserError(_("Mailbox busy. Try again."))

        # Re-read aliases and permissions after acquiring the same per-account
        # lock used by synchronization, payload reconciliation and classification.
        self.browse(list(expected) + [msg.id for msg in messages.values()]).invalidate_recordset(
            ["thread_id", "merged_into_id", "account_id"])
        messages = {mid: self._client_record(mid, editing=True) for mid in expected}
        threads = self.browse([msg.id for msg in messages.values()]).mapped("thread_id")
        threads.invalidate_recordset(["merged_into_id", "account_id", "tag_ids", "work_state", "responsible_id"])
        if (len(threads) != len(expected)
                or any(not msg.thread_id or msg.account_id != account
                       or msg.thread_id.id != expected[mid] or msg.thread_id.account_id != account
                       or msg.thread_id.merged_into_id for mid, msg in messages.items())):
            raise UserError(_("The conversations have changed. Refresh the list and select them again."))

        primary = messages[target_message_id]
        target = primary.thread_id
        # Existing canonical merge also migrates identifiers (future replies),
        # labels, notes, personal preferences, presence and alias references.
        # It never merges/deletes individual messages or calls the IMAP transport.
        (threads - target).sorted("id")._merge_into(target)
        return {"message_id": primary.id, "thread_id": target.id, "merged_threads": len(threads)}

    @api.model
    def mailbox_notes(self, message_id, before=0):
        thread = self._steg_thread(message_id)
        role = self._client_accounts_with_roles()[1].get(thread.account_id.id)
        domain = [("thread_id", "=", thread.id)]
        if before:
            if type(before) is not int or before < 1:
                raise UserError(_("Invalid note page."))
            domain += [("id", "<", before)]
        notes = self.env["steg.mail.note"].sudo().search(domain, order="id desc", limit=101)
        return {"more": len(notes) > 100, "rows": [{
            "id": n.id, "author": n.author_id.name, "date": fields.Datetime.to_string(n.create_date),
            "body": "" if n.removed else n.body, "edited": n.edited, "removed": n.removed,
            "can_edit": not n.removed and n.author_id.id == self.env.uid and role in ("editor", "manager"),
            "can_remove": not n.removed and (role == "manager" or (role == "editor" and n.author_id.id == self.env.uid)),
        } for n in notes[:100]]}

    @api.model
    def mailbox_note_change(self, message_id, note_id=False, body="", remove=False):
        thread = self._steg_thread(message_id, editing=True, lock=True)
        role = self._client_accounts_with_roles()[1].get(thread.account_id.id)
        if type(remove) is not bool:
            raise UserError(_("Invalid note change."))
        Note = self.env["steg.mail.note"].sudo()
        if note_id is False and not remove:
            Note.create({"thread_id": thread.id, "author_id": self.env.uid, "body": _short(body, 10000)})
        else:
            if type(note_id) is not int:
                raise UserError(_("Invalid note."))
            note = Note.search([("id", "=", note_id), ("thread_id", "=", thread.id), ("removed", "=", False)], limit=1)
            if not note or (note.author_id.id != self.env.uid and not (remove and role == "manager")):
                raise AccessError(_("Note unavailable."))
            note.write({"removed": True, "body": _("Removed note")} if remove else {"body": _short(body, 10000), "edited": True})
        return self.mailbox_notes(message_id)

    def _client_rows(self, counts=None, folder_id=False):
        rows = super()._client_rows(counts, folder_id=folder_id)
        summaries = self.mapped("thread_id")._steg_summary()
        prefs = self._mail_thread_preferences(self.mapped("thread_id").ids)
        for row in rows:
            row.update(summaries.get(row["thread_id"], {}))
            row.update(prefs.get(row["thread_id"], {}))
        return rows

    @api.model
    def mailbox_message(self, message_id, refresh=False):
        result = super().mailbox_message(message_id, refresh=refresh)
        message = self._client_record(result["id"])
        thread = message.thread_id
        result.update(thread._steg_summary().get(thread.id, {}))
        result.update(self._mail_thread_preferences(thread.ids).get(thread.id, {}))
        result["notes"] = self.mailbox_notes(message.id) if thread else False
        result["can_eml"] = message.account_id._steg_can_eml(self._client_accounts_with_roles()[1].get(message.account_id.id))
        return result

    def _mail_thread_preferences(self, thread_ids):
        rows = self.env["steg.mail.thread.preference"].sudo().search([
            ("user_id", "=", self.env.uid), ("thread_id", "in", thread_ids)])
        return {r.thread_id.id: {"pinned": r.pinned, "muted": r.muted} for r in rows}

    @api.model
    def mailbox_thread_preference(self, message_id, key, value):
        if key not in ("pinned", "muted") or type(value) is not bool:
            raise UserError(_("Invalid conversation preference."))
        message = self._client_record(message_id)
        if not message.account_id.sudo()._lock():
            raise UserError(_("Mailbox busy. Try again."))
        message = self._client_record(message_id)
        if not message.thread_id:
            raise UserError(_("Conversation unavailable."))
        Preference = self.env["steg.mail.thread.preference"].sudo()
        row = Preference.search([("user_id", "=", self.env.uid), ("thread_id", "=", message.thread_id.id)], limit=1)
        if row:
            row[key] = value
            if not row.pinned and not row.muted:
                row.unlink()
        elif value:
            if Preference.search_count([("user_id", "=", self.env.uid)], limit=1000) >= 1000:
                raise UserError(_("Conversation preference limit reached."))
            Preference.create({"user_id": self.env.uid, "thread_id": message.thread_id.id, key: value})
        return True

    @api.model
    def _steg_favorite_criteria(self, criteria):
        allowed = {"mode", "account_id", "folder_id", "query", "grouped", "advanced"}
        if not isinstance(criteria, dict) or set(criteria) - allowed or type(criteria.get("grouped", True)) is not bool:
            raise UserError(_("Invalid saved search."))
        mode = criteria.get("mode", "inbox")
        account_id = criteria.get("account_id", False)
        folder_id = criteria.get("folder_id", False)
        query = criteria.get("query", "")
        advanced = criteria.get("advanced", None)
        if not isinstance(query, str) or len(query) > 200 or mode not in ("inbox", "all", "sent", "unread", "flagged", "folder", "advanced", "archive", "trash", "junk", "pinned"):
            raise UserError(_("Invalid saved search."))
        if advanced is not None and advanced is not False:
            self._client_advanced_domain(advanced)
            mode, account_id, folder_id, query = "advanced", False, False, ""
        else:
            if mode == "advanced" or (account_id is not False and (type(account_id) is not int or account_id <= 0)) or (
                    folder_id is not False and (type(folder_id) is not int or folder_id <= 0)):
                raise UserError(_("Invalid saved search."))
            if (mode == "folder" and not folder_id) or (mode != "folder" and folder_id):
                raise UserError(_("Invalid saved folder."))
            self._client_domain(mode, account_id, folder_id, query)
            advanced = None
        return {"mode": mode, "account_id": account_id, "folder_id": folder_id,
                "query": query, "grouped": criteria.get("grouped", True), "advanced": advanced}

    @api.model
    def _steg_owned_favorite(self, favorite_id):
        self._client_accounts()
        if type(favorite_id) is not int:
            raise UserError(_("Invalid saved search."))
        favorite = self.env["steg.mail.favorite"].sudo().search([("id", "=", favorite_id), ("owner_id", "=", self.env.uid)], limit=1)
        if not favorite:
            raise AccessError(_("Saved search unavailable."))
        return favorite

    @api.model
    def mailbox_favorites(self):
        self._client_accounts()
        return [{"id": f.id, "name": f.name} for f in self.env["steg.mail.favorite"].sudo().search(
            [("owner_id", "=", self.env.uid)], limit=100)]

    @api.model
    def mailbox_favorite_save(self, favorite_id, name, criteria):
        self._client_accounts()
        vals = {"name": _short(name, 100), "criteria": self._steg_favorite_criteria(criteria)}
        if favorite_id is False:
            Favorite = self.env["steg.mail.favorite"].sudo()
            if Favorite.search_count([("owner_id", "=", self.env.uid)]) >= 100:
                raise UserError(_("Maximum 100 saved searches."))
            last = Favorite.search([("owner_id", "=", self.env.uid)], order="sequence desc, id desc", limit=1)
            Favorite.create(dict(vals, owner_id=self.env.uid, sequence=(last.sequence or 0) + 10))
        else:
            self._steg_owned_favorite(favorite_id).write(vals)
        return self.mailbox_favorites()

    @api.model
    def mailbox_favorite_open(self, favorite_id):
        favorite = self._steg_owned_favorite(favorite_id)
        return self._steg_favorite_criteria(favorite.criteria)

    @api.model
    def mailbox_favorite_change(self, favorite_id, operation):
        favorite = self._steg_owned_favorite(favorite_id)
        if operation == "delete":
            favorite.unlink()
        elif operation in ("up", "down"):
            records = self.env["steg.mail.favorite"].sudo().search([("owner_id", "=", self.env.uid)], limit=100)
            ids = records.ids
            idx = ids.index(favorite.id)
            new = idx + (-1 if operation == "up" else 1)
            if 0 <= new < len(ids):
                ids[idx], ids[new] = ids[new], ids[idx]
                for pos, rid in enumerate(ids, 1):
                    self.env["steg.mail.favorite"].sudo().browse(rid).sequence = pos * 10
        else:
            raise UserError(_("Invalid saved search action."))
        return self.mailbox_favorites()
