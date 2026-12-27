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
    get sourceFolders() { return this.props.account.folders.filter(f => this.state.operation === "create" || f.can_rename); }
    changeOperation(ev) {
        this.state.operation=ev.target.value; this.state.folderId=0; this.state.name=""; this.state.error="";
    }
    changeFolder(ev) { this.state.folderId=Number(ev.target.value); }
    async save() {
        if (this.state.busy || this.state.uncertain || !this.state.name.trim()) return;
        this.state.busy=true; this.state.error="";
        try {
            const result = await this.orm.call(MODEL,"mailbox_folder_change",[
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
        this.bulk=useState({operation:"read", destination:0, busy:false, error:""});
    },
    get bulkDestinations() {
        const ids = new Set(this.state.rows.filter(r => this.state.selectedRows.includes(r.id)).map(r => r.account_id));
        if (ids.size !== 1) return [];
        const account=this.state.accounts.find(a => ids.has(a.id));
        return (account?.folders || []).filter(f => f.selectable && f.id !== this.state.folderId);
    },
    changeBulkOperation(ev) {this.bulk.operation=ev.target.value; this.bulk.destination=0;},
    changeBulkDestination(ev) {this.bulk.destination=Number(ev.target.value);},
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
        if (operation === "move" && !this.contextMoveFolders.some(f => f.id === destination)) return;
        const ids = this.contextRows.map(row => row.id);
        const source = this.state.contextMenu.source;
        this.closeContextMenu();
        return this.queueImap(ids, operation, destination, source, true);
    },
    confirmBulk() {
        if (!this.state.selectedRows.length || this.bulk.busy) return;
        const op = this.bulk.operation;
        if (op === "move" && !this.bulkDestinations.some(f=>f.id===this.bulk.destination)) return;
        return this.queueImap([...this.state.selectedRows], op, this.bulk.destination, this.state.folderId || false);
    },
    queueImap(ids, operation, destination, source, fromContext = false) {
        const choices={read:["Seen",true],unread:["Seen",false],star:["Flagged",true],unstar:["Flagged",false],
            move:["MOVE",destination],archive:["archive",false],trash:["trash",false]};
        const choice=choices[operation];
        if (!choice || !ids.length || this.bulk.busy) return;
        const perform=async () => {
            if (this.bulk.busy) return;
            this.bulk.busy=true; this.bulk.error="";
            try {
                const result=await this.orm.call(MODEL,"mailbox_bulk_enqueue",[ids,choice[0],choice[1],source]);
                this.state.selectedRows=[];
                this.state.localIds=[];
                this.manageDialog.add(BulkStatus,{batch:result.batch,skipped:result.skipped,onRefresh:()=>this.refresh()});
            } catch(e) {
                this.bulk.error=errorText(e);
                if (fromContext) this.notification.add(this.bulk.error,{type:"warning"});
            }
            finally {this.bulk.busy=false;}
        };
        if (["move","archive","trash"].includes(operation)) {
            this.manageDialog.add(ConfirmationDialog,{body:_t("Queue a move for %s selected messages? Only one unambiguous remote location per message is changed. Nothing is permanently deleted.",ids.length),confirm:perform});
        } else return perform();
    },
});
