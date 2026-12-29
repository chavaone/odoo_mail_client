"""Explicit manager-only, opt-in CREATE and RENAME, with stable local IDs."""
import base64

from odoo import _, api, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.steg_mail.services import imap_readonly as transport
from ..services import imap_write


class FolderClient(models.Model):
    _inherit = "steg.mail.message"

    @api.model
    def _client_manager_accounts(self):
        accounts, roles = self._client_accounts_with_roles()
        return accounts.filtered(lambda a: roles.get(a.id) == "manager")

    @api.model
    def mailbox_state(self):
        result = super().mailbox_state()
        managers = {a["id"] for a in result["accounts"] if a["role"] == "manager"}
        accounts = self.env["steg.mail.account"].sudo().browse([a["id"] for a in result["accounts"]])
        by_id = {a.id: a for a in accounts}
        for item in result["accounts"]:
            account = by_id[item["id"]]
            item["can_manage_folders"] = account.id in managers and account.imap_write_enabled and account.imap_folder_manage_enabled
            item["can_delete_folders"] = item["can_manage_folders"] and account.imap_folder_delete_enabled
            item["archive_id"] = account.imap_archive_folder_id.id or False
            item["trash_id"] = account.imap_trash_folder_id.id or False
            protected = account.smtp_sent_folder_id | account.imap_archive_folder_id | account.imap_trash_folder_id
            protected_ids = set(protected.ids)
            # Hide forbidden renames before the manager opens the dialog, also
            # when a protected special mailbox is a descendant of this folder.
            protected_names = set()
            for f in account.folder_ids.filtered(lambda f: f.present and (
                    f.is_inbox or f.is_sent or f.is_special or f.id in protected_ids)):
                protected_names.add(f.name)
                if f.delimiter:
                    parts = f.name.split(f.delimiter)
                    protected_names.update(f.delimiter.join(parts[:i]) for i in range(1, len(parts)))
            for folder in item["folders"]:
                folder["can_rename"] = item["can_manage_folders"] and folder["name"] not in protected_names
                folder["can_delete"] = item["can_delete_folders"] and folder["can_rename"] and folder["selectable"]
        return result

    @api.model
    def mailbox_folder_change(self, account_id, operation, name, folder_id=False):
        if type(account_id) is not int or account_id not in self._client_manager_accounts().ids:
            raise AccessError(_("Mailbox manager access is required."))
        account = self.env["steg.mail.account"].sudo().browse(account_id)
        if not account.imap_write_enabled or not account.imap_folder_manage_enabled:
            raise AccessError(_("Folder changes are disabled for this mailbox."))
        if operation not in ("create", "rename"):
            raise UserError(_("Unsupported folder operation."))
        if not isinstance(name, str) or not name.strip() or len(name) > 160 or name != name.strip():
            raise UserError(_("Enter a non-empty folder name of at most 160 characters."))
        try:
            segment = transport.encode_name(name)
        except (transport.MailError, UnicodeError) as exc:
            raise UserError(_("Unsupported IMAP folder name.")) from None
        if not account._lock():
            raise UserError(_("Mailbox busy. Try again."))
        Folder = self.env["steg.mail.folder"].sudo()
        attempted = False
        try:
            with account._connection() as session:
                before = session.folders()
                account._discover(session, before)
                all_local = Folder.search([("account_id", "=", account.id)])
                by_wire = {f.wire_key: f for f in all_local}
                visible = {x["wire_key"]: x for x in before}
                folder = Folder.browse()
                if folder_id is not False:
                    if type(folder_id) is not int:
                        raise UserError(_("Invalid folder."))
                    folder = all_local.filtered(lambda f: f.id == folder_id and f.present)
                    if not folder or folder.wire_key not in visible:
                        raise UserError(_("Folder is no longer available."))
                if operation == "rename" and not folder:
                    raise UserError(_("Select a folder to rename."))
                inbox = next((f for f in before if f["is_inbox"]), None)
                if not inbox:
                    raise UserError(_("INBOX is unavailable; folder changes cancelled."))
                delimiter = folder.delimiter if folder else inbox["delimiter"]
                if delimiter and (delimiter in name or delimiter.encode("utf-8") in segment):
                    raise UserError(_("Enter a single folder name, without the hierarchy separator."))
                if folder and not delimiter and operation == "create":
                    raise UserError(_("The provider does not support child folders."))
                separator = delimiter.encode("utf-8") if delimiter else b""
                old = base64.b64decode(folder.wire_key) if folder else b""
                parent = old.rsplit(separator, 1)[0] + separator if separator and separator in old else b""
                if operation == "create":
                    raw = (old + separator if folder else b"") + segment
                    mapping = {}
                else:
                    raw = parent + segment
                    mapping = {}
                    protected = account.smtp_sent_folder_id | account.imap_archive_folder_id | account.imap_trash_folder_id
                    for row in all_local.filtered("present"):
                        original = base64.b64decode(row.wire_key)
                        if original == old or (separator and original.startswith(old + separator)):
                            if row.is_inbox or row.is_sent or row.is_special or row in protected:
                                raise UserError(_("Special folders and their parents cannot be renamed."))
                            mapping[row.wire_key] = transport.wire_key(raw + original[len(old):])
                key = transport.wire_key(raw)
                if raw.upper() == b"INBOX" or key in by_wire or any(new in by_wire for new in mapping.values()):
                    raise UserError(_("The destination already exists in the index. Choose another name."))
                attempted = True
                if operation == "create":
                    imap_write.create_folder(session, key)
                else:
                    imap_write.rename_folder(session, folder.wire_key, key)
                after = {x["wire_key"]: x for x in session.folders()}
                if key not in after or any(new not in after or old_key in after for old_key, new in mapping.items()):
                    return {"ok": False, "message": _("Server result uncertain. Discover folders and verify before retrying.")}
                # Confirm hierarchy from LIST before changing stable identities.
                if operation == "rename":
                    for old_key, new_key in mapping.items():
                        by_wire[old_key].write(dict(after[new_key], present=True, last_reconcile=False))
                account._discover(session, list(after.values()))
                result = Folder.search([("account_id", "=", account.id), ("wire_key", "=", key)], limit=1)
                if operation == "create" and result.selectable:
                    result.sync_enabled = True
                return {"ok": True, "folder_id": result.id, "message": _("Folder updated.")}
        except transport.MailError as exc:
            if attempted:
                return {"ok": False, "message": _("Server result uncertain. Discover folders and verify before retrying.")}
            raise UserError(str(exc)) from None

    @api.model
    def mailbox_folder_delete_empty(self, account_id, folder_id, confirmation):
        if type(account_id) is not int or account_id not in self._client_manager_accounts().ids:
            raise AccessError(_("Mailbox manager access is required."))
        account = self.env["steg.mail.account"].sudo().browse(account_id)
        if not (account.imap_write_enabled and account.imap_folder_manage_enabled and account.imap_folder_delete_enabled):
            raise AccessError(_("Empty folder deletion is disabled."))
        folder = self._client_folder(folder_id, self._client_manager_accounts()).sudo()
        if folder.account_id != account or confirmation != folder.name:
            raise UserError(_("Enter the exact folder name to confirm deletion."))
        if not account._lock():
            raise UserError(_("Mailbox busy. Try again."))
        attempted = False
        try:
            with account._connection() as session:
                before = session.folders()
                account._discover(session, before)
                protected = account.smtp_sent_folder_id | account.imap_archive_folder_id | account.imap_trash_folder_id
                if not folder.present or not folder.selectable or folder.is_inbox or folder.is_sent or folder.is_special or folder in protected:
                    raise UserError(_("Special or unavailable folders cannot be deleted."))
                raw = base64.b64decode(folder.wire_key)
                sep = folder.delimiter.encode("utf-8") if folder.delimiter else None
                if sep and any(base64.b64decode(item["wire_key"]).startswith(raw+sep) for item in before):
                    raise UserError(_("Delete child folders first."))
                session.examine(folder.wire_key)
                # Search ALL includes deleted-flagged messages too. Never expunge.
                if session.search():
                    raise UserError(_("Folder is not empty on the server. No deletion performed."))
                # The IMAP protocol does not support a conditional DELETE:
                # external clients may change the mailbox after the check.
                attempted = True
                imap_write.delete_folder(session, folder.wire_key)
                after = session.folders()
                if any(item["wire_key"] == folder.wire_key for item in after):
                    return {"ok":False,"message":_("Result uncertain. Discover folders and verify on the server.")}
                account._discover(session, after)
                return {"ok":True,"message":_("Empty folder deleted.")}
        except transport.MailError as exc:
            if attempted:
                return {"ok":False,"message":_("Result uncertain. Discover folders and verify on the server.")}
            raise UserError(str(exc)) from None
