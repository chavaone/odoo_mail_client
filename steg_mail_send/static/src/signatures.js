/** @odoo-module **/
import { Component, onWillStart, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { Wysiwyg } from "@html_editor/wysiwyg";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { editorConfig } from "@steg_mail_send/rich_editor";

const MODEL="steg.mail.message";
export class SignatureDialog extends Component {
    static template="steg_mail_send.SignatureDialog"; static components={Dialog,Wysiwyg};
    static props={close:Function,accountId:Number,onChanged:Function};
    setup(){
        this.orm=useService("orm");this.dialog=useService("dialog");
        this.state=useState({rows:[],canShare:false,id:false,name:"",html:"<p><br/></p>",personal:true,
            default:false,key:0,busy:false,error:""});
        this.editor=null;
        onWillStart(()=>this.reload());
    }
    get title(){return _t("Signatures");}
    get richConfig(){return editorConfig(this.state.html);}
    onLoad(editor){this.editor=editor;}
    async reload(){
        this.state.busy=true;
        try{this.update(await this.orm.call(MODEL,"compose_signatures",[this.props.accountId]));}
        catch(e){this.state.error=e?.data?.message||e.message;}
        finally{this.state.busy=false;}
    }
    update(result){this.state.rows=result.rows;this.state.canShare=result.can_share;this.props.onChanged(result);}
    edit(s){
        this.editor=null;
        Object.assign(this.state,{id:s.id,name:s.name,html:s.html,personal:s.personal,default:s.default,error:"",key:this.state.key+1});
    }
    clear(){this.edit({id:false,name:"",html:"<p><br/></p>",personal:true,default:false});}
    insertImage(ev){
        const file=ev.target.files?.[0];ev.target.value="";
        if(!file)return;
        if(!["image/png","image/jpeg"].includes(file.type)||file.size>8500){this.state.error=_t("Use a small PNG or JPEG logo (up to 8.5 KB).");return;}
        const reader=new FileReader();
        reader.onload=()=>{
            const html=this.editor?.editable?this.editor.getContent():this.state.html;
            this.editor=null;this.state.html=html+'<p><img src="'+reader.result+'" alt="Logo"/></p>';this.state.key++;
        };
        reader.onerror=()=>{this.state.error=_t("Could not read image.");};
        reader.readAsDataURL(file);
    }
    async save(){
        if(this.state.busy||!this.state.name.trim())return;
        this.state.busy=true;this.state.error="";
        try{
            const html=this.editor?.editable?this.editor.getContent():this.state.html;
            this.update(await this.orm.call(MODEL,"compose_signature_save",[this.props.accountId,this.state.id,
                this.state.name,html,this.state.personal,this.state.default]));
            this.clear();
        }catch(e){this.state.error=e?.data?.message||e.message;}
        finally{this.state.busy=false;}
    }
    archive(s){
        this.dialog.add(ConfirmationDialog,{body:_t("Archive this signature? Existing drafts and scheduled emails keep their saved signature."),confirm:async()=>{
            if(this.state.busy)return;this.state.busy=true;
            try{this.update(await this.orm.call(MODEL,"compose_signature_archive",[this.props.accountId,s.id]));this.clear();}
            catch(e){this.state.error=e?.data?.message||e.message;}
            finally{this.state.busy=false;}
        }});
    }
}
