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
