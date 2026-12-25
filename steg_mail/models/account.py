from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from ..services import credentials, imap_readonly as transport

ADMIN = "steg_mail.group_steg_mail_admin"
LOCK_NS = 193827


class MailAccount(models.Model):
    _name = "steg.mail.account"
    _description = "Mail account"
    _order = "name, id"

    name = fields.Char(required=True)
    email = fields.Char(required=True)
    active = fields.Boolean(default=True)
    imap_host = fields.Char(required=True, groups=ADMIN)
    imap_port = fields.Integer(default=993, required=True, groups=ADMIN)
    imap_security = fields.Selection([("ssl", "Implicit TLS"), ("starttls", "STARTTLS")],
                                    default="ssl", required=True, groups=ADMIN)
    imap_login = fields.Char(required=True, groups=ADMIN)
    imap_secret_env = fields.Char(groups=ADMIN, copy=False, string="Legacy IMAP secret variable",
        help="Optional legacy environment variable beginning with STEG_MAIL_SECRET_. Enter a password to use encrypted database storage instead.")
    imap_password = fields.Char(string="IMAP password", groups=ADMIN, compute="_compute_password_input",
        inverse="_inverse_password_input", store=False, copy=False, exportable=False, trim=False,
        help="Enter a new password to save it encrypted. Leave empty to keep the current credential.")
    imap_password_configured = fields.Boolean(string="Encrypted IMAP password stored", groups=ADMIN,
        compute="_compute_password_configured", compute_sudo=True)
    access_ids = fields.One2many("steg.mail.account.access", "account_id", string="Authorized users", groups=ADMIN)
    folder_ids = fields.One2many("steg.mail.folder", "account_id", string="Folders")
    sync_enabled = fields.Boolean(default=False, groups=ADMIN)
    sync_since = fields.Date(required=True, default=lambda self: fields.Date.today() - timedelta(days=90), groups=ADMIN)
    sync_interval = fields.Integer(default=5, required=True, groups=ADMIN, string="Sync interval (minutes)")
    headers_per_folder = fields.Integer(default=100, required=True, groups=ADMIN)
    folders_per_sync = fields.Integer(default=3, required=True, groups=ADMIN)
    index_attachment_metadata = fields.Boolean(default=True, groups=ADMIN,
        help="Index small IMAP BODYSTRUCTURE batches without downloading file contents.")
    sync_failures = fields.Integer(readonly=True, groups=ADMIN)
    cache_days = fields.Integer(default=30, required=True, groups=ADMIN, string="Preview cache (days)")
    max_preview_mb = fields.Integer(default=5, required=True, groups=ADMIN, string="Maximum message download (MB)")
    last_sync = fields.Datetime(readonly=True)
    next_sync = fields.Datetime(readonly=True, index=True, groups=ADMIN)
    sync_status = fields.Selection([("new", "Not synchronized"), ("ok", "OK"), ("partial", "Partial"), ("error", "Error")],
                                  default="new", readonly=True)
    last_error = fields.Char(readonly=True, groups=ADMIN)
    log_ids = fields.One2many("steg.mail.sync.log", "account_id", groups=ADMIN)

    @api.constrains("imap_host", "imap_port", "imap_secret_env", "sync_interval", "headers_per_folder",
                    "folders_per_sync", "cache_days", "max_preview_mb")
    def _check_config(self):
        for rec in self:
            if not rec.imap_host or any(c.isspace() for c in rec.imap_host) or "://" in rec.imap_host:
                raise ValidationError(_("Enter an IMAP hostname, not a URL."))
            if not 1 <= rec.imap_port <= 65535:
                raise ValidationError(_("Invalid IMAP port."))
            if rec.imap_secret_env and not transport.SECRET_RE.fullmatch(rec.imap_secret_env):
                raise ValidationError(_("Enter a secret variable beginning with STEG_MAIL_SECRET_."))
            if not (1 <= rec.sync_interval <= 1440 and 1 <= rec.headers_per_folder <= 500
                    and 1 <= rec.folders_per_sync <= 10 and 1 <= rec.cache_days <= 365
                    and 1 <= rec.max_preview_mb <= 20):
                raise ValidationError(_("Synchronization or cache limits are outside the allowed range."))

    @api.model
    def _credential_protocols(self):
        return ("imap",)

    def _compute_password_input(self):
        # Write-only form input: even a mailbox administrator reads False.
        for rec in self:
            for protocol in self._credential_protocols():
                rec[protocol + "_password"] = False

    def _inverse_password_input(self):
        # create/write consume the input before calling the ORM. No persistence
        # and no inverse of a decrypted value.
        pass

    def _compute_password_configured(self):
        account_ids = [rec._origin.id for rec in self if rec._origin.id]
        rows = self.env["steg.mail.account.credential"].sudo().search([
            ("account_id", "in", account_ids)])
        configured = {(row.account_id.id, row.protocol) for row in rows}
        for rec in self:
            for protocol in self._credential_protocols():
                rec[protocol + "_password_configured"] = (rec._origin.id, protocol) in configured

    def _credential(self, protocol):
        self.ensure_one()
        return self.env["steg.mail.account.credential"].sudo().search([
            ("account_id", "=", self.id), ("protocol", "=", protocol)], limit=1)

    def _credential_binding(self, protocol):
        self.ensure_one()
        return [self.id, protocol, self[protocol + "_host"], self[protocol + "_port"],
                self[protocol + "_security"], self[protocol + "_login"]]

    def _prepare_credentials(self, vals):
        vals = dict(vals)
        changes = {}
        for protocol in self._credential_protocols():
            password_key = protocol + "_password"
            env_key = protocol + "_secret_env"
            password = vals.pop(password_key, False)
            if password is not False and password is not None and password != "":
                if not isinstance(password, str):
                    raise ValidationError(_("Enter a valid mailbox password."))
                changes[protocol] = password
                # A password entered in Odoo explicitly replaces the legacy mode.
                vals[env_key] = False
            elif vals.get(env_key):
                # An explicit legacy variable replaces the encrypted credential.
                changes[protocol] = None
        if changes and not (self.env.su or self.env.user.has_group(ADMIN)):
            raise AccessError(_("Only mail administrators can change credentials."))
        return vals, changes

    def _apply_credentials(self, changes):
        for rec in self:
            for protocol, password in changes.items():
                row = rec._credential(protocol)
                if password is None:
                    row.unlink()
                    continue
                try:
                    token = credentials.encrypt_password(password, rec._credential_binding(protocol))
                except credentials.CredentialError as exc:
                    raise ValidationError(str(exc)) from None
                if row:
                    row.write({"ciphertext": token})
                else:
                    row.create({"account_id": rec.id, "protocol": protocol, "ciphertext": token})
        if changes:
            self.invalidate_recordset([p + "_password_configured" for p in changes])

    def _validate_credentials(self):
        for rec in self:
            for protocol in self._credential_protocols():
                if protocol == "smtp" and not rec.smtp_enabled:
                    continue
                if not rec[protocol + "_secret_env"] and not rec._credential(protocol):
                    raise ValidationError(_("Configure a password or legacy secret variable for %s.", protocol.upper()))

    def _check_credential_endpoint_updates(self, vals, changes):
        # Do not let a stored password be sent to a different remote endpoint.
        # A new password (or explicit legacy variable) is required for a change.
        for rec in self:
            for protocol in self._credential_protocols():
                keys = [protocol + "_" + suffix for suffix in ("host", "port", "security", "login")]
                if (protocol not in changes and any(key in vals and vals[key] != rec[key] for key in keys)
                        and rec._credential(protocol)):
                    raise ValidationError(_("Enter a new %s password before changing its connection settings.", protocol.upper()))

    @api.model_create_multi
    def create(self, vals_list):
        self.check_access("create")
        prepared = [self._prepare_credentials(vals) for vals in vals_list]
        with self.env.cr.savepoint():
            records = super().create([vals for vals, _changes in prepared])
            for rec, (_vals, changes) in zip(records, prepared):
                rec._apply_credentials(changes)
            records._validate_credentials()
        return records

    def write(self, vals):
        self.check_access("write")
        vals, changes = self._prepare_credentials(vals)
        self._check_credential_endpoint_updates(vals, changes)
        if {"imap_host", "imap_login"} & set(vals) and not self.env.su:
            for rec in self:
                changed = any(key in vals and vals[key] != rec[key] for key in ("imap_host", "imap_login"))
                if changed and self.env["steg.mail.message"].sudo().search_count([("account_id", "=", rec.id)]):
                    raise UserError(_("Use a new account when changing the remote mailbox of an indexed account."))
        # Only run credential checks on configuration changes, not on sync logs.
        relevant = {"smtp_enabled", "sync_enabled"} | {p + "_secret_env" for p in self._credential_protocols()}
        if not changes and not relevant.intersection(vals):
            return super().write(vals)
        with self.env.cr.savepoint():
            result = super().write(vals)
            self._apply_credentials(changes)
            self._validate_credentials()
        return result

    def unlink(self):
        self.check_access("unlink")
        if self.env["steg.mail.message"].sudo().search_count([("account_id", "in", self.ids)]):
            raise UserError(_("Archive an indexed account instead of deleting it."))
        return super().unlink()

    def _assert_admin(self):
        self.ensure_one()
        self.check_access("read")
        if not self.env.user.has_group(ADMIN):
            raise AccessError(_("Only mail administrators can do this."))

    def _mail_password(self, protocol):
        self.ensure_one()
        # Decryption happens only inside authorized server-side mail operations.
        if not self.env.su or protocol not in self._credential_protocols():
            raise AccessError(_("Mail credentials are private."))
        transport.assert_allowed_db(self.env.cr.dbname)
        row = self._credential(protocol)
        if row:
            try:
                return credentials.decrypt_password(row.ciphertext, self._credential_binding(protocol))
            except credentials.CredentialError as exc:
                # Never fall back to a legacy password when decryption fails.
                raise transport.MailError(str(exc)) from None
        return transport.get_secret(self.env.cr.dbname, self[protocol + "_secret_env"])

    def _connection(self):
        self.ensure_one()
        if not self.active:
            raise transport.MailError("This account is archived.")
        return transport.connect(self.env.cr.dbname, self.imap_host, self.imap_port,
                                 self.imap_security, self.imap_login, password=self._mail_password("imap"))

    def _lock(self):
        self.ensure_one()
        self.env.cr.execute("SELECT pg_try_advisory_xact_lock(%s, %s)", (LOCK_NS, self.id))
        return self.env.cr.fetchone()[0]

    def _notification(self, message, warning=False):
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"title": _("Mail"), "message": message,
                           "type": "warning" if warning else "success", "sticky": warning,
                           "next": {"type": "ir.actions.client", "tag": "reload"}}}

    def action_test_connection(self):
        self._assert_admin()
        try:
            with self.sudo()._connection() as session:
                count = len(session.folders())
        except transport.MailError as exc:
            raise UserError(str(exc)) from None
        return self._notification(_("Connection successful. Folders found: %s", count))

    def action_discover_folders(self):
        self._assert_admin()
        account = self.sudo()
        if not account._lock():
            raise UserError(_("This account is being synchronized. Try again later."))
        try:
            with account._connection() as session:
                account._discover(session)
        except transport.MailError as exc:
            raise UserError(str(exc)) from None
        return self._notification(_("Folders discovered."))

    def action_sync_now(self):
        self._assert_admin()
        if not self.sync_enabled:
            raise UserError(_("Enable synchronization on this account first."))
        result = self.sudo()._sync_account()
        return self._notification(result, self.sync_status in ("error", "partial"))

    def _discover(self, session, discovered=None):
        self.ensure_one()
        Folder = self.env["steg.mail.folder"].sudo()
        discovered = session.folders() if discovered is None else discovered
        if not any(item["is_inbox"] for item in discovered):
            raise transport.MailError("IMAP LIST did not return INBOX; discovery cancelled.")
        existing = {folder.wire_key: folder for folder in Folder.search([("account_id", "=", self.id)])}
        seen = set()
        for item in discovered:
            key = item["wire_key"]
            if key in seen:
                continue
            seen.add(key)
            vals = dict(item, present=True)
            folder = existing.get(key)
            if folder:
                changes = {key: value for key, value in vals.items() if folder[key] != value}
                if not folder.present:
                    changes["last_reconcile"] = False
                if changes:
                    folder.write(changes)
            else:
                Folder.create(dict(vals, account_id=self.id,
                    sync_enabled=bool(item["selectable"] and (item["is_inbox"] or item["is_sent"]))))
        missing = Folder.browse([folder.id for key, folder in existing.items()
                                 if key not in seen and folder.present])
        if missing:
            missing.write({"present": False})
            self.env["steg.mail.message.location"].sudo().search([
                ("folder_id", "in", missing.ids), ("remote_present", "=", True)]).write({"remote_present": False})

    def _sync_account(self, locked=False):
        self.ensure_one()
        if not self.active or not self.sync_enabled:
            return _("Synchronization disabled.")
        if not locked and not self._lock():
            return _("Synchronization already running.")
        started = fields.Datetime.now()
        new_total, processed, errors = 0, 0, []
        try:
            with self._connection() as session:
                self._discover(session)
                Folder = self.env["steg.mail.folder"].sudo()
                domain = [("account_id", "=", self.id), ("present", "=", True),
                          ("selectable", "=", True), ("sync_enabled", "=", True)]
                # Round-robin, with never attempted/prioritized folders first.
                folders = Folder.search(domain + [("last_attempt", "=", False)], order="id",
                                        limit=self.folders_per_sync)
                if len(folders) < self.folders_per_sync:
                    folders |= Folder.search(domain + [("last_attempt", "!=", False)],
                                             order="last_attempt, id", limit=self.folders_per_sync - len(folders))
                for folder in folders:
                    folder.last_attempt = fields.Datetime.now()
                    try:
                        with self.env.cr.savepoint():
                            count = folder._sync_folder(session, self.sync_since, self.headers_per_folder)
                            new_total += count
                            processed += 1
                            if folder.retry_count:
                                errors.append(_("Some message headers await retry."))
                    except transport.MailError as exc:
                        folder.last_error = str(exc)
                        errors.append(str(exc))
        except transport.MailError as exc:
            errors.append(str(exc))
        # Never store raw provider exceptions or message contents in logs.
        result = "error" if errors and not processed else "partial" if errors else "ok"
        failures = min(self.sync_failures + 1, 8) if result == "error" else 0
        delay = min(max(self.sync_interval, 60), self.sync_interval * (2 ** failures)) if failures else self.sync_interval
        self.write({"last_sync": started, "sync_failures": failures,
                    "next_sync": fields.Datetime.now() + timedelta(minutes=delay),
                    "sync_status": result, "last_error": errors[0] if errors else False})
        self.env["steg.mail.sync.log"].sudo().create({
            "account_id": self.id, "started": started, "status": result,
            "folders_processed": processed, "messages_indexed": new_total,
            "diagnostic": errors[0] if errors else False,
        })
        return _("Folders processed: %(folders)s. New messages: %(messages)s. Status: %(status)s",
                 folders=processed, messages=new_total, status=result)

    @api.model
    def _cron_sync(self):
        now = fields.Datetime.now()
        # A clone cannot contact remote accounts unless the environment explicitly authorizes its DB.
        import os
        if os.environ.get("STEG_MAIL_ALLOWED_DB") != self.env.cr.dbname:
            return
        common = [("active", "=", True), ("sync_enabled", "=", True)]
        candidates = self.sudo().search(common + [("next_sync", "=", False)], order="id", limit=8)
        if len(candidates) < 8:
            candidates |= self.sudo().search(common + [("next_sync", "<=", now)],
                                             order="next_sync, id", limit=8 - len(candidates))
        for account in candidates:
            if account._lock():
                account._sync_account(locked=True)
                break

    @api.model
    def _cron_purge_cache(self):
        for account in self.sudo().with_context(active_test=False).search([]):
            cutoff = fields.Datetime.now() - timedelta(days=account.cache_days)
            messages = self.env["steg.mail.message"].sudo().search([
                ("account_id", "=", account.id), ("preview_cached_at", "<", cutoff)] + self.env["steg.mail.message"]._cache_expiry_domain(), limit=1000)
            messages.write({"preview_text": False, "preview_html": False, "preview_complete": False, "preview_cached_at": False})
        self.env["steg.mail.sync.log"].sudo().search([
            ("started", "<", fields.Datetime.now() - timedelta(days=90))], limit=1000).unlink()


class MailAccess(models.Model):
    _name = "steg.mail.account.access"
    _description = "Mail account access"
    _sql_constraints = [("account_user_unique", "unique(account_id, user_id)", "A user can only be listed once per account.")]

    account_id = fields.Many2one("steg.mail.account", required=True, ondelete="cascade", index=True)
    user_id = fields.Many2one("res.users", required=True, ondelete="cascade", domain=[("share", "=", False)])
    role = fields.Selection([("reader", "Reader"), ("editor", "Editor"), ("manager", "Manager")],
                            default="reader", required=True)

    @api.constrains("user_id")
    def _check_internal(self):
        for rec in self:
            if rec.user_id.share:
                raise ValidationError(_("Only internal users may access a mailbox."))


class SyncLog(models.Model):
    _name = "steg.mail.sync.log"
    _description = "Mail synchronization log"
    _order = "started desc, id desc"

    account_id = fields.Many2one("steg.mail.account", required=True, ondelete="cascade", index=True)
    started = fields.Datetime(required=True)
    status = fields.Selection([("ok", "OK"), ("partial", "Partial"), ("error", "Error")], required=True)
    folders_processed = fields.Integer()
    messages_indexed = fields.Integer()
    diagnostic = fields.Char()
