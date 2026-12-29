"""Private per-user drafts and durable SMTP outbox. No direct user CRUD ACL."""
import base64
import os
import uuid
import logging
from datetime import datetime, timezone, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.steg_mail.services import imap_readonly as transport, mime
from ..services import outgoing, imap_write

_logger = logging.getLogger(__name__)


class Outbox(models.Model):
    _name = "steg.mail.outbox"
    _description = "Private mail draft and delivery record"
    _order = "write_date desc, id desc"

    account_id = fields.Many2one("steg.mail.account", required=True, index=True, ondelete="restrict")
    owner_id = fields.Many2one("res.users", required=True, index=True, ondelete="restrict")
    token = fields.Char(required=True, index=True)
    # A list of 100 drafts must not read hundreds of MB of embedded files.
    data = fields.Json(required=True, prefetch=False)
    subject = fields.Char(copy=False)
    mode = fields.Selection([("new", "New"), ("reply", "Reply"), ("reply_all", "Reply all"), ("forward", "Forward")], required=True)
    source_id = fields.Many2one("steg.mail.message", ondelete="set null")
    document_model = fields.Char()
    document_id = fields.Integer()
    state = fields.Selection([
        ("draft", "Draft"), ("queued", "Queued"), ("sending", "Sending / check if interrupted"),
        ("sent", "Sent"), ("partial", "Partially accepted"), ("failed", "Failed"),
        ("uncertain", "Delivery uncertain"), ("cancelled", "Cancelled"),
    ], default="draft", required=True, index=True)
    scheduled_at = fields.Datetime(index=True, copy=False)
    defer_until = fields.Datetime(index=True, copy=False)
    revision = fields.Integer(default=0, copy=False)
    raw = fields.Binary(attachment=False, prefetch=False)
    envelope_from = fields.Char()
    envelope_to = fields.Json()
    sent_message_id = fields.Many2one("steg.mail.message", ondelete="set null")
    diagnostic = fields.Char()
    history_status = fields.Char()
    _sql_constraints = [("owner_token_unique", "unique(owner_id, token)", "Draft token already exists.")]

    def init(self):
        super().init()
        self.env.cr.execute("""CREATE INDEX IF NOT EXISTS steg_mail_outbox_due_idx
            ON steg_mail_outbox ((COALESCE(scheduled_at, create_date)), id) WHERE state='queued'""")
        self.env.cr.execute("""CREATE INDEX IF NOT EXISTS steg_mail_outbox_owner_date_idx
            ON steg_mail_outbox (owner_id, write_date DESC, id DESC)""")

    @api.model
    def _account(self, account_id):
        if type(account_id) is not int or account_id <= 0:
            raise AccessError(_("Invalid mailbox."))
        account = self.env["steg.mail.message"]._client_editable_accounts().filtered(lambda a: a.id == account_id)
        if not account or not account.sudo().smtp_enabled:
            raise AccessError(_("Sending is not enabled for this mailbox or user."))
        return account

    @api.model
    def _owned(self, draft_id):
        if type(draft_id) is not int or draft_id <= 0:
            raise AccessError(_("Draft unavailable."))
        record = self.sudo().search([("id", "=", draft_id), ("owner_id", "=", self.env.uid)], limit=1)
        if not record:
            raise AccessError(_("Draft unavailable."))
        self._account(record.account_id.id)
        return record

    @api.model
    def _target(self, account, model, rid):
        if not model and not rid:
            return False
        if not account.sudo().chatter_publish_sent:
            raise AccessError(_("Native chatter publication is disabled for this mailbox."))
        policy, doc = self.env["steg.mail.document.link"]._document(model, rid, editing=True)
        if not policy.publish_client_sent:
            raise AccessError(_("Native publication is disabled for this document type."))
        return policy, doc

    @api.model
    def _schedule_utc(self, value):
        if value in (None, False, ""):
            return False
        if not isinstance(value, str) or len(value) != 16:
            raise UserError(_("Invalid local date and time."))
        try:
            local = datetime.strptime(value, "%Y-%m-%dT%H:%M")
            tz = pytz.timezone(self.env.user.tz or "UTC")
            utc = tz.localize(local, is_dst=None).astimezone(pytz.UTC).replace(tzinfo=None)
        except (ValueError, pytz.UnknownTimeZoneError, pytz.AmbiguousTimeError, pytz.NonExistentTimeError):
            raise UserError(_("Invalid or ambiguous local time. Choose another time.")) from None
        if utc <= fields.Datetime.now():
            raise UserError(_("Choose a future scheduled time."))
        return utc

    @api.model
    def _schedule_local(self, value):
        if not value:
            return ""
        tz = pytz.timezone(self.env.user.tz or "UTC")
        return pytz.UTC.localize(value).astimezone(tz).strftime("%Y-%m-%dT%H:%M")

    def _verify_inline_images(self, values):
        from io import BytesIO
        from PIL import Image
        formats = {"image/png":"PNG", "image/jpeg":"JPEG", "image/gif":"GIF", "image/webp":"WEBP"}
        for item in values["attachments"]:
            if not item.get("cid"):
                continue
            try:
                raw = base64.b64decode(item["data"], validate=True)
                with Image.open(BytesIO(raw)) as image:
                    if image.format != formats[item["mimetype"]] or image.width * image.height > 10000000 or max(image.width,image.height)>6000:
                        raise ValueError
                    image.verify()
            except (OSError, ValueError, SyntaxError, RuntimeError, Image.DecompressionBombError):
                raise outgoing.ComposeError("Invalid or oversized inline image.") from None

    @api.model
    def draft_save(self, account_id, token, data, mode="new", source_id=False, target=None, queue=False,
                   scheduled_at=False, expected_revision=False):
        account = self._account(account_id)
        if not isinstance(token, str):
            raise UserError(_("Invalid draft token."))
        try:
            if str(uuid.UUID(token)) != token:
                raise ValueError
        except ValueError:
            raise UserError(_("Invalid draft token.")) from None
        if mode not in ("new", "reply", "reply_all", "forward") or type(queue) is not bool:
            raise UserError(_("Invalid compose operation."))
        source = self.env["steg.mail.message"].browse()
        if mode != "new":
            source = self.env["steg.mail.message"]._client_record(source_id)
            if source.account_id != account:
                raise AccessError(_("Replies and forwards must use the source mailbox."))
        elif source_id:
            raise UserError(_("Invalid source."))
        if target is not None and not isinstance(target, dict):
            raise UserError(_("Invalid chatter target."))
        model = (target or {}).get("model") or False
        rid = (target or {}).get("id") or 0
        self._target(account, model, rid)
        if queue and os.environ.get("STEG_MAIL_ALLOWED_DB") != self.env.cr.dbname:
            raise UserError(_("Sending is disabled in this database."))
        if scheduled_at and not queue:
            raise UserError(_("A scheduled time requires queueing the email."))
        schedule = self._schedule_utc(scheduled_at)
        try:
            values = outgoing.normalized(data, require_recipient=queue, max_attachment_bytes=account.sudo().smtp_attachment_limit_mb * 1024 * 1024)
            self._verify_inline_images(values)
        except outgoing.ComposeError as exc:
            raise UserError(str(exc)) from None
        # Serialize duplicate clicks and client retries by token/account.
        if not account.sudo()._lock():
            raise UserError(_("Mailbox busy. Try again."))
        record = self.sudo().search([("owner_id", "=", self.env.uid), ("token", "=", token)], limit=1)
        if record and record.account_id.id != account_id:
            raise UserError(_("This draft belongs to another mailbox."))
        if record:
            # Race with the SMTP claimant: serialize the state check and never
            # overwrite a claimed or due message, even if a dialog is still open.
            self.env.cr.execute("SELECT id FROM steg_mail_outbox WHERE id = %s FOR UPDATE", (record.id,))
            record.invalidate_recordset(["state", "scheduled_at", "revision"])
            if expected_revision is not False and (type(expected_revision) is not int or expected_revision != record.revision):
                raise UserError(_("This draft changed. Reopen it from the outbox."))
            editable_scheduled = (record.state == "queued" and record.scheduled_at
                                  and record.scheduled_at > fields.Datetime.now() and expected_revision is not False)
            if record.state != "draft" and not editable_scheduled:
                if expected_revision is not False:
                    raise UserError(_("This email is already due or claimed and cannot be changed."))
                return {"id": record.id, "state": record.state, "revision": record.revision}
        elif expected_revision is not False:
            raise UserError(_("Draft unavailable."))
        vals = {"account_id": account.id, "owner_id": self.env.uid, "token": token,
                "mode": mode, "source_id": source.id or False, "data": values, "subject": values["subject"],
                "document_model": model, "document_id": rid, "state": "draft", "scheduled_at": False, "defer_until": False,
                "raw": False, "envelope_from": False, "envelope_to": False, "revision": (record.revision + 1 if record else 1)}
        if queue:
            refs, reply = [], None
            if mode in ("reply", "reply_all"):
                refs = mime.thread_tokens(source.references_header, source.in_reply_to, source.message_id_header)
                reply = (mime.thread_tokens(source.message_id_header) or [None])[0]
            try:
                raw, sender, recipients = outgoing._build_normalized(account.email, values, references=refs, in_reply_to=reply,
                                                           send_date=schedule.replace(tzinfo=timezone.utc) if schedule else None)
                if len(raw) > 30 * 1024 * 1024:
                    raise outgoing.ComposeError("Encoded mail exceeds 30 MB.")
            except outgoing.ComposeError as exc:
                raise UserError(str(exc)) from None
            vals.update(state="queued", scheduled_at=schedule, defer_until=fields.Datetime.now()+timedelta(seconds=account.sudo().smtp_undo_seconds) if not schedule else False, raw=base64.b64encode(raw), envelope_from=sender, envelope_to=recipients)
        if record:
            record.write(vals)
        else:
            record = self.sudo().create(vals)
        return {"id": record.id, "state": record.state, "revision": record.revision}

    @api.model
    def draft_list(self):
        accounts = self.env["steg.mail.message"]._client_editable_accounts()
        records = self.sudo().search([("owner_id", "=", self.env.uid), ("account_id", "in", accounts.ids)], limit=100)
        records.fetch(["account_id", "subject", "state", "scheduled_at", "diagnostic", "history_status", "sent_message_id"])
        return [{"id": r.id, "account": r.account_id.name, "subject": r.subject or _("(No subject)"),
                 "state": "scheduled" if r.state == "queued" and r.scheduled_at and r.scheduled_at > fields.Datetime.now() else r.state,
                 "scheduled_at": self._schedule_local(r.scheduled_at), "diagnostic": r.diagnostic or "", "history": r.history_status or "",
                 "message_id": r.sent_message_id.id or False} for r in records]

    @api.model
    def draft_read(self, draft_id):
        row = self._owned(draft_id)
        if row.state != "draft" and not (row.state == "queued" and row.scheduled_at and row.scheduled_at > fields.Datetime.now()):
            raise UserError(_("Only drafts and future scheduled emails can be edited."))
        if row.source_id:
            self.env["steg.mail.message"]._client_record(row.source_id.id)
        target = self._target(row.account_id, row.document_model, row.document_id)
        return {"account_id": row.account_id.id, "token": row.token, "data": row.data, "mode": row.mode,
                "source_id": row.source_id.id or False, "scheduled_at": self._schedule_local(row.scheduled_at),
                "revision": row.revision,
                "target": {"model": target[1]._name, "id": target[1].id,
                           "name": target[1].display_name} if target else False}

    @api.model
    def draft_cancel(self, draft_id):
        row = self._owned(draft_id)
        self.env.cr.execute("SELECT id FROM steg_mail_outbox WHERE id = %s FOR UPDATE", (row.id,))
        row.invalidate_recordset(["state", "scheduled_at", "revision"])
        if row.state not in ("draft", "queued"):
            raise UserError(_("Only drafts and queued mail can be cancelled."))
        row.write({"state": "cancelled", "revision": row.revision + 1})
        return True

    @api.model
    def draft_undo(self, draft_id):
        row = self._owned(draft_id)
        self.env.cr.execute("SELECT id FROM steg_mail_outbox WHERE id=%s FOR UPDATE", (row.id,))
        row.invalidate_recordset(["state", "scheduled_at", "revision", "defer_until"])
        if row.state != "queued" or row.scheduled_at or not row.defer_until or row.defer_until <= fields.Datetime.now():
            raise UserError(_("The undo window has expired or sending has started."))
        row.write({"state":"draft", "defer_until":False, "raw":False, "envelope_from":False, "envelope_to":False,
                   "revision":row.revision+1})
        return row.id

    @api.model
    def _cron_send(self):
        # Commit the claim BEFORE SMTP. If the worker crashes or delivery becomes
        # ambiguous, the item remains 'sending'/'uncertain' and is NEVER retried.
        if os.environ.get("STEG_MAIL_ALLOWED_DB") != self.env.cr.dbname:
            return
        self.env.cr.execute("""SELECT id FROM steg_mail_outbox
            WHERE state='queued' AND (scheduled_at IS NULL OR scheduled_at <= (now() AT TIME ZONE 'UTC'))
              AND (defer_until IS NULL OR defer_until <= (now() AT TIME ZONE 'UTC'))
            ORDER BY COALESCE(scheduled_at, create_date), id FOR UPDATE SKIP LOCKED LIMIT 1""")
        item = self.env.cr.fetchone()
        if not item:
            return
        row = self.sudo().browse(item[0])
        row.write({"state": "sending"})
        self.env.cr.commit()
        try:
            row.invalidate_recordset()
            account = row.account_id
            if not account._lock():
                # No SMTP attempted. Defer briefly so another account can send.
                row.write({"state": "queued", "defer_until": fields.Datetime.now() + timedelta(minutes=2)})
                return
            caller = self.with_user(row.owner_id)
            caller._account(account.id)
            caller._target(account, row.document_model, row.document_id)
            if row.source_id:
                self.env["steg.mail.message"].with_user(row.owner_id)._client_record(row.source_id.id)
            password = account._mail_password("smtp")
            if outgoing.addresses(account.email, required=True) != [row.envelope_from]:
                raise UserError(_("Mailbox sender changed after queueing."))
            raw = base64.b64decode(row.with_context(bin_size=False).raw, validate=True)
            recipients = row.envelope_to
            if not raw or not isinstance(recipients, list) or not recipients or not all(isinstance(a, str) for a in recipients):
                raise UserError(_("Invalid queued envelope."))
            if outgoing.addresses(", ".join(recipients), required=True) != recipients:
                raise UserError(_("Invalid queued envelope."))
        except (AccessError, UserError, transport.MailError, outgoing.ComposeError, ValueError, TypeError):
            row.write({"state": "failed", "diagnostic": _("Configuration, authorization or draft data changed. Nothing sent.")})
            return
        state, detail = outgoing.deliver(account.smtp_host, account.smtp_port, account.smtp_security,
                                         account.smtp_login, password, row.envelope_from, recipients, raw)
        row.write({"state": state, "diagnostic": detail or False, "defer_until": False})
        if state not in ("sent", "partial"):
            return
        try:
            with self.env.cr.savepoint():
                msg = self.env["steg.mail.message"]._index_outgoing(account, raw, "client", "client:" + row.token)
                row.sent_message_id = msg
        except Exception:
            # Delivery already happened; never convert it into a retryable failure.
            _logger.exception("STEG Mail post-send history failed for outbox %s", row.id)
            row.history_status = _("Delivered; local history or chatter publication failed. Review manually.")
        if row.sent_message_id and row.document_model:
            try:
                with self.env.cr.savepoint():
                    row._publish_native(row.sent_message_id)
            except Exception:
                _logger.exception("STEG Mail native publication failed for outbox %s", row.id)
                row.history_status = _("Delivered; native chatter publication failed. Review manually.")
        if account.smtp_sent_mode == "append":
            try:
                folder = account.smtp_sent_folder_id
                if not folder or not folder.present or not folder.selectable or folder.account_id != account:
                    raise transport.MailError("Sent folder unavailable.")
                with account._connection() as session:
                    imap_write.append_sent(session, folder.wire_key, raw)
            except transport.MailError:
                row.history_status = (row.history_status or "") + _(" Sent copy uncertain/unavailable; do not resend.")
        # Drop duplicated draft attachment and BCC data after success. The
        # canonical sent record keeps the exact MIME without BCC.
        if row.sent_message_id:
            row.data = {"subject": row.subject or ""}
            row.raw = False
            row.envelope_to = False
