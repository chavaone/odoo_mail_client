/** @odoo-module **/

import { Component, markup, onWillStart, onWillUnmount, useExternalListener, useEffect, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { browser } from "@web/core/browser/browser";
import { session } from "@web/session";
import { _t } from "@web/core/l10n/translation";

import { AdvancedSearch } from "@steg_mail/advanced_search";
import { LabelManager, ClassifyDialog, NotePanel, FavoriteDialog, MailSettingsDialog, MailTextDialog, RemoteSearchDialog, SyncDialog, MergeThreadsDialog } from "@steg_mail/collaboration";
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
        this.preferenceKey = `steg_mail.grouped.${session.db || ""}.${session.uid}`;
        this.preferredGrouped = true;
        try { this.preferredGrouped = browser.localStorage.getItem(this.preferenceKey) !== "false"; } catch { /* storage unavailable */ }
        this.state = useState({
            accounts: [], canConfigure: false, inboxUnread: 0,
            advanced: false, contactSearch: false, selectedIds: [], favorites: [], workStates: [], favoriteId: false,
            mode: "inbox", accountId: false, folderId: false, collapsed: {},
            input: "", query: "", searchHistory: [], conversationQuery:"", grouped: this.preferredGrouped, offset: 0, pageSize: 30,
            rows: [], more: false, remote: false, limited: false, matched: 0,
            remoteFolders: [], listBusy: false, detailBusy: false, selectedId: false, detail: null,
            listError: "", detailError: "", mobile: "list",
            contextOpen: null, quickAction:"", accountOrder:[], favoriteFolders: [], expandedBodies: {}, contextMenu: null, dropTarget: false, labelBusy: false, mergeSource: null,
        });
        this.stateVersion = 0;
        this.listVersion = 0;
        try { this.state.favoriteFolders = JSON.parse(browser.localStorage.getItem(this.preferenceKey+".folders") || "[]"); } catch { this.state.favoriteFolders=[]; }
        if (!Array.isArray(this.state.favoriteFolders)) this.state.favoriteFolders=[];
        try{this.state.quickAction=browser.localStorage.getItem(this.preferenceKey+".quick")||"";
            this.state.accountOrder=JSON.parse(browser.localStorage.getItem(this.preferenceKey+".accounts")||"[]");}catch{}
        if(!Array.isArray(this.state.accountOrder))this.state.accountOrder=[];
        if(!["","archive","trash","read","star"].includes(this.state.quickAction))this.state.quickAction="";
        this.draggedLabel = null;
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
        this.syncStamp = "";
        this.pollTimer = null;
        this.pollBusy = false;
        onWillStart(async () => {
            await this.refresh();
            this.syncStamp = JSON.stringify([...this.state.accounts].sort((a,b)=>a.id-b.id).map(a=>[a.id,a.last_sync]));
            this.pollTimer=setInterval(()=>this.pollIndex(),45000);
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
            clearInterval(this.pollTimer);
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
            this.state.accounts = this.sortAccounts(info.accounts);
            if (this.state.mergeSource && !this.state.accounts.some(
                a => a.id === this.state.mergeSource.account_id && a.can_classify)) this.cancelMergeSource();
            this.syncStamp = JSON.stringify([...info.accounts].sort((a,b)=>a.id-b.id).map(a=>[a.id,a.last_sync]));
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
        } catch (error) {
            if (version !== this.stateVersion) return;
            // Do not display stale rows from an older in-flight response after
            // losing the account listing or permissions.
            this.listVersion++;
            this.state.listBusy = false;
            this.state.listError = this._error(error);
            this.state.accounts = [];
            this.cancelMergeSource();
            this.state.favorites = [];
            this.state.canConfigure = false;
            this.state.inboxUnread = 0;
            this.state.rows = [];
            this.state.selectedIds = [];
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
        this.state.conversationQuery="";
        this.closeContextMenu();
    }

    async choose(mode, accountId = false, folderId = false) {
        this.state.favoriteId=false;
        this.state.grouped = this.preferredGrouped;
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
        this.state.selectedIds = [];
        this.clearLabelDrag();
        this.clearMessageDrag();
        this.selectionAnchor = false;
        this.closeContextMenu();
        const version = ++this.listVersion;
        this.state.listBusy = true;
        this.state.listError = "";
        try {
            const result = remote
                ? await this.orm.call(MODEL, "mailbox_search_remote_many", [this.state.remoteFolders, this.state.query, this.state.offset])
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
        this.state.grouped = this.preferredGrouped;
        this.state.advanced = filters;
        this.state.mode = "advanced"; this.state.accountId = false; this.state.folderId = false;
        this.state.remote = false; this.state.offset = 0; this.state.input = ""; this.state.query = "";
        this.clearDetail();
        await this.loadList();
    }

    async searchLocal() {
        this.state.favoriteId=false;
        this.state.grouped = this.preferredGrouped;
        if (this.state.advanced) {
            this.state.advanced = false;
            this.state.mode = "all";
        }
        this.state.query = this.state.input.trim().slice(0, 200);
        this.rememberSearch(this.state.query);
        this.state.offset = 0;
        this.state.remote = false;
        this.clearDetail();
        await this.loadList();
    }

    async searchRemote() {
        if (this.state.input.trim().length < 2 || !this.state.accounts.length) return;
        this.searchDialog.add(RemoteSearchDialog,{accounts:this.state.accounts,accountId:this.state.accountId,
            folderId:this.state.folderId,onSearch:ids=>this.applyRemoteSearch(ids)});
    }
    async applyRemoteSearch(ids) {
        this.state.remoteFolders=ids;
        this.state.favoriteId=false;
        this.state.grouped = this.preferredGrouped;
        this.state.advanced=false;
        if(this.state.mode==="advanced")this.state.mode="all";
        this.state.query = this.state.input.trim().slice(0, 200);
        this.rememberSearch(this.state.query);
        this.state.offset = 0;
        this.state.remote = true;
        this.clearDetail();
        await this.loadList(true);
    }

    async clearSearch() {
        this.state.input = "";
        await this.searchLocal();
    }

    get canBulk() { return this.state.accounts.some(a => a.can_write_imap); }

    canSelectRow(row) {
        const account = this.state.accounts.find(a => a.id === row.account_id);
        return !!(account?.can_classify || (row.available && account?.can_write_imap));
    }

    get selectableRows() { return this.state.rows.filter(row => this.canSelectRow(row)); }
    get pageSelected() {
        return this.selectableRows.length > 0 && this.selectableRows.every(row => this.state.selectedIds.includes(row.id));
    }
    selectRow(id, checked) {
        if (!this.selectableRows.some(row => row.id === id)) return;
        this.selectionAnchor = id;
        this.state.selectedIds = checked ? [...new Set([...this.state.selectedIds, id])].slice(0, 100)
            : this.state.selectedIds.filter(value => value !== id);
    }
    selectPage() {
        this.state.selectedIds = this.pageSelected ? [] : this.selectableRows.map(row => row.id).slice(0,100);
        this.selectionAnchor = false;
    }

    sortAccounts(accounts){
        const order=this.state.accountOrder||[];
        return [...accounts].sort((a,b)=>(order.indexOf(a.id)<0?99999:order.indexOf(a.id))-(order.indexOf(b.id)<0?99999:order.indexOf(b.id)));
    }
    get starredFolders() {
        const folders=this.state.accounts.flatMap(a=>a.folders.filter(f=>f.selectable&&this.state.favoriteFolders.includes(f.id)).map(f=>({...f,accountId:a.id,accountName:a.name})));
        return folders.sort((a,b)=>this.state.favoriteFolders.indexOf(a.id)-this.state.favoriteFolders.indexOf(b.id));
    }
    toggleFolderFavorite(id) {
        this.state.favoriteFolders=this.state.favoriteFolders.includes(id)?this.state.favoriteFolders.filter(v=>v!==id):[...this.state.favoriteFolders,id];
        try{browser.localStorage.setItem(this.preferenceKey+".folders",JSON.stringify(this.state.favoriteFolders));}catch{}
    }
    openSync(account) {
        this.searchDialog.add(SyncDialog,{account,onChanged:()=>this.refresh()});
    }
    async pollIndex() {
        if(this.pollBusy||this.state.listBusy||this.state.detailBusy||this.state.remote||this.activeSelection.length||this.draggedLabel||this.state.contextMenu||document.hidden)return;
        this.pollBusy=true;
        try{
            const value=JSON.stringify((await this.orm.call(MODEL,"mailbox_sync_stamp",[])).sort((a,b)=>a[0]-b[0]));
            if(value!==this.syncStamp&&!this.state.listBusy&&!this.state.detailBusy&&!this.state.remote&&!this.activeSelection.length&&!this.draggedLabel&&!this.state.contextMenu) await this.refresh();
        }catch{/* periodic refresh is best effort */}
        finally{this.pollBusy=false;}
    }
    async setThreadPreference(key,value) {
        const id=this.state.detail?.id;
        if(!id)return;
        try{
            await this.orm.call(MODEL,"mailbox_thread_preference",[id,key,value]);
            await this.refreshCollaboration();
        }catch(e){this.notification.add(this._error(e),{type:"warning"});}
    }
    async showHeaders() {
        if(!this.state.detail)return;
        try{
            const text=await this.orm.call(MODEL,"mailbox_headers",[this.state.detail.id]);
            this.searchDialog.add(MailTextDialog,{title:_t("Message headers"),text});
        }catch(e){this.notification.add(this._error(e),{type:"warning"});}
    }
    allowRemoteImages(ev) {
        // Direct browser loading only after explicit user consent, never a server proxy.
        const area=ev.currentTarget.closest(".steg-mail-thread-content");
        for(const img of area?.querySelectorAll("img[data-steg-remote]")||[]){
            const url=img.dataset.stegRemote;
            if(url?.startsWith("https://"))img.src=url;
        }
        ev.currentTarget.disabled=true;
    }
    printMessage(){
        const detail=this.state.detail;
        if(!detail?.body_loaded){
            this.notification.add(_t("Open the message body before printing."),{type:"warning"});
            return;
        }
        const popup=window.open("","_blank");
        if(!popup){window.print();return;}
        popup.opener=null;
        const doc=popup.document;
        doc.title=this.state.detail?.subject||_t("Mail");
        const heading=doc.createElement("h1");heading.textContent=doc.title;
        const meta=doc.createElement("p");meta.textContent=[this.state.detail?.from,this.state.detail?.to,this.formatDate(this.state.detail?.date)].filter(Boolean).join(" · ");
        const content=doc.createElement("article");
        if(detail.body_html){
            // The server provides sanitized reader HTML. Parse inertly, drop external
            // image placeholders, and only then attach it to the print document.
            const template=doc.createElement("template");
            template.innerHTML=detail.body_html;
            template.content.querySelectorAll("img[data-steg-remote]").forEach(node=>node.remove());
            // Resolve authorized same-origin CID images against the Odoo page.
            for(const image of template.content.querySelectorAll("img[src]")){
                const source=image.getAttribute("src");
                if(/^\/steg_mail\/inline\/\d+$/.test(source))image.setAttribute("src",new URL(source,window.location.origin).href);
                else image.remove();
            }
            content.append(template.content);
        }else{
            const plain=doc.createElement("div");plain.className="steg-mail-plain-body";
            plain.textContent=detail.body_text||"";content.append(plain);
        }
        const style=doc.createElement("style");style.textContent="body{font:14px sans-serif;margin:30px;overflow-wrap:anywhere}img{max-width:100%;height:auto}table{max-width:100%;border-collapse:collapse}pre,.steg-mail-plain-body{white-space:pre-wrap}h1{font-size:20px}";
        doc.head.append(style);doc.body.append(heading,meta,content);
        const images=[...content.querySelectorAll("img")];
        Promise.race([Promise.all(images.map(img=>img.complete?Promise.resolve():new Promise(resolve=>{img.onload=resolve;img.onerror=resolve;}))),new Promise(resolve=>setTimeout(resolve,1500))]).then(()=>{if(!popup.closed){popup.focus();popup.print();}});
    }
    hasRemoteImages(body){return !!body?.body_html?.includes("data-steg-remote=");}
    zipUrl(id){return "/steg_mail/attachments_zip/"+Number(id);}

    openSettings() {
        this.searchDialog.add(MailSettingsDialog, {grouped: this.preferredGrouped, canConfigure: this.state.canConfigure,
            accounts:this.state.accounts.map(a=>({id:a.id,name:a.name})),folders:this.starredFolders.map(f=>({id:f.id,name:f.accountName+" / "+f.name})),
            canWrite:this.canBulk,quickAction:this.state.quickAction,
            onLayout:(accounts,folders,quick)=>this.saveLayout(accounts,folders,quick),
            onChange: grouped => this.setViewPreference(grouped), onConfigure: () => this.openConfig()});
    }

    get quickActionLabel(){return {archive:_t("Archive"),trash:_t("Trash"),read:_t("Mark read"),star:_t("Star")}[this.state.quickAction]||"";}
    saveLayout(accounts,folders,quick){
        this.state.accountOrder=accounts;this.state.accounts=this.sortAccounts(this.state.accounts);
        this.state.favoriteFolders=folders;this.state.quickAction=quick;
        try{
            browser.localStorage.setItem(this.preferenceKey+".accounts",JSON.stringify(accounts));
            browser.localStorage.setItem(this.preferenceKey+".folders",JSON.stringify(folders));
            browser.localStorage.setItem(this.preferenceKey+".quick",quick);
        }catch{}
    }

    async setViewPreference(grouped) {
        this.preferredGrouped = grouped;
        try { browser.localStorage.setItem(this.preferenceKey, String(grouped)); } catch { /* use session preference */ }
        if (this.state.remote || this.state.favoriteId || this.state.grouped === grouped) return;
        this.state.grouped = grouped;
        this.state.offset = 0;
        this.clearDetail();
        await this.loadList();
    }

    rowIsSent(row) {
        const account = this.state.accounts.find(a => a.id === row.account_id);
        return this.state.mode === "sent" || !!account?.folders?.some(f => f.id === this.state.folderId && f.sent)
            || !!row.sent_by_account;
    }
    rowCorrespondent(row) { return (this.rowIsSent(row) ? row.to : row.from) || row.account; }
    rowAvatar(row) {
        const id = this.rowIsSent(row) ? row.avatar_to_id : row.avatar_from_id;
        return id ? "/web/image/res.partner/" + Number(id) + "/image_128" : false;
    }
    hideFailedAvatar(ev) { ev.currentTarget.style.display = "none"; }

    canDragMessage(row){return false;}
    startMessageDrag(ev,row){ev.preventDefault();}
    clearMessageDrag(){}
    folderDragOver(ev,account,folder){}
    folderDrop(ev,account,folder){}

    startLabelDrag(ev, account, tag) {
        if (!account.can_classify || tag.active === false || this.state.labelBusy || !ev.dataTransfer) {
            ev.preventDefault(); return;
        }
        this.draggedLabel = {accountId: account.id, tagId: tag.id};
        ev.dataTransfer.setData("application/x-steg-mail-label", String(tag.id));
        ev.dataTransfer.effectAllowed = "copy";
    }
    clearLabelDrag() {
        this.draggedLabel = null;
        this.state.dropTarget = false;
    }
    labelDropRows(row) {
        const drag = this.draggedLabel;
        if (!drag || this.state.listBusy || this.state.labelBusy || !this.state.rows.some(r => r.id === row.id)) return [];
        const account = this.state.accounts.find(a => a.id === drag.accountId);
        if (!account?.can_classify || !(account.tags || []).some(t => t.id === drag.tagId && t.active !== false)) return [];
        const ids = this.state.selectedIds.includes(row.id) ? this.state.selectedIds : [row.id];
        const rows = this.state.rows.filter(r => ids.includes(r.id));
        return rows.length === ids.length && rows.every(r => r.account_id === account.id) ? rows : [];
    }
    dragLabelOver(ev, row) {
        if (!this.labelDropRows(row).length) { this.state.dropTarget = false; return; }
        ev.preventDefault();
        if (ev.dataTransfer) ev.dataTransfer.dropEffect = "copy";
        this.state.dropTarget = row.id;
    }
    dragLabelLeave(ev, row) {
        if (this.state.dropTarget === row.id && !ev.currentTarget.contains(ev.relatedTarget)) this.state.dropTarget = false;
    }
    async dropLabel(ev, row) {
        if (!this.draggedLabel) return;
        ev.preventDefault(); ev.stopPropagation();
        const rows = this.labelDropRows(row);
        const tagId = this.draggedLabel.tagId;
        this.clearLabelDrag();
        if (!rows.length) {
            this.notification.add(_t("Labels can only be applied to editable messages in the same mailbox."), {type: "warning"});
            return;
        }
        this.state.labelBusy = true;
        try {
            await this.orm.call(MODEL, "mailbox_classify", [rows.map(r => r.id), [tagId], [], null, null]);
            await this.refreshCollaboration();
            this.notification.add(_t("Label applied."), {type: "success"});
        } catch (error) { this.notification.add(this._error(error), {type: "warning"}); }
        finally { this.state.labelBusy = false; }
    }

    async changePage(direction) {
        if (this.state.listBusy || (direction > 0 && !this.state.more)) {
            return;
        }
        this.state.offset = Math.max(0, this.state.offset + direction * this.state.pageSize);
        this.clearDetail();
        await this.loadList(this.state.remote);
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

    rememberSearch(value){
        if(value)this.state.searchHistory=[value,...this.state.searchHistory.filter(q=>q!==value)].slice(0,10);
    }
    get visibleReaderParts(){
        const query=(this.state.conversationQuery||"").trim().toLocaleLowerCase();
        if(!query)return this.readerParts;
        return this.readerParts.filter(part=>{
            const body=this.partBody(part);
            return [part.subject,part.from,part.to,body?.body_text].some(v=>v?.toLocaleLowerCase().includes(query));
        });
    }
    highlightList(value){
        const text=String(value||"");
        const query=(this.state.query||"").trim();
        if(!query||query.includes(":"))return text;
        const span=document.createElement("span");
        const index=text.toLocaleLowerCase().indexOf(query.toLocaleLowerCase());
        if(index<0)return text;
        span.append(document.createTextNode(text.slice(0,index)));
        const mark=document.createElement("mark");mark.textContent=text.slice(index,index+query.length);span.append(mark,document.createTextNode(text.slice(index+query.length)));
        return markup(span.innerHTML);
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
        return this.state.selectedIds;
    }

    rowClick(ev, row) {
        if (ev.ctrlKey || ev.metaKey || ev.shiftKey) {
            const selectable = this.selectableRows;
            if (!selectable.some(item => item.id === row.id)) return;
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
            this.state.selectedIds = ids.slice(0,100);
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
        return this.showContextMenu(ev, ids);
    }

    openSelectionMenu(ev) {
        ev.preventDefault(); ev.stopPropagation();
        return this.showContextMenu(ev, this.activeSelection);
    }

    rowKeydown(ev, row) {
        if (ev.key === "ContextMenu" || (ev.shiftKey && ev.key === "F10")) this.openContextMenu(ev, row);
    }

    showContextMenu(ev, ids) {
        const rows = this.state.rows.filter(item => ids.includes(item.id));
        if (!rows.length) return;
        this.contextMenuFocus = ev.currentTarget.querySelector?.(".steg-mail-message-row") || ev.currentTarget;
        const rect = ev.currentTarget.getBoundingClientRect();
        // Keyboard invocation and the selection toolbar use the control anchor.
        const x = ev.clientX || rect.right;
        const y = ev.clientY || rect.top;
        this.state.contextMenu = {
            ids: rows.map(item => item.id),
            x: Math.max(8, Math.min(x, window.innerWidth - 250)),
            y: Math.max(8, Math.min(y, window.innerHeight - 448)),
            source: this.state.remote ? (this.state.remoteFolders.length === 1 ? this.state.remoteFolders[0] : false) : this.state.folderId || false,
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

    // Distinct conversations represented by the checked rows. Grouped and
    // individual-message views use identical validation and the same RPC.
    get contextMergeRows() {
        const rows = this.contextRows;
        if (!this.contextAccount?.can_classify || !rows.every(row => Number.isInteger(row.thread_id) && row.thread_id > 0)) return [];
        return [...new Map(rows.map(row => [row.thread_id, row])).values()];
    }

    get contextCanMerge() { return this.contextMergeRows.length >= 2; }

    get contextCanChooseMergeSource() {
        const rows = this.contextMergeRows;
        return rows.length === 1 && (!this.state.mergeSource || this.state.mergeSource.account_id !== rows[0].account_id);
    }

    get contextCanMergeSaved() {
        const rows = this.contextMergeRows, source = this.state.mergeSource;
        return rows.length === 1 && source && rows[0].account_id === source.account_id && rows[0].thread_id !== source.thread_id;
    }

    // Only keep the representative row's identifiers and display metadata
    // in memory: this permits a merge across folders, pages and searches.
    mergeRowSnapshot(row) {
        return {id:row.id, thread_id:row.thread_id, account_id:row.account_id,
            subject:row.subject, from:row.from, to:row.to, date:row.date,
            work_state_label:row.work_state_label, responsible:row.responsible};
    }

    chooseMergeSource() {
        if (!this.contextCanChooseMergeSource) return;
        this.state.mergeSource = this.mergeRowSnapshot(this.contextMergeRows[0]);
        this.closeContextMenu();
    }

    cancelMergeSource() { this.state.mergeSource = null; }

    contextMerge(saved = false) {
        if (saved ? !this.contextCanMergeSaved : !this.contextCanMerge) return;
        const account = this.contextAccount;
        const rows = this.contextMergeRows.map(row => this.mergeRowSnapshot(row));
        if (saved) rows.unshift({...this.state.mergeSource});
        this.closeContextMenu();
        this.searchDialog.add(MergeThreadsDialog, {account, rows,
            onMerged: async () => {
                this.cancelMergeSource();
                this.state.offset = 0;
                this.clearDetail();
                this.notification.add(_t("Conversations merged."), {type: "success"});
                await this.refresh();
            }});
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
    async refreshCollaboration(){
        const detailId=this.state.detail?.id;
        await this.refresh();
        if(detailId&&this.state.detail?.id===detailId)await this.openMessage(detailId);
    }
    openLabels(account){this.searchDialog.add(LabelManager,{account,onChanged:()=>this.refreshCollaboration()});}
    openClassification() {
        if (this.state.detail) return this.classifyRows([this.state.detail]);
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
                remote:false,offset:0,mobile:"list",favoriteId:f.id});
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
        if(this.state.remote)return _t("Server search");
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
            unread: _t("Unread"), flagged: _t("Starred"), pinned:_t("Pinned"), trash:_t("Trash"), archive:_t("Archive"), junk:_t("Junk"),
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
