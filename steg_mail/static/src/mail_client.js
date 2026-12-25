/** @odoo-module **/

import { Component, markup, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";

import { AdvancedSearch } from "@steg_mail/advanced_search";

const MODEL = "steg.mail.message";

export class StegMailClient extends Component {
    static template = "steg_mail.MailClient";

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.searchDialog = useService("dialog");
        this.notification = useService("notification");
        this.state = useState({
            accounts: [], canConfigure: false, inboxUnread: 0,
            advanced: false, contactSearch: false, bulkMode: false, selectedRows: [],
            mode: "inbox", accountId: false, folderId: false, collapsed: {},
            input: "", query: "", grouped: true, offset: 0, pageSize: 30,
            rows: [], more: false, remote: false, limited: false, matched: 0,
            listBusy: false, detailBusy: false, selectedId: false, detail: null,
            listError: "", detailError: "", mobile: "list",
        });
        this.stateVersion = 0;
        this.listVersion = 0;
        this.previousGrouped = true;
        this.dateFormatter = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
        this.detailVersion = 0;
        onWillStart(async () => {
            await this.refresh();
            const initialAccount = this.props.action?.params?.account_id;
            if (Number.isInteger(initialAccount) && this.state.accounts.some(a => a.id === initialAccount)) {
                await this.choose("all", initialAccount);
            }
            const initialId = this.props.action?.params?.message_id;
            if (Number.isInteger(initialId) && initialId > 0) {
                await this.openMessage(initialId);
            }
        });
        onWillUnmount(() => {
            this.stateVersion++;
            this.listVersion++;
            this.detailVersion++;
        });
    }

    _error(error) {
        return error?.data?.message || error?.message || _t("Unexpected error. Please try again.");
    }

    async refresh() {
        const version = ++this.stateVersion;
        try {
            const info = await this.orm.call(MODEL, "mailbox_state", []);
            if (version !== this.stateVersion) return;
            this.state.accounts = info.accounts;
            this.state.canConfigure = info.can_configure;
            this.state.contactSearch = !!info.contact_search;
            this.state.inboxUnread = info.inbox_unread;
            const accounts = new Set(info.accounts.map(a => a.id));
            const folders = new Set(info.accounts.flatMap(a => a.folders.filter(f => f.selectable).map(f => f.id)));
            const unavailable = (this.state.accountId && !accounts.has(this.state.accountId))
                || (this.state.folderId && !folders.has(this.state.folderId))
                || (this.state.advanced && (
                    (this.state.advanced.accounts || []).some(id => !accounts.has(id))
                    || (this.state.advanced.folders || []).some(id => !folders.has(id))));
            if (this.state.detail && !accounts.has(this.state.detail.account_id)) this.clearDetail();
            if (unavailable) {
                this.state.advanced = false;
                this.state.mode = "inbox";
                this.state.accountId = this.state.folderId = false;
                this.state.offset = 0;
                this.state.query = this.state.input = "";
                this.state.remote = false;
                this.clearDetail();
                this.notification.add(_t("A selected mailbox or folder is no longer available. Showing Inbox."), {type: "warning"});
            }
            if (!this.canBulk && this.state.bulkMode) {
                this.state.bulkMode = false;
                this.state.grouped = this.previousGrouped;
            }
        } catch (error) {
            if (version !== this.stateVersion) return;
            // Do not display stale rows from an older in-flight response after
            // losing the account listing or permissions.
            this.listVersion++;
            this.state.listBusy = false;
            this.state.listError = this._error(error);
            this.state.accounts = [];
            this.state.canConfigure = false;
            this.state.inboxUnread = 0;
            this.state.rows = [];
            this.state.selectedRows = [];
            this.state.more = false;
            this.clearDetail();
            return;
        }
        // Reload the local index; remote mode is an explicit existing search.
        await this.loadList(this.state.remote);
    }

    clearDetail() {
        this.detailVersion++;
        this.state.selectedId = false;
        this.state.detail = null;
        this.state.detailError = "";
        this.state.detailBusy = false;
    }

    async choose(mode, accountId = false, folderId = false) {
        this.state.advanced = false;
        this.state.mode = mode;
        this.state.accountId = accountId;
        this.state.folderId = folderId;
        this.state.offset = 0;
        this.state.input = "";
        this.state.query = "";
        this.state.remote = false;
        this.state.mobile = "list";
        this.clearDetail();
        await this.loadList();
    }

    toggleAccount(id) {
        this.state.collapsed[id] = !this.state.collapsed[id];
    }

    async loadList(remote = false) {
        this.state.selectedRows = [];
        const version = ++this.listVersion;
        this.state.listBusy = true;
        this.state.listError = "";
        try {
            const result = remote
                ? await this.orm.call(MODEL, "mailbox_search_remote", [this.state.folderId, this.state.query])
                : await this.orm.call(MODEL, "mailbox_list", [
                    this.state.mode, this.state.accountId, this.state.folderId,
                    this.state.query, this.state.offset, this.state.grouped, this.state.advanced || null,
                ]);
            if (version !== this.listVersion) {
                return;
            }
            if (!remote && !result.rows.length && this.state.offset > 0) {
                // A large external deletion may invalidate this page. Return
                // to page one in a single fallback RPC, without stale rows.
                this.state.offset = 0;
                await this.loadList(false);
                return;
            }
            this.state.rows = result.rows;
            this.state.more = result.more;
            this.state.pageSize = result.page_size;
            this.state.remote = remote;
            this.state.limited = result.limited || false;
            this.state.matched = result.matched || 0;
        } catch (error) {
            if (version === this.listVersion) {
                this.state.rows = [];
                this.state.more = false;
                this.state.listError = this._error(error);
            }
        } finally {
            if (version === this.listVersion) {
                this.state.listBusy = false;
            }
        }
    }

    openAdvanced() {
        this.searchDialog.add(AdvancedSearch, {accounts:this.state.accounts, current:this.state.advanced || {
            accounts:this.state.accountId ? [this.state.accountId] : [], folders:this.state.folderId ? [this.state.folderId] : [],
            contact_id:false,
        }, contactSearch:this.state.contactSearch, onApply: filters => this.applyAdvanced(filters)});
    }

    async applyAdvanced(filters) {
        this.state.advanced = filters;
        this.state.mode = "advanced"; this.state.accountId = false; this.state.folderId = false;
        this.state.remote = false; this.state.offset = 0; this.state.input = ""; this.state.query = "";
        this.clearDetail();
        await this.loadList();
    }

    async searchLocal() {
        if (this.state.advanced) {
            this.state.advanced = false;
            this.state.mode = "all";
        }
        this.state.query = this.state.input.trim().slice(0, 200);
        this.state.offset = 0;
        this.state.remote = false;
        this.clearDetail();
        await this.loadList();
    }

    async searchRemote() {
        if (!this.state.folderId || this.state.input.trim().length < 2) {
            return;
        }
        this.state.query = this.state.input.trim().slice(0, 200);
        this.state.offset = 0;
        this.state.remote = true;
        this.clearDetail();
        await this.loadList(true);
    }

    async clearSearch() {
        this.state.input = "";
        await this.searchLocal();
    }

    get bulkSelectableRows() {
        const editable = new Set(this.state.accounts.filter(a => a.can_write_imap).map(a => a.id));
        return this.state.rows.filter(row => row.available && editable.has(row.account_id));
    }
    get canBulk() { return this.state.accounts.some(a => a.can_write_imap); }
    async toggleSelection() {
        if (this.state.bulkMode) {
            this.state.bulkMode = false;
            this.state.selectedRows = [];
            const restore = this.previousGrouped;
            this.state.grouped = restore;
            if (restore && !this.state.remote) {
                this.state.offset = 0; this.clearDetail(); await this.loadList();
            }
            return;
        }
        this.previousGrouped = this.state.grouped;
        this.state.bulkMode = true;
        this.state.grouped = false;
        // Remote search already returns individual messages. Preserve that
        // exact result set instead of silently switching to local search.
        if (!this.state.remote && this.previousGrouped) {
            this.state.offset = 0; this.clearDetail(); await this.loadList();
        }
    }
    selectRow(id, checked) {
        if (!this.bulkSelectableRows.some(row => row.id === id)) return;
        this.state.selectedRows = checked ? [...new Set([...this.state.selectedRows,id])].slice(0,100)
            : this.state.selectedRows.filter(x => x !== id);
    }
    selectPage() {
        const ids = this.bulkSelectableRows.map(r => r.id).slice(0,100);
        this.state.selectedRows = ids.length && ids.every(id => this.state.selectedRows.includes(id)) ? [] : ids;
    }

    async toggleThreads() {
        if (this.state.bulkMode) return;
        this.state.grouped = !this.state.grouped;
        this.state.remote = false;
        this.state.offset = 0;
        this.clearDetail();
        await this.loadList();
    }

    async changePage(direction) {
        if (this.state.listBusy || this.state.remote || (direction > 0 && !this.state.more)) {
            return;
        }
        this.state.offset = Math.max(0, this.state.offset + direction * this.state.pageSize);
        this.clearDetail();
        await this.loadList();
    }

    async openMessage(id, force = false) {
        const version = ++this.detailVersion;
        this.state.selectedId = id;
        this.state.detail = null;
        this.state.detailError = "";
        this.state.detailBusy = true;
        this.state.mobile = "detail";
        try {
            const result = await this.orm.call(MODEL, "mailbox_message", [id, force]);
            if (version !== this.detailVersion) {
                return;
            }
            this.state.detail = result;
            this.state.selectedId = result.id;
            // Exact-content reconciliation may have merged this location into an old record.
            if (result.id !== id && !this.state.remote) {
                await this.loadList();
            }
        } catch (error) {
            if (version === this.detailVersion) {
                this.state.detailError = this._error(error);
            }
        } finally {
            if (version === this.detailVersion) {
                this.state.detailBusy = false;
            }
        }
    }

    showFolders() {
        this.state.mobile = "folders";
    }

    showList() {
        this.state.mobile = "list";
    }

    openConfig() {
        return this.action.doAction("steg_mail.action_mail_accounts");
    }

    openNativeMessage() {
        if (this.state.detail) {
            return this.action.doAction({
                type: "ir.actions.act_window",
                res_model: MODEL,
                res_id: this.state.detail.id,
                views: [[false, "form"]],
                target: "current",
            });
        }
    }

    get pageNumber() {
        return Math.floor(this.state.offset / this.state.pageSize) + 1;
    }

    get currentTitle() {
        if (this.state.advanced) return _t("Advanced search");
        if (this.state.folderId) {
            for (const account of this.state.accounts) {
                const folder = account.folders.find(f => f.id === this.state.folderId);
                if (folder) {
                    return folder.name;
                }
            }
        }
        if (this.state.accountId) {
            const account = this.state.accounts.find(a => a.id === this.state.accountId);
            if (account) {
                return account.name;
            }
        }
        const titles = {
            inbox: _t("Inbox"), all: _t("All messages"), sent: _t("Sent"),
            unread: _t("Unread"), flagged: _t("Starred"),
        };
        return titles[this.state.mode] || _t("Mail");
    }

    get safeBody() {
        // The server constructs HTML using a strict allowlist with zero attributes;
        // it does not return the original HTML. Plain text is always escaped.
        return markup(this.state.detail?.body_html || "");
    }

    initials(value) {
        // Purely decorative initials, no assumption about contact identity.
        const words = (value || "?").split(/[\s<@.]+/).filter(Boolean);
        return (words.slice(0, 2).map(w => w[0]).join("") || "?").toUpperCase();
    }

    formatDate(value) {
        if (!value) {
            return "";
        }
        const date = new Date(value.replace(" ", "T") + "Z");
        if (Number.isNaN(date.getTime())) {
            return value;
        }
        return this.dateFormatter.format(date);
    }

    formatSize(bytes) {
        if (bytes < 1024) {
            return `${bytes} B`;
        }
        if (bytes < 1024 * 1024) {
            return `${(bytes / 1024).toFixed(1)} KB`;
        }
        return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    }

    attachmentUrl(id) {
        return "/steg_mail/attachment/" + Number(id);
    }
}

registry.category("actions").add("steg_mail.mail_client", StegMailClient);
