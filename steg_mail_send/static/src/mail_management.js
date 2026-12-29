/** @odoo-module **/
import { Component, onWillStart, useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { Dialog } from "@web/core/dialog/dialog";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { StegMailClient } from "@steg_mail/mail_client";

const MODEL = "steg.mail.message";
function errorText(e) { return e?.data?.message || e?.message || _t("Unexpected error."); }

class FolderDialog extends Component {
    static template = "steg_mail_send.FolderDialog";
    static components = { Dialog };
    static props = { close:Function, account:Object, selected:{optional:true}, onChanged:Function };
    setup() {
        this.orm = useService("orm");
        this.state = useState({ operation:"create", folderId:this.props.selected || 0, name:"", busy:false, error:"", uncertain:false });
    }
    get title() { return _t("Manage IMAP folders"); }
    get sourceFolders() { return this.props.account.folders.filter(f => this.state.operation === "create" || (this.state.operation==="delete"?f.can_delete:f.can_rename)); }
    changeOperation(ev) {
        this.state.operation=ev.target.value; this.state.folderId=0; this.state.name=""; this.state.error="";
    }
    changeFolder(ev) { this.state.folderId=Number(ev.target.value); }
    async save() {
        if (this.state.busy || this.state.uncertain || !this.state.name.trim()) return;
        this.state.busy=true; this.state.error="";
        try {
            const result = this.state.operation==="delete"
                ? await this.orm.call(MODEL,"mailbox_folder_delete_empty",[this.props.account.id,this.state.folderId,this.state.name])
                : await this.orm.call(MODEL,"mailbox_folder_change",[
                    this.props.account.id,this.state.operation,this.state.name.trim(),this.state.folderId || false]);
            if (result.ok) {
                this.props.onChanged(result);
                this.props.close();
            } else {
                this.state.error=result.message; this.state.uncertain=true;
                this.props.onChanged(result);
            }
        } catch(e) { this.state.error=errorText(e); }
        finally { this.state.busy=false; }
    }
}

class BulkStatus extends Component {
    static template = "steg_mail_send.BulkStatus";
    static components = { Dialog };
    static props = {close:Function, batch:{optional:true}, skipped:{optional:true}, onRefresh:{type:Function,optional:true}};
    setup() {
        this.orm=useService("orm");
        this.state=useState({rows:[],error:"",busy:false});
        onWillStart(() => this.reload());
    }
    get title() { return _t("IMAP bulk operations"); }
    label(state) {
        return {pending:_t("Queued"),processing:_t("Claimed"),done:_t("Done"),skipped:_t("Skipped"),uncertain:_t("Verify on server")}[state] || state;
    }
    get counts() {
        return this.state.rows.reduce((result,r) => {result[r.state]=(result[r.state]||0)+1; return result;}, {});
    }
    get countRows() { return Object.entries(this.counts).map(([key,value]) => ({key,value})); }
    async reload() {
        if(this.state.busy) return;
        this.state.busy=true; this.state.error="";
        try {
            this.state.rows=this.props.batch === false ? [] : await this.orm.call(MODEL,"mailbox_bulk_status",[this.props.batch || false]);
            this.props.onRefresh?.();
        } catch(e) { this.state.error=errorText(e); }
        finally {this.state.busy=false;}
    }
}

patch(StegMailClient.prototype, {
    setup() {
        super.setup(...arguments);
        this.manageDialog=useService("dialog");
        this.bulk=useState({busy:false, error:""});
        this.messageDrag=null;
    },
    canDragMessage(row) {
        return !!(row.available && !this.bulk?.busy && this.state.accounts.some(a=>a.id===row.account_id&&a.can_write_imap));
    },
    startMessageDrag(ev,row) {
        if(!this.canDragMessage(row)||!ev.dataTransfer){ev.preventDefault();return;}
        const ids=this.activeSelection.includes(row.id)?[...this.activeSelection]:[row.id];
        const rows=this.state.rows.filter(r=>ids.includes(r.id));
        if(rows.length!==ids.length||!rows.every(r=>r.account_id===row.account_id&&this.canDragMessage(r))){ev.preventDefault();return;}
        this.messageDrag={ids,accountId:row.account_id,source:this.state.remote?(this.state.remoteFolders.length===1?this.state.remoteFolders[0]:false):this.state.folderId||false};
        ev.dataTransfer.setData("application/x-steg-mail-message",String(row.id));
        ev.dataTransfer.effectAllowed="move";
    },
    clearMessageDrag(){this.messageDrag=null;},
    folderDragOver(ev,account,folder) {
        if(!this.messageDrag||this.messageDrag.accountId!==account.id||!account.can_write_imap||!folder.selectable||folder.id===this.messageDrag.source)return;
        ev.preventDefault();ev.dataTransfer.dropEffect="move";
    },
    folderDrop(ev,account,folder){
        const drag=this.messageDrag;
        this.clearMessageDrag();
        if(!drag||drag.accountId!==account.id||!account.can_write_imap||!folder.selectable||folder.id===drag.source)return;
        ev.preventDefault();ev.stopPropagation();
        return this.queueImap(drag.ids,"move",folder.id,drag.source,true);
    },
    openFolderManagement(account) {
        this.manageDialog.add(FolderDialog,{account,selected:this.state.accountId===account.id ? this.state.folderId : false,
            onChanged: () => this.refresh()});
    },
    openBulkHistory() { this.manageDialog.add(BulkStatus,{onRefresh:()=>this.refresh()}); },
    get contextCanRemote() {
        return !this.bulk.busy && this.contextRows.length > 0 && this.contextRows.every(row =>
            row.available && this.state.accounts.some(account => account.id === row.account_id && account.can_write_imap));
    },
    get contextMoveFolders() {
        return (this.contextAccount?.folders || []).filter(folder =>
            folder.selectable && folder.id !== this.state.contextMenu?.source);
    },
    contextImap(operation, destination = 0) {
        if (!this.contextCanRemote) return;
        if (["move","copy"].includes(operation) && !this.contextMoveFolders.some(f => f.id === destination)) return;
        const ids = this.contextRows.map(row => row.id);
        const source = this.state.contextMenu.source;
        this.closeContextMenu();
        return this.queueImap(ids, operation, destination, source, true);
    },
    async contextThreadMark(seen) {
        if(!this.contextCanRemote||!this.state.grouped||this.state.remote)return;
        const ids=this.contextRows.map(r=>r.id),source=this.state.contextMenu.source;
        this.closeContextMenu();
        this.manageDialog.add(ConfirmationDialog,{body:_t("Mark all eligible messages in these conversations? In a selected folder only that folder is affected."),confirm:async()=>{
            if(this.bulk.busy)return;
            this.bulk.busy=true;
            try{
                const result=await this.orm.call(MODEL,"mailbox_thread_mark",[ids,seen,source]);
                this.manageDialog.add(BulkStatus,{batch:result.batch,skipped:result.skipped,onRefresh:()=>this.refresh()});
                this.state.selectedIds=[];
            }catch(e){this.notification.add(errorText(e),{type:"warning"});}
            finally{this.bulk.busy=false;}
        }});
    },
    get quickActionAvailable(){
        const rows=this.state.rows.filter(r=>this.activeSelection.includes(r.id));
        return !!this.state.quickAction&&rows.length>0&&rows.length===this.activeSelection.length&&rows.every(r=>this.canDragMessage(r));
    },
    runQuickAction(){
        if(!this.quickActionAvailable)return;
        const source=this.state.remote?(this.state.remoteFolders.length===1?this.state.remoteFolders[0]:false):this.state.folderId||false;
        return this.queueImap([...this.activeSelection],this.state.quickAction,0,source,true);
    },
    queueImap(ids, operation, destination, source, fromContext = false) {
        const choices={read:["Seen",true],unread:["Seen",false],star:["Flagged",true],unstar:["Flagged",false],
            move:["MOVE",destination],copy:["COPY",destination],archive:["archive",false],trash:["trash",false],junk:["junk",false],restore:["restore",false]};
        const choice=choices[operation];
        if (!choice || !ids.length || this.bulk.busy) return;
        const perform=async () => {
            if (this.bulk.busy) return;
            this.bulk.busy=true; this.bulk.error="";
            try {
                const result=await this.orm.call(MODEL,"mailbox_bulk_enqueue",[ids,choice[0],choice[1],source]);
                this.state.selectedIds=[];
                this.manageDialog.add(BulkStatus,{batch:result.batch,skipped:result.skipped,onRefresh:()=>this.refresh()});
            } catch(e) {
                this.bulk.error=errorText(e);
                if (fromContext) this.notification.add(this.bulk.error,{type:"warning"});
            }
            finally {this.bulk.busy=false;}
        };
        if (["move","copy","archive","trash","junk","restore"].includes(operation)) {
            this.manageDialog.add(ConfirmationDialog,{body:_t("Queue this operation for %s selected messages? Only one unambiguous remote location per message is used. Nothing is permanently deleted.",ids.length),confirm:perform});
        } else return perform();
    },
});
