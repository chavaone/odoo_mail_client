/** @odoo-module **/

import { Component, markup, onWillStart, onWillUnmount, useExternalListener, useEffect, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";

import { AdvancedSearch } from "@steg_mail/advanced_search";
import { LabelManager, ClassifyDialog, NotePanel, FavoriteDialog } from "@steg_mail/collaboration";
import { AttachmentPreview } from "@steg_mail/attachment_preview";

const MODEL = "steg.mail.message";

export class StegMailClient extends Component {
    static template = "steg_mail.MailClient";
    static components = { NotePanel };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.searchDialog = useService("dialog");
        this.notification = useService("notification");
        this.state = useState({
            accounts: [], canConfigure: false, inboxUnread: 0,
            advanced: false, contactSearch: false, bulkMode: false, selectedRows: [], favorites: [], workStates: [], favoriteId: false, localSelect: false, localIds: [],
            mode: "inbox", accountId: false, folderId: false, collapsed: {},
            input: "", query: "", grouped: true, offset: 0, pageSize: 30,
            rows: [], more: false, remote: false, limited: false, matched: 0,
            listBusy: false, detailBusy: false, selectedId: false, detail: null,
            listError: "", detailError: "", mobile: "list",
            contextOpen: null, expandedBodies: {}, contextMenu: null,
        });
        this.stateVersion = 0;
        this.listVersion = 0;
        this.previousGrouped = true;
        this.selectionAnchor = false;
        this.contextMenuFocus = null;
        const contextMenuRef = useRef("contextMenu");
        useEffect(() => {
            if (this.state.contextMenu) contextMenuRef.el?.querySelector("button")?.focus();
        }, () => [this.state.contextMenu]);
        useExternalListener(window, "pointerdown", ev => {
            if (this.state.contextMenu && !ev.target.closest?.(".steg-mail-context-menu")) this.closeContextMenu();
        });
        useExternalListener(window, "keydown", ev => {
            if (ev.key === "Escape" && this.state.contextMenu) {
                ev.preventDefault(); this.closeContextMenu(true);
            }
        });
        useExternalListener(window, "resize", () => this.closeContextMenu());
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
            this.state.favorites = info.favorites || [];
            this.state.workStates = info.work_states || [];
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
                this.state.favoriteId = false;
                this.state.mode = "inbox";
                this.state.accountId = this.state.folderId = false;
                this.state.offset = 0;
                this.state.query = this.state.input = "";
                this.state.remote = false;
                this.clearDetail();
                this.notification.add(_t("A selected mailbox or folder is no longer available. Showing Inbox."), {type: "warning"});
            }
            if (!this.canLocalClassify) {this.state.localSelect=false;this.state.localIds=[];}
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
            this.state.favorites = [];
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
        this.state.expandedBodies = {};
        this.closeContextMenu();
    }

    async choose(mode, accountId = false, folderId = false) {
        this.state.favoriteId=false;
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
        this.state.localIds = [];
        this.selectionAnchor = false;
        this.closeContextMenu();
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
        }, contactSearch:this.state.contactSearch, workStates:this.state.workStates, onApply: filters => this.applyAdvanced(filters)});
    }

    async applyAdvanced(filters) {
        this.state.favoriteId=false;
        this.state.advanced = filters;
        this.state.mode = "advanced"; this.state.accountId = false; this.state.folderId = false;
        this.state.remote = false; this.state.offset = 0; this.state.input = ""; this.state.query = "";
        this.clearDetail();
        await this.loadList();
    }

    async searchLocal() {
        this.state.favoriteId=false;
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
        this.state.favoriteId=false;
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
        this.closeContextMenu();
        this.selectionAnchor = false;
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
        this.selectionAnchor = id;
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
        this.closeContextMenu();
        const version = ++this.detailVersion;
        const keepThread = this.state.detail?.conversation.some(part => part.id === id);
        if (!keepThread) {
            this.state.detail = null;
            this.state.expandedBodies = {};
        }
        this.state.selectedId = id;
        this.state.detailError = "";
        this.state.detailBusy = true;
        this.state.mobile = "detail";
        try {
            const result = await this.orm.call(MODEL, "mailbox_message", [id, force]);
            if (version !== this.detailVersion) return;
            const validIds = new Set(result.conversation.map(part => part.id));
            const expanded = {};
            if (keepThread) {
                for (const [key, body] of Object.entries(this.state.expandedBodies)) {
                    if (validIds.has(Number(key))) expanded[key] = body;
                }
            }
            // Keep only the bodies opened during this reader session. Metadata
            // and attachments in the sidebar always belong to the active mail.
            expanded[result.id] = {
                body_html: result.body_html, body_text: result.body_text,
                body_loaded: result.body_loaded, body_error: result.body_error,
                cc: result.cc, reply_to: result.reply_to,
            };
            this.state.expandedBodies = expanded;
            this.state.detail = result;
            this.state.selectedId = result.id;
            // Exact-content reconciliation may have merged this location into an old record.
            if (result.id !== id && !this.state.remote) await this.loadList();
        } catch (error) {
            if (version === this.detailVersion) {
                this.state.detailError = this._error(error);
                this.state.selectedId = this.state.detail?.id || false;
            }
        } finally {
            if (version === this.detailVersion) this.state.detailBusy = false;
        }
    }

    get readerParts() {
        return this.state.detail?.conversation || [];
    }

    get readerSubject() {
        return this.readerParts[0]?.subject || this.state.detail?.subject || "";
    }

    partBody(part) {
        if (!this.state.expandedBodies[part.id]) return null;
        return part.id === this.state.detail?.id ? this.state.detail : this.state.expandedBodies[part.id];
    }

    toggleThreadPart(part) {
        if (this.state.detailBusy) return;
        if (this.partBody(part)) {
            delete this.state.expandedBodies[part.id];
        } else {
            return this.openMessage(part.id);
        }
    }

    safeMessageBody(body) {
        return markup(body?.body_html || "");
    }

    toggleContextPanel() {
        const visible = this.state.contextOpen ?? !window.matchMedia("(max-width: 1200px)").matches;
        this.state.contextOpen = !visible;
    }

    get activeSelection() {
        return this.state.bulkMode ? this.state.selectedRows : this.state.localIds;
    }

    rowClick(ev, row) {
        if (ev.ctrlKey || ev.metaKey || ev.shiftKey) {
            const selectable = this.state.bulkMode ? this.bulkSelectableRows : this.localSelectableRows;
            if (!selectable.some(item => item.id === row.id)) return;
            if (!this.state.bulkMode) this.state.localSelect = true;
            const current = this.activeSelection;
            let ids;
            if (ev.shiftKey && this.selectionAnchor) {
                const start = this.state.rows.findIndex(item => item.id === this.selectionAnchor);
                const end = this.state.rows.findIndex(item => item.id === row.id);
                const range = start < 0 ? [row.id] : this.state.rows.slice(Math.min(start,end), Math.max(start,end)+1).map(item => item.id);
                ids = [...new Set([...current, ...range.filter(id => selectable.some(item => item.id === id))])];
            } else {
                ids = current.includes(row.id) ? current.filter(id => id !== row.id) : [...current, row.id];
                this.selectionAnchor = row.id;
            }
            if (this.state.bulkMode) this.state.selectedRows = ids.slice(0,100);
            else this.state.localIds = ids.slice(0,100);
            return;
        }
        this.selectionAnchor = row.id;
        return this.openMessage(row.id);
    }

    openContextMenu(ev, row) {
        ev.preventDefault();
        ev.stopPropagation();
        const selected = this.activeSelection;
        const ids = selected.includes(row.id) ? [...selected] : [row.id];
        const rows = this.state.rows.filter(item => ids.includes(item.id));
        if (!rows.length) return;
        this.contextMenuFocus = ev.currentTarget.querySelector?.(".steg-mail-message-row") || ev.currentTarget;
        const rect = ev.currentTarget.getBoundingClientRect();
        // Keyboard invocation and the explicit ellipsis use the row anchor.
        const x = ev.clientX || rect.right;
        const y = ev.clientY || rect.top;
        this.state.contextMenu = {
            ids: rows.map(item => item.id),
            x: Math.max(8, Math.min(x, window.innerWidth - 250)),
            y: Math.max(8, Math.min(y, window.innerHeight - 448)),
            source: this.state.folderId || false,
        };
    }

    closeContextMenu(restoreFocus = false) {
        if (restoreFocus) this.contextMenuFocus?.focus();
        this.state.contextMenu = null;
        this.contextMenuFocus = null;
    }

    get contextRows() {
        const ids = this.state.contextMenu?.ids || [];
        return this.state.rows.filter(row => ids.includes(row.id));
    }

    get contextAccount() {
        const rows = this.contextRows;
        return rows.length && rows.every(row => row.account_id === rows[0].account_id)
            ? this.state.accounts.find(account => account.id === rows[0].account_id) : null;
    }

    get contextCanRemote() { return false; }

    get contextCanClassify() {
        return this.contextRows.length > 0 && this.contextRows.every(row =>
            this.state.accounts.some(account => account.id === row.account_id && account.can_classify));
    }

    contextClassify() {
        const rows = this.contextRows;
        this.closeContextMenu();
        return this.classifyRows(rows);
    }

    async contextQuickClassify(state = null, responsible = null) {
        if (!this.contextCanClassify) return;
        const ids = this.contextRows.map(row => row.id);
        this.closeContextMenu();
        try {
            await this.orm.call(MODEL, "mailbox_classify", [ids, [], [], state, responsible]);
            await this.refreshCollaboration();
        } catch (error) { this.notification.add(this._error(error), {type: "warning"}); }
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

    get detailAccount(){return this.state.accounts.find(a=>a.id===this.state.detail?.account_id);}
    get canLocalClassify(){return this.state.accounts.some(a=>a.can_classify);}
    get localSelectableRows(){return this.state.rows.filter(r=>this.state.accounts.some(a=>a.id===r.account_id&&a.can_classify));}
    toggleLocalSelect(){this.closeContextMenu();this.state.localSelect=!this.state.localSelect;this.state.localIds=[];this.selectionAnchor=false;}
    selectLocal(id,checked){
        this.selectionAnchor=id;
        if(!this.localSelectableRows.some(r=>r.id===id))return;
        this.state.localIds=checked?[...new Set([...this.state.localIds,id])].slice(0,100):this.state.localIds.filter(x=>x!==id);
    }
    selectLocalPage(){
        const ids=this.localSelectableRows.map(r=>r.id).slice(0,100);
        this.state.localIds=ids.length&&ids.every(id=>this.state.localIds.includes(id))?[]:ids;
    }
    async refreshCollaboration(){
        const detailId=this.state.detail?.id;
        await this.refresh();
        if(detailId&&this.state.detail?.id===detailId)await this.openMessage(detailId);
    }
    openLabels(account){this.searchDialog.add(LabelManager,{account,onChanged:()=>this.refreshCollaboration()});}
    openClassification(bulk=false){
        const ids=bulk?[...this.state.localIds]:[this.state.detail?.id].filter(Boolean);
        if(!ids.length)return;
        const chosen=bulk?this.state.rows.filter(r=>ids.includes(r.id)):[this.state.detail];
        return this.classifyRows(chosen);
    }
    classifyRows(chosen){
        if(!chosen.length)return;
        const ids=chosen.map(row=>row.id);
        const accounts=new Set(chosen.map(r=>r.account_id));
        if(accounts.size!==1){this.notification.add(_t("Select conversations from one mailbox."),{type:"warning"});return;}
        const account=this.state.accounts.find(a=>a.id===chosen[0].account_id);
        if(!account?.can_classify)return;
        const currentTags=chosen.flatMap(r=>r.tags||[]);
        this.searchDialog.add(ClassifyDialog,{account,messageIds:ids,workStates:this.state.workStates,currentTags,
            onChanged:()=>this.refreshCollaboration()});
    }
    filterLabel(account,tag){this.applyAdvanced({accounts:[account.id],tags:[tag.id]});}
    openFavorites(){
        const criteria={mode:this.state.mode,account_id:this.state.accountId||false,folder_id:this.state.folderId||false,
            query:this.state.query||"",grouped:this.state.grouped,advanced:this.state.advanced||null};
        if(this.state.remote){this.notification.add(_t("Save a local search, not a remote server search."),{type:"warning"});return;}
        this.searchDialog.add(FavoriteDialog,{favorites:this.state.favorites,criteria,onChanged:rows=>{this.state.favorites=rows;if(!rows.some(f=>f.id===this.state.favoriteId))this.state.favoriteId=false;}});
    }
    async openFavorite(f){
        if(this.state.listBusy)return;
        const version=++this.listVersion;
        this.state.listBusy=true;
        try{
            const criteria=await this.orm.call(MODEL,"mailbox_favorite_open",[f.id]);
            if(version!==this.listVersion)return;
            Object.assign(this.state,{mode:criteria.mode,accountId:criteria.account_id,folderId:criteria.folder_id,
                query:criteria.query,input:criteria.query,advanced:criteria.advanced||false,grouped:criteria.grouped,
                remote:false,offset:0,mobile:"list",favoriteId:f.id,bulkMode:false,localSelect:false});
            this.clearDetail();await this.loadList();
        }catch(e){if(version===this.listVersion)this.notification.add(this._error(e),{type:"warning"});}
        finally{if(version===this.listVersion)this.state.listBusy=false;}
    }
    canPreview(attachment){return ["application/pdf","image/png","image/jpeg","image/gif","image/webp","text/plain","text/csv","application/csv"].includes(attachment.type)&&attachment.size<=12*1024*1024;}
    previewAttachment(attachment){this.searchDialog.add(AttachmentPreview,{attachment});}
    emlUrl(id){return "/steg_mail/eml/"+id;}

    get pageNumber() {
        return Math.floor(this.state.offset / this.state.pageSize) + 1;
    }

    get currentTitle() {
        if (this.state.favoriteId) return this.state.favorites.find(f=>f.id===this.state.favoriteId)?.name || _t("Saved search");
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
