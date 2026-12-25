from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.osv import expression

USER = "steg_mail.group_steg_mail_user"
PAGE_SIZE = 25


class MailDocumentLink(models.Model):
    _name = "steg.mail.document.link"
    _description = "Private reference between a mailbox and an Odoo document"
    _order = "id desc"
    _sql_constraints = [
        ("one_source", "CHECK ((message_id IS NOT NULL AND thread_id IS NULL) OR (message_id IS NULL AND thread_id IS NOT NULL))",
         "A link references either a message or a conversation."),
        ("message_document_unique", "unique(policy_id, target_id, message_id)", "The message is already linked."),
        ("thread_document_unique", "unique(policy_id, target_id, thread_id)", "The conversation is already linked."),
    ]

    policy_id = fields.Many2one("steg.mail.document.policy", required=True, index=True, ondelete="restrict")
    target_id = fields.Integer(required=True, index=True)
    account_id = fields.Many2one("steg.mail.account", required=True, index=True, ondelete="cascade")
    message_id = fields.Many2one("steg.mail.message", index=True, ondelete="cascade")
    thread_id = fields.Many2one("steg.mail.thread", index=True, ondelete="cascade")

    @api.constrains("account_id", "message_id", "thread_id")
    def _check_account(self):
        for rec in self:
            source = rec.message_id or rec.thread_id
            if not source or source.account_id != rec.account_id:
                raise ValidationError(_("A link must remain in the source mailbox."))

    @api.model
    def _policy(self, model_name):
        if not isinstance(model_name, str) or not model_name or len(model_name) > 128:
            return self.env["steg.mail.document.policy"].sudo().browse()
        return self.env["steg.mail.document.policy"].sudo().search([
            ("model_id.model", "=", model_name), ("active", "=", True)], limit=1)

    @api.model
    def _document(self, model_name, target_id, editing=False):
        if not self.env.user.has_group(USER) or type(target_id) is not int or target_id <= 0:
            raise AccessError(_("Document is unavailable."))
        policy = self._policy(model_name)
        if not policy or model_name not in self.env:
            raise AccessError(_("Document is unavailable."))
        model = self.env[model_name]
        if model.is_transient() or not model._auto or "message_ids" not in model._fields or not hasattr(model, "message_post"):
            raise AccessError(_("Document is unavailable."))
        record = model.browse(target_id).exists()
        if not record or not record.has_access("read"):
            raise AccessError(_("Document is unavailable."))
        if editing and not record.has_access("write"):
            raise AccessError(_("You cannot modify links on this document."))
        return policy, record

    @api.model
    def _thread_ids(self, message):
        if not message.thread_id:
            return []
        thread = message.thread_id
        root = thread.merged_into_id or thread
        return [root.id] + self.env["steg.mail.thread"].search([
            ("account_id", "=", message.account_id.id), ("merged_into_id", "=", root.id)]).ids

    @api.model
    def _links_for_message(self, message):
        message = message._canonical()
        return self.sudo().search([
            ("account_id", "=", message.account_id.id), ("policy_id.active", "=", True),
            "|", ("message_id", "in", message._client_alias_ids()),
            ("thread_id", "in", self._thread_ids(message)),
        ])

    @api.model
    def _client_link_info(self, message):
        message.check_access("read")
        editable = message.account_id.id in self.env["steg.mail.message"]._client_editable_accounts().ids
        rows = []
        for link in self._links_for_message(message):
            try:
                _policy, doc = self._document(link.policy_id.model_id.model, link.target_id)
            except AccessError:
                continue
            rows.append({"id": link.id, "model": doc._name, "res_id": doc.id,
                         "name": doc.read(["display_name"])[0]["display_name"],
                         "model_label": link.policy_id.model_id.name,
                         "scope": "conversation" if link.thread_id else "message",
                         "can_unlink": editable and doc.has_access("write")})
        return {"can_link": editable, "links": rows}

    @api.model
    def mailbox_document_models(self, message_id):
        self.env["steg.mail.message"]._client_record(message_id, editing=True)
        result = []
        for policy in self.env["steg.mail.document.policy"].sudo().search([("active", "=", True)]):
            name = policy.model_id.model
            if name in self.env and self.env[name].has_access("read") and self.env[name].has_access("write"):
                result.append({"model": name, "name": policy.model_id.name, "conversation": policy.allow_conversation})
        return result

    @api.model
    def mailbox_document_search(self, message_id, model_name, query):
        self.env["steg.mail.message"]._client_record(message_id, editing=True)
        policy = self._policy(model_name)
        if not policy or model_name not in self.env:
            raise AccessError(_("Document type is unavailable."))
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 200:
            return []
        model = self.env[model_name]
        if not model.has_access("read") or not model.has_access("write"):
            return []
        matches = model.name_search(query.strip(), operator="ilike", limit=30)
        result = []
        for rid, _label in matches:
            try:
                _policy, record = self._document(model_name, rid, editing=True)
            except AccessError:
                continue
            result.append({"id": record.id, "name": record.read(["display_name"])[0]["display_name"]})
        return result

    @api.model
    def link_mail(self, message_id, model_name, target_id, scope="message"):
        Message = self.env["steg.mail.message"]
        message = Message._client_record(message_id, editing=True)
        policy, doc = self._document(model_name, target_id, editing=True)
        if scope not in ("message", "conversation"):
            raise UserError(_("Invalid link scope."))
        if scope == "conversation" and (not policy.allow_conversation or not message.thread_id):
            raise UserError(_("Conversation links are not enabled for this document."))
        if not message.account_id.sudo()._lock():
            raise UserError(_("This mailbox is busy. Try again later."))
        domain = [("policy_id", "=", policy.id), ("target_id", "=", doc.id),
                  ("account_id", "=", message.account_id.id)]
        if scope == "conversation":
            domain.append(("thread_id", "in", self._thread_ids(message)))
            source = {"thread_id": (message.thread_id.merged_into_id or message.thread_id).id}
        else:
            domain.append(("message_id", "in", message._client_alias_ids()))
            source = {"message_id": message.id}
        if not self.sudo().search_count(domain):
            self.sudo().create(dict(source, policy_id=policy.id, target_id=doc.id, account_id=message.account_id.id))
        return self._client_link_info(message)

    @api.model
    def unlink_mail(self, link_id):
        if type(link_id) is not int or link_id <= 0:
            raise AccessError(_("Link unavailable."))
        Message = self.env["steg.mail.message"]
        accounts = Message._client_editable_accounts()
        link = self.sudo().search([("id", "=", link_id), ("account_id", "in", accounts.ids)], limit=1)
        if not link:
            raise AccessError(_("Link unavailable."))
        self._document(link.policy_id.model_id.model, link.target_id, editing=True)
        if not link.account_id._lock():
            raise UserError(_("This mailbox is busy. Try again later."))
        link.unlink()
        return True

    @api.model
    def _document_links(self, policy, doc, accounts):
        return self.sudo().search([
            ("policy_id", "=", policy.id), ("target_id", "=", doc.id),
            ("account_id", "in", accounts.ids)])

    @api.model
    def _document_domain(self, policy, doc, accounts, links):
        message_ids = {link.message_id.merged_into_id.id or link.message_id.id for link in links if link.message_id}
        thread_ids = {link.thread_id.merged_into_id.id or link.thread_id.id for link in links if link.thread_id}
        alternatives = [[("id", "in", list(message_ids))], [("thread_id", "in", list(thread_ids))]]
        # Optional integration without a hard dependency on Contacts addon:
        # only dynamic references, not copied chatter messages or notifications.
        if policy.auto_contact and doc._name == "res.partner" and hasattr(doc, "_steg_mail_history_domain"):
            auto = accounts.sudo().filtered("chatter_auto_contact")
            if auto:
                alternatives.append(doc._steg_mail_history_domain(account_ids=auto.ids))
        return expression.AND([[("account_id", "in", accounts.ids), ("merged_into_id", "=", False)],
                               expression.OR(alternatives)])

    @api.model
    def chatter_summary(self, model_name, target_id):
        # Called on every saved chatter document. No error or existence indicator
        # for users lacking either document access or a configured model.
        try:
            policy, doc = self._document(model_name, target_id)
            accounts = self.env["steg.mail.message"]._client_accounts()
        except AccessError:
            return {"visible": False, "count": 0}
        if not accounts:
            return {"visible": False, "count": 0}
        links = self._document_links(policy, doc, accounts)
        count = self.env["steg.mail.message"].search_count(self._document_domain(policy, doc, accounts, links))
        return {"visible": True, "count": count}

    @api.model
    def chatter_list(self, model_name, target_id, offset=0):
        policy, doc = self._document(model_name, target_id)
        Message = self.env["steg.mail.message"]
        accounts = Message._client_accounts()
        editable = set(Message._client_editable_accounts().ids) if doc.has_access("write") else set()
        if type(offset) is not int or offset < 0 or offset > 100000:
            raise UserError(_("Invalid page."))
        links = self._document_links(policy, doc, accounts)
        domain = self._document_domain(policy, doc, accounts, links)
        records = Message.search(domain, order="message_date desc, id desc", limit=PAGE_SIZE + 1, offset=offset)
        rows = []
        for msg in records[:PAGE_SIZE]:
            explicit = []
            for link in links:
                if (link.message_id and (link.message_id.merged_into_id.id or link.message_id.id) == msg.id) or (
                    link.thread_id and (link.thread_id.merged_into_id.id or link.thread_id.id) == msg.thread_id.id):
                    explicit.append({"id": link.id, "scope": "conversation" if link.thread_id else "message",
                                     "can_unlink": link.account_id.id in editable})
            rows.append(dict(msg._client_row(), links=explicit, automatic=not bool(explicit)))
        return {"rows": rows, "more": len(records) > PAGE_SIZE, "page_size": PAGE_SIZE,
                "can_link": bool(editable), "conversation": policy.allow_conversation,
                "count": Message.search_count(domain)}

    @api.model
    def chatter_search(self, model_name, target_id, query):
        _policy, _doc = self._document(model_name, target_id, editing=True)
        Message = self.env["steg.mail.message"]
        accounts = Message._client_editable_accounts()
        if not isinstance(query, str) or not 2 <= len(query.strip()) <= 200:
            return []
        domain = expression.AND([
            [("account_id", "in", accounts.ids), ("merged_into_id", "=", False)],
            expression.OR([[(field, "ilike", query.strip())] for field in ("subject", "email_from", "email_to", "preview_text")]),
        ])
        return [msg._client_row() for msg in Message.search(domain, order="message_date desc, id desc", limit=30)]
