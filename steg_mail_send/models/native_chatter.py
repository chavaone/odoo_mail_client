"""Synchronize actual sent communications without calling message_post or sending again."""
import base64
import html
import logging
from email.utils import getaddresses
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.addons.steg_mail.services import mime
from odoo.addons.steg_mail_partner.models.address import partner_key
from ..services import outgoing, richtext

_logger = logging.getLogger(__name__)


class NativeMessage(models.Model):
    _inherit = "mail.message"

    steg_mail_client_copy = fields.Boolean(default=False, copy=False, readonly=True, index=True)


class Outbox(models.Model):
    _inherit = "steg.mail.outbox"

    def _publish_native(self, message):
        self.ensure_one()
        if not self.document_model:
            return
        caller = self.with_user(self.owner_id)
        # Recheck at publication, even after the SMTP call. Do not bypass the
        # user's document write access merely because the worker is privileged.
        policy, doc = caller._target(self.account_id, self.document_model, self.document_id)
        data = self.data
        combined_text, combined_html = outgoing.combined_body(data)
        status = _("Sent email") if self.state == "sent" else _("Email partially accepted by SMTP")
        files = ", ".join(item["name"] for item in data.get("attachments", []))
        # No BCC in published content. Attachments are retained only in the
        # mailbox, not duplicated into the broader document visibility scope.
        content = "<p><strong>%s</strong></p><p>%s: %s<br/>%s: %s" % (
            html.escape(status), html.escape(_("From")), html.escape(self.envelope_from),
            html.escape(_("To")), html.escape(data.get("to", "")))
        if data.get("cc"):
            content += "<br/>%s: %s" % (html.escape(_("Cc")), html.escape(data["cc"]))
        content += "</p><p><strong>%s</strong></p><div>%s</div>" % (
            html.escape(data.get("subject", "")), richtext.sanitize(combined_html) if combined_html else richtext.plain_to_html(combined_text))
        if files:
            content += "<p>%s: %s</p>" % (html.escape(_("Attachments in mailbox")), html.escape(files))
        # Direct mail.message creation is a historical entry, not message_post:
        # no follower subscription, notification routing or second delivery.
        self.env["mail.message"].sudo().create({
            "model": doc._name, "res_id": doc.id, "record_name": doc.display_name,
            "subject": data.get("subject") or _("Sent email"),
            "body": Markup(content), "message_type": "comment",
            "subtype_id": self.env.ref("mail.mt_note").id, "is_internal": True,
            "author_id": self.owner_id.partner_id.id, "email_from": self.envelope_from,
            "steg_mail_client_copy": True,
        })
        Link = self.env["steg.mail.document.link"].sudo()
        if not Link.search_count([("policy_id", "=", policy.id), ("target_id", "=", doc.id), ("message_id", "=", message.id)]):
            Link.create({"policy_id": policy.id, "target_id": doc.id,
                         "message_id": message.id, "account_id": self.account_id.id})


class NativeMail(models.Model):
    _inherit = "mail.mail"

    def _postprocess_sent_message(self, success_pids, failure_reason=False, failure_type=None):
        # Odoo 18 invokes this after state='sent' and before auto_delete.
        # Preserve its exact semantics: a history failure must not change
        # ordinary Odoo delivery or cause a second send.
        for mail in self.sudo().filtered(lambda m: m.state == "sent"):
            try:
                with self.env.cr.savepoint():
                    mail._steg_capture_sent_chatter(success_pids)
            except Exception:
                _logger.exception("Could not capture sent chatter email for mail.mail id %s", mail.id)
        return super()._postprocess_sent_message(success_pids, failure_reason=failure_reason, failure_type=failure_type)

    def _steg_capture_sent_chatter(self, success_pids):
        self.ensure_one()
        native = self.mail_message_id
        if not native or native.steg_mail_client_copy or not native.model or not native.res_id:
            return
        # Odoo comment from a user or explicitly composed outgoing email.
        # Exclude internal notes, system tracking, automated notices and marketing.
        if (native.message_type not in ("comment", "email_outgoing") or native.is_internal
                or native.subtype_id.internal or native.model in ("mailing.mailing", "discuss.channel")):
            return
        if "mailing_id" in self._fields and self.mailing_id:
            return
        policy = self.env["steg.mail.document.link"]._policy(native.model)
        if not policy or not policy.import_chatter_sent:
            return
        key_address = partner_key(self.email_from)
        if not key_address:
            return
        accounts = self.env["steg.mail.account"].sudo().search([
            ("active", "=", True), ("chatter_import_sent", "=", True)])
        matching = accounts.filtered(lambda a: partner_key(a.email) == key_address)
        # No ambiguous identity routing; never capture a copy into two mailboxes.
        if len(matching) != 1:
            return
        account = matching
        # Confirmed Odoo partner recipients. For direct email_to delivery the
        # state=sent is aggregate confirmation, not per-recipient delivery.
        recipients = []
        if success_pids:
            recipients += self.env["res.partner"].sudo().browse(list(success_pids)).exists().mapped("email")
        if self.email_to:
            recipients.append(self.email_to)
        addresses = []
        for _, address in getaddresses([x for x in recipients if x]):
            try:
                addresses += outgoing.addresses(address)
            except outgoing.ComposeError:
                continue
        addresses = list(dict.fromkeys(addresses))[:50]
        if not addresses:
            return
        files = []
        total = 0
        # Copy only static binary attachments associated with the actual Odoo
        # outgoing mail, within the same bounded limits as client composition.
        for attachment in self.attachment_ids[:10].with_context(bin_size=False):
            if attachment.type != "binary" or attachment.file_size + total > outgoing.MAX_ATTACHMENT_BYTES:
                continue
            encoded = attachment.datas
            if not encoded:
                continue
            if isinstance(encoded, bytes):
                encoded = encoded.decode("ascii")
            try:
                raw_attachment = base64.b64decode(encoded, validate=True)
            except ValueError:
                continue
            if len(raw_attachment) + total > outgoing.MAX_ATTACHMENT_BYTES:
                continue
            total += len(raw_attachment)
            files.append({"name": mime.safe_filename(attachment.name, "attachment.bin"), "data": encoded})
        content = str(native.body or "")
        # Native chatter outgoing copy is a representation, never an exact
        # transport MIME reconstruction. Keep safe formatting when it fits.
        try:
            safe_content = richtext.sanitize(content) if len(content) <= richtext.MAX_HTML else ""
        except ValueError:
            safe_content = ""
        data = {"to": ", ".join(addresses), "cc": "", "bcc": "", "subject": (self.subject or "")[:500].replace("\n", " ").replace("\r", " "),
                "body": mime.extract_text(mime.inert_html(content)), "body_html": safe_content, "attachments": files}
        # This is the native chatter communication as a local sent-history copy,
        # not a reconstruction of notification wrappers or per-recipient SMTP MIME.
        raw, _sender, _recipients = outgoing.build(account.email, data, message_id=native.message_id or None)
        if len(raw) > 8 * 1024 * 1024:
            return
        Capture = self.env["steg.mail.chatter.capture"].sudo()
        key = "odoo-mail:%s" % self.id
        if not Capture.search_count([("key", "=", key)]):
            Capture.create({"key": key, "account_id": account.id, "policy_id": policy.id,
                            "target_id": native.res_id, "target_model": native.model, "sender_key": key_address,
                            "raw": base64.b64encode(raw)})


class ChatterCapture(models.Model):
    _name = "steg.mail.chatter.capture"
    _description = "Private queue of confirmed native chatter emails"
    _order = "id"
    _sql_constraints = [("key_unique", "unique(key)", "This Odoo email is already captured.")]

    key = fields.Char(required=True, index=True)
    account_id = fields.Many2one("steg.mail.account", required=True, ondelete="cascade")
    policy_id = fields.Many2one("steg.mail.document.policy", required=True, ondelete="restrict")
    target_id = fields.Integer(required=True)
    target_model = fields.Char(required=True)
    sender_key = fields.Char(required=True)
    raw = fields.Binary(attachment=False)
    state = fields.Selection([("pending", "Pending"), ("done", "Done"), ("skipped", "Skipped"), ("error", "Error")],
                             default="pending", required=True, index=True)

    @api.model
    def _cron_capture(self):
        for row in self.sudo().search([("state", "=", "pending")], limit=20):
            account, policy = row.account_id, row.policy_id
            if (not account.active or not account.chatter_import_sent or not policy.active or not policy.import_chatter_sent
                    or policy.model_id.model != row.target_model or partner_key(account.email) != row.sender_key):
                row.write({"state": "skipped", "raw": False})
                continue
            if not account._lock():
                continue
            try:
                with self.env.cr.savepoint():
                    raw = base64.b64decode(row.with_context(bin_size=False).raw)
                    message = self.env["steg.mail.message"]._index_outgoing(account, raw, "chatter", row.key)
                    Link = self.env["steg.mail.document.link"].sudo()
                    if row.target_model in self.env and self.env[row.target_model].sudo().browse(row.target_id).exists() and not Link.search_count([("policy_id", "=", policy.id), ("target_id", "=", row.target_id),
                                              ("message_id", "=", message.id)]):
                        Link.create({"policy_id": policy.id, "target_id": row.target_id, "message_id": message.id,
                                     "account_id": account.id})
                    row.write({"state": "done", "raw": False})
            except Exception:
                _logger.exception("Could not index chatter email capture %s", row.id)
                row.state = "error"
