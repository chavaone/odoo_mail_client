/** @odoo-module **/
import { Component, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";

const MODEL="steg.mail.message";
const errorText=e=>e?.data?.message || e?.message || _t("Unexpected error.");
const COLORS=["#64748b","#2563eb","#047857","#b45309","#be185d","#7c3aed","#b91c1c","#0f766e"];

export class LabelManager extends Component {
    static template="steg_mail.LabelManager";
    static components={Dialog};
    static props={close:Function,account:Object,onChanged:Function};
    setup(){
        this.orm=useService("orm");
        this.state=useState({rows:[],id:false,name:"",color:COLORS[0],active:true,error:"",busy:false});
        onWillStart(()=>this.reload());
    }
    get title(){return _t("Mailbox labels");}
    get colors(){return COLORS;}
    async reload(){
        this.state.busy=true;
        try{this.state.rows=await this.orm.call(MODEL,"mailbox_tags",[this.props.account.id]);}
        catch(e){this.state.error=errorText(e);}
        finally{this.state.busy=false;}
    }
    edit(t){Object.assign(this.state,{id:t.id,name:t.name,color:t.color,active:t.active,error:""});}
    chooseColor(color){this.state.color=color;}
    clear(){Object.assign(this.state,{id:false,name:"",color:COLORS[0],active:true,error:""});}
    async save(){
        if(this.state.busy||!this.state.name.trim())return;
        this.state.busy=true;this.state.error="";
        try{
            await this.orm.call(MODEL,"mailbox_tag_save",[this.props.account.id,this.state.id,this.state.name,this.state.color,this.state.active]);
            this.clear();await this.reload();this.props.onChanged();
        }catch(e){this.state.error=errorText(e);}
        finally{this.state.busy=false;}
    }
}

export class ClassifyDialog extends Component {
    static template="steg_mail.ClassifyDialog"; static components={Dialog};
    static props={close:Function,account:Object,messageIds:Array,workStates:Array,currentTags:{optional:true},onChanged:Function};
    setup(){
        this.orm=useService("orm");
        this.state=useState({add:[],remove:[],workState:"",responsible:"",error:"",busy:false});
    }
    get title(){return _t("Classify conversations");}
    get tags(){return [...new Map([...(this.props.account.tags||[]),...(this.props.currentTags||[])].map(t=>[t.id,t])).values()];}
    setTag(id,value){
        this.state.add=this.state.add.filter(x=>x!==id);this.state.remove=this.state.remove.filter(x=>x!==id);
        if(value==="add")this.state.add.push(id);
        if(value==="remove")this.state.remove.push(id);
    }
    tagAction(id){return this.state.add.includes(id)?"add":this.state.remove.includes(id)?"remove":"";}
    async apply(){
        if(this.state.busy)return;
        this.state.busy=true;this.state.error="";
        try{
            await this.orm.call(MODEL,"mailbox_classify",[this.props.messageIds,
                this.state.add,this.state.remove,this.state.workState||null,
                this.state.responsible===""?null:this.state.responsible==="none"?false:Number(this.state.responsible)]);
            this.props.close();this.props.onChanged();
        }catch(e){this.state.error=errorText(e);}
        finally{this.state.busy=false;}
    }
}

export class MergeThreadsDialog extends Component {
    static template = "steg_mail.MergeThreadsDialog";
    static components = {Dialog};
    static props = {close: Function, account: Object, rows: Array, onMerged: Function};
    setup() {
        this.orm = useService("orm");
        // Default to the oldest thread alias; the user can choose another.
        const first = [...this.props.rows].sort((a,b) => a.thread_id-b.thread_id)[0];
        this.state = useState({primary: first.id, busy: false, error: ""});
    }
    get title() { return _t("Merge conversations"); }
    selectPrimary(id) { if (!this.state.busy) this.state.primary = id; }
    async merge() {
        if (this.state.busy) return;
        const target = Number(this.state.primary);
        if (!this.props.rows.some(row => row.id === target)) return;
        this.state.busy = true;
        this.state.error = "";
        let result;
        try {
            result = await this.orm.call(MODEL, "mailbox_merge_threads", [
                this.props.rows.map(row => [row.id, row.thread_id]), target,
            ]);
        } catch (e) {
            this.state.error = errorText(e);
            this.state.busy = false;
            return;
        }
        // The merge is committed even if refreshing the UI fails. Do not retry
        // the merge from the dialog in that case.
        this.props.close();
        await this.props.onMerged(result);
    }
}

export class NotePanel extends Component {
    static template="steg_mail.NotePanel";
    static props={messageId:Number,initial:Object,editable:Boolean};
    setup(){
        this.orm=useService("orm"); this.dialog=useService("dialog");
        this.state=useState({rows:this.props.initial.rows||[],more:this.props.initial.more,body:"",editId:false,busy:false,error:""});
        this.disposed=false; onWillUnmount(()=>{this.disposed=true;});
    }
    edit(n){this.state.editId=n.id;this.state.body=n.body;}
    cancel(){this.state.editId=false;this.state.body="";}
    async load(older=false){
        if(this.state.busy)return;this.state.busy=true;this.state.error="";
        try{
            const before=older?this.state.rows.at(-1)?.id||0:0;
            const result=await this.orm.call(MODEL,"mailbox_notes",[this.props.messageId,before]);
            if(!this.disposed){this.state.rows=older?[...this.state.rows,...result.rows]:result.rows;this.state.more=result.more;}
        }catch(e){if(!this.disposed)this.state.error=errorText(e);}
        finally{if(!this.disposed)this.state.busy=false;}
    }
    async save(id=this.state.editId,remove=false){
        if(this.state.busy||(!remove&&!this.state.body.trim()))return;
        this.state.busy=true;this.state.error="";
        try{
            const result=await this.orm.call(MODEL,"mailbox_note_change",[this.props.messageId,id||false,this.state.body,remove]);
            if(!this.disposed){this.state.rows=result.rows;this.state.more=result.more;this.cancel();}
        }catch(e){if(!this.disposed)this.state.error=errorText(e);}
        finally{if(!this.disposed)this.state.busy=false;}
    }
    remove(n){this.dialog.add(ConfirmationDialog,{body:_t("Remove this internal note?"),confirm:()=>this.save(n.id,true)});}
}

export class FavoriteDialog extends Component {
    static template="steg_mail.FavoriteDialog"; static components={Dialog};
    static props={close:Function,favorites:Array,criteria:Object,onChanged:Function};
    setup(){
        this.orm=useService("orm");this.dialog=useService("dialog");
        this.state=useState({rows:[...this.props.favorites],id:false,name:"",error:"",busy:false});
    }
    get title(){return _t("Saved searches");}
    choose(f){this.state.id=f.id;this.state.name=f.name;}
    clear(){this.state.id=false;this.state.name="";}
    async save(){
        if(this.state.busy||!this.state.name.trim())return;
        this.state.busy=true;this.state.error="";
        try{
            this.state.rows=await this.orm.call(MODEL,"mailbox_favorite_save",[this.state.id,this.state.name,this.props.criteria]);
            this.props.onChanged(this.state.rows);this.clear();
        }catch(e){this.state.error=errorText(e);}
        finally{this.state.busy=false;}
    }
    change(f,operation){
        const doChange=async()=>{
            if(this.state.busy)return;
            this.state.busy=true;this.state.error="";
            try{
                this.state.rows=await this.orm.call(MODEL,"mailbox_favorite_change",[f.id,operation]);
                this.props.onChanged(this.state.rows);if(this.state.id===f.id)this.clear();
            }catch(e){this.state.error=errorText(e);}
            finally{this.state.busy=false;}
        };
        if(operation==="delete")this.dialog.add(ConfirmationDialog,{body:_t("Delete this saved search?"),confirm:doChange});
        else doChange();
    }
}

export class MailSettingsDialog extends Component {
    static template = "steg_mail.MailSettingsDialog";
    static components = { Dialog };
    static props = {close: Function, grouped: Boolean, canConfigure: Boolean, onChange: Function, onConfigure: Function, accounts:Array, folders:Array, canWrite:Boolean, quickAction:String, onLayout:Function};
    setup() { this.state = useState({grouped: this.props.grouped,accounts:[...this.props.accounts],folders:[...this.props.folders],quick:this.props.quickAction}); }
    get title() { return _t("Mail settings"); }
    chooseGrouping(grouped) { this.state.grouped = grouped; }
    moveItem(key,index,delta){
        const rows=this.state[key], next=index+delta;
        if(next>=0&&next<rows.length){const value=rows[index];rows.splice(index,1);rows.splice(next,0,value);}
    }
    save() { this.props.onLayout(this.state.accounts.map(a=>a.id),this.state.folders.map(f=>f.id),this.state.quick);this.props.onChange(this.state.grouped); this.props.close(); }
    configure() { this.props.close(); this.props.onConfigure(); }
}

export class MailTextDialog extends Component {
    static template = "steg_mail.MailTextDialog";
    static components = { Dialog };
    static props = {close: Function, title: String, text: String};
}

export class RemoteSearchDialog extends Component {
    static template = "steg_mail.RemoteSearchDialog";
    static components = { Dialog };
    static props = {close: Function, accounts: Array, accountId: {optional:true}, folderId: {optional:true}, onSearch: Function};
    setup() {
        const account = this.props.accounts.find(a => a.id === this.props.accountId) || this.props.accounts[0];
        this.state = useState({accountId: account?.id, ids: this.props.folderId ? [this.props.folderId] : []});
    }
    get folders() { return this.props.accounts.find(a=>a.id===this.state.accountId)?.folders.filter(f=>f.selectable) || []; }
    changeAccount(ev) { this.state.accountId=Number(ev.target.value); this.state.ids=[]; }
    toggle(id, checked) {
        this.state.ids = checked ? [...new Set([...this.state.ids,id])].slice(0,5) : this.state.ids.filter(v=>v!==id);
    }
    search() { if(this.state.ids.length){this.props.onSearch(this.state.ids); this.props.close();} }
}

export class SyncDialog extends Component {
    static template = "steg_mail.SyncDialog";
    static components = { Dialog };
    static props = {close: Function, account: Object, onChanged: Function};
    setup() {
        this.orm = useService("orm");
        this.state = useState({data:null, busy:false, error:"", result:""});
        onWillStart(()=>this.reload());
    }
    async reload() {
        try { this.state.data=await this.orm.call(MODEL,"mailbox_sync_diagnostics",[this.props.account.id]); }
        catch(e){this.state.error=errorText(e);}
    }
    async sync(folder=false) {
        if(this.state.busy)return;
        this.state.busy=true;this.state.error="";
        try{
            this.state.result=await this.orm.call(MODEL,"mailbox_sync_now",[this.props.account.id,folder]);
            await this.reload();this.props.onChanged();
        }catch(e){this.state.error=errorText(e);}
        finally{this.state.busy=false;}
    }
}
