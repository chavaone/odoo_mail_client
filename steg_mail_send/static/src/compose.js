/** @odoo-module **/
import { Component, markup, onWillStart, onWillDestroy, useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { Wysiwyg } from "@html_editor/wysiwyg";
import { user } from "@web/core/user";
import { editorConfig, textToHTML } from "@steg_mail_send/rich_editor";
import { Dialog } from "@web/core/dialog/dialog";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { StegMailClient } from "@steg_mail/mail_client";
import { RecipientField } from "@steg_mail_send/recipient";
import { splitRecipients, addressKey, draftToken } from "@steg_mail_send/recipient_utils";
import { SignatureDialog } from "@steg_mail_send/signatures";

const MESSAGE = "steg.mail.message";
const DRAFT = "steg.mail.outbox";

function errorText(error) {
    return error?.data?.message || error?.message || _t("Unexpected error.");
}
function readFile(file) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve({ name: file.name, data: String(reader.result).split(",")[1] });
        reader.onerror = reject;
        reader.readAsDataURL(file);
    });
}

export class Compose extends Component {
    static template = "steg_mail_send.Compose";
    static components = { Dialog, Wysiwyg, RecipientField };
    static props = { close: Function, accounts: Array, accountId: Number, mode: String,
        sourceId: { optional: true }, draftId: { optional: true }, onChanged: { type: Function, optional: true }, onUndo: {type:Function,optional:true} };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.collaborationDialog=useService("dialog");
        this.state = useState({
            accountId: this.props.accountId, mode: this.props.mode, token: draftToken(), draftId: this.props.draftId || false,
            sourceId: this.props.sourceId || false, data: { to: "", cc: "", bcc: "", subject: "", body: "", attachments: [] },
            targets: [], target: false, query: "", busy: false, suggesting: false, error: "", initialized: false,
            minimized:false, saving:false, autosaveError:"", savedAt:"", editorKey: 0, scheduledAt: "", showSchedule: false, revision: false, signatureNotice: "", signatures: [], presenceOthers:[], presenceUnavailable:false,
        });
        this.suggestVersion = 0;
        this.editor = null;
        this.presenceToken=draftToken();this.presenceTimer=null;this.presenceInFlight=false;this.disposed=false;
        this.lastSaved=null;this.autosaveTimer=null;this.fileVersion=0;this.restoredScheduled=false;
        onWillStart(async()=>{
            await this.initialize();
            if(this.state.initialized){
                this.restoredScheduled=!!this.state.scheduledAt;
                if(this.isReply){await this.checkPresence();if(!this.disposed)this.presenceTimer=setInterval(()=>this.checkPresence(),25000);}
                if(!this.disposed)this.autosaveTimer=setInterval(()=>this.autoSave(),12000);
            }
        });
        onWillDestroy(()=>{
            this.disposed=true;clearInterval(this.presenceTimer);clearInterval(this.autosaveTimer);
            if(this.isReply)this.orm.call(MESSAGE,"compose_reply_presence",[this.state.sourceId,this.presenceToken,"leave"]).catch(()=>{});
        });
    }

    get title() {
        return this.state.mode === "reply" ? _t("Reply") : this.state.mode === "reply_all" ? _t("Reply all")
            : this.state.mode === "forward" ? _t("Forward") : _t("New email");
    }
    get richConfig() {
        return editorConfig(this.editorHTML(this.state.data.body_html || textToHTML(this.state.data.body)));
    }
    get timezone() { return user.tz || "UTC"; }
    onEditorLoad(editor) {
        this.editor = editor;
        if(this.lastSaved===null)this.lastSaved=this.draftFingerprint();
    }
    currentHTML() {
        return this.editor?.editable ? this.editor.getContent() : (this.state.data.body_html || textToHTML(this.state.data.body));
    }
    editorHTML(html) {
        // Only our own validated inline file records are shown as data URLs.
        return (html||"").replace(/src="cid:(steg-[a-f0-9]{32}@inline)"/g, (original,cid)=>{
            const file=this.state.data.attachments.find(f=>f.cid===cid);
            return file ? 'src="data:'+file.mimetype+';base64,'+file.data+'"' : original;
        });
    }
    serializedHTML() {
        const node=document.createElement("template");
        node.innerHTML=this.currentHTML();
        for(const img of node.content.querySelectorAll("img")){
            const file=this.state.data.attachments.find(f=>f.cid&&("data:"+f.mimetype+";base64,"+f.data===img.getAttribute("src")||"cid:"+f.cid===img.getAttribute("src")));
            if(file)img.setAttribute("src","cid:"+file.cid);
            else img.remove();
        }
        return node.innerHTML;
    }
    draftData(){return {...this.state.data,body:"",body_html:this.serializedHTML()};}
    draftFingerprint(){
        const data=this.draftData();
        return JSON.stringify({...data,attachments:data.attachments.map(f=>[f.name,f.cid,f.data.length]),fileVersion:this.fileVersion,
            account:this.state.accountId,target:this.state.target?.id||false,targetModel:this.state.target?.model||false});
    }
    get attachmentLimitBytes(){return (this.account?.attachment_limit_mb||5)*1024*1024;}
    toggleMinimize(){this.state.minimized=!this.state.minimized;}
    async autoSave(){
        if(this.disposed||this.state.busy||this.state.saving||this.state.suggesting||!this.state.initialized||this.restoredScheduled||!this.editor)return;
        const fingerprint=this.draftFingerprint();
        if(this.lastSaved===null){this.lastSaved=fingerprint;return;}
        if(fingerprint===this.lastSaved)return;
        this.state.saving=true;
        try{
            const data=this.draftData(), target=this.state.target?{model:this.state.target.model,id:this.state.target.id}:null;
            const result=await this.orm.call(DRAFT,"draft_save",[this.state.accountId,this.state.token,data,this.state.mode,this.state.sourceId,target,false,false,this.state.revision]);
            if(this.disposed)return;
            if(result.state!=="draft")throw new Error(_t("This draft has changed state. Reopen it from Outbox."));
            this.state.draftId=result.id;this.state.revision=result.revision;this.lastSaved=fingerprint;
            this.state.autosaveError="";this.state.savedAt=new Date().toLocaleTimeString();
        }catch(e){if(!this.disposed)this.state.autosaveError=errorText(e);}
        finally{if(!this.disposed)this.state.saving=false;}
    }
    closeComposer(){
        if(this.state.busy||this.state.saving)return;
        if(!this.state.initialized||this.lastSaved===this.draftFingerprint()){this.props.close();return;}
        if(this.restoredScheduled){
            this.collaborationDialog.add(ConfirmationDialog,{body:_t("Discard unsaved changes to this scheduled email?"),confirm:()=>this.props.close()});
        }else this.save(false);
    }
    replaceHTML(value) {
        // The old editor may remain mounted until OWL patches the keyed child.
        // Never allow save/currentHTML to read the old content during that gap.
        this.editor = null;
        this.state.data.body_html = value;
        this.state.data.body = "";
        this.state.editorKey++;
    }
    toggleSchedule() { this.state.showSchedule = !this.state.showSchedule; }
    get account() { return this.props.accounts.find(a => a.id === this.state.accountId); }
    get attachmentBytes() { return this.state.data.attachments.reduce((n, a) => n + Math.ceil(a.data.length * 3 / 4), 0); }

    async initialize() {
        this.state.busy = true;
        try {
            if (this.state.draftId) {
                const restored = await this.orm.call(DRAFT, "draft_read", [this.state.draftId]);
                Object.assign(this.state, { accountId: restored.account_id, token: restored.token, data: restored.data,
                    mode: restored.mode, sourceId: restored.source_id, target: restored.target, revision: restored.revision,
                    scheduledAt: restored.scheduled_at || "", showSchedule: !!restored.scheduled_at });
                if (restored.target) this.state.targets = [restored.target];
                const options=await this.orm.call(MESSAGE,"compose_signatures",[this.state.accountId]);
                this.state.signatures=options.rows;
            } else {
                const defaults = await this.orm.call(MESSAGE, "compose_defaults", [
                    this.state.accountId, this.state.mode, this.state.sourceId,
                ]);
                Object.assign(this.state, { data: defaults.data, sourceId: defaults.source_id, targets: defaults.targets });
                this.state.signatures=defaults.signatures.rows;
                if (defaults.targets.length === 1) this.state.target = defaults.targets[0];
            }
            this.state.initialized = true;
        } catch (error) { this.state.error = errorText(error); }
        finally { this.state.busy = false; }
    }

    async changeAccount(ev) {
        if (this.state.busy||this.state.saving||this.state.draftId) return;
        const nextId = Number(ev.target.value);
        if (nextId === this.state.accountId || !this.props.accounts.some(a => a.id === nextId)) return;
        const originalId = this.state.accountId;
        this.state.busy = true;
        this.state.error = "";
        this.state.suggesting = false;
        ++this.suggestVersion;
        try {
            const options=await this.orm.call(MESSAGE,"compose_signatures",[nextId]);
            this.state.accountId = nextId;
            this.state.target = false;
            this.state.targets = [];
            this.suppressed = false;
            this.state.signatures=options.rows;
            this.state.data.signature_id=options.default_id;
            this.state.data.signature_html=options.default_html;
            this.state.signatureNotice=_t("Mailbox changed. The message body was preserved and the mailbox signature was updated.");
        } catch (error) {
            ev.target.value = String(originalId);
            this.state.error = errorText(error);
        } finally { this.state.busy = false; }
        if (this.state.accountId === nextId) await this.suggestTargets();
    }

    get isReply(){return ["reply","reply_all"].includes(this.state.mode)&&!!this.state.sourceId;}
    get signaturePreview(){return markup(this.state.data.signature_html||"");}
    get signatureMissing(){return !!this.state.data.signature_id&&!this.state.signatures.some(s=>s.id===this.state.data.signature_id);}
    selectSignature(ev){
        const id=Number(ev.target.value);
        if(id===this.state.data.signature_id)return;
        const row=this.state.signatures.find(s=>s.id===id);
        this.state.data.signature_id = row?.id || 0;
        this.state.data.signature_html = row?.html || "";
        this.state.signatureNotice = "";
    }
    openSignatures(){
        this.collaborationDialog.add(SignatureDialog,{accountId:this.state.accountId,onChanged:options=>{this.state.signatures=options.rows;}});
    }
    async checkPresence(){
        if(!this.isReply||this.disposed)return true;
        if(this.presenceInFlight)return false;
        this.presenceInFlight=true;
        try{
            const result=await this.orm.call(MESSAGE,"compose_reply_presence",[this.state.sourceId,this.presenceToken,"ping"]);
            if(!this.disposed){this.state.presenceOthers=result.others;this.state.presenceUnavailable=false;}
            return true;
        }catch(e){if(!this.disposed)this.state.presenceUnavailable=true;return false;}
        finally{this.presenceInFlight=false;}
    }

    changeRecipient(field, value) {
        if (field !== "to") { this.state.data[field] = value; return; }
        if (this.state.data.to === value) return;
        this.state.data.to = value;
        this.state.targets = [];
        this.state.target = false;
        this.suggestVersion++;
        this.state.suggesting = false;
        this.suppressed = false;
    }

    get duplicateRecipients() {
        const seen = new Set();
        for (const key of ["to","cc","bcc"]) {
            for (const address of new Set(splitRecipients(this.state.data[key] || "").map(addressKey).filter(Boolean))) {
                if (seen.has(address)) return true;
                seen.add(address);
            }
        }
        return false;
    }

    async suggestTargets() {
        const request = ++this.suggestVersion;
        if (!this.account?.can_publish) {
            this.state.targets = [];
            this.state.target = false;
            this.state.suggesting = false;
            return;
        }
        this.state.suggesting = true;
        try {
            const targets = await this.orm.call(MESSAGE, "compose_targets", [
                this.state.accountId, this.state.data.to, this.state.sourceId,
            ]);
            if (request !== this.suggestVersion) return;
            this.state.targets = targets;
            // Do not silently retain a previous automatic recipient when To changes.
            if (!this.state.target && !this.suppressed) this.state.target = targets.length === 1 ? targets[0] : false;
        } catch (error) { if (request === this.suggestVersion) this.state.error = errorText(error); }
        finally { if (request === this.suggestVersion) this.state.suggesting = false; }
    }

    async searchDocuments() {
        if (this.state.query.trim().length < 2) return;
        const request = ++this.suggestVersion;
        this.state.suggesting = true;
        try {
            const targets = await this.orm.call(MESSAGE, "compose_document_search", [this.state.accountId, this.state.query]);
            if (request === this.suggestVersion) this.state.targets = targets;
        } catch (error) { this.state.error = errorText(error); }
        finally { if (request === this.suggestVersion) this.state.suggesting = false; }
    }

    chooseTarget(target) { this.state.target = target; this.suppressed = false; }
    clearTarget() { this.state.target = false; this.suppressed = true; }
    async addFiles(ev) {
        await this.addFileList(Array.from(ev.target.files||[]));
        ev.target.value="";
    }
    async addFileList(files, inline=false){
        if(this.state.busy||this.state.saving||!files.length)return;
        const supported=["image/png","image/jpeg","image/gif","image/webp"];
        if(inline&&files.some(f=>!supported.includes(f.type))){this.state.error=_t("Choose PNG, JPEG, GIF or WebP images.");return;}
        if(files.length+this.state.data.attachments.length>10||files.reduce((n,f)=>n+f.size,0)+this.attachmentBytes>this.attachmentLimitBytes){
            this.state.error=_t("Attachment limit exceeded (10 files or mailbox size limit).");return;
        }
        this.state.busy=true;this.state.error="";
        try{
            const newImages=[];
            for(const file of files){
                const data=await readFile(file);
                if(inline){data.cid="steg-"+draftToken().replaceAll("-","")+"@inline";data.mimetype=file.type;newImages.push(data);}
                this.state.data.attachments.push(data);this.fileVersion++;
            }
            if(newImages.length){
                const current=this.currentHTML();
                this.replaceHTML(current+newImages.map(f=>'<p><img src="cid:'+f.cid+'" alt="Image"/></p>').join(""));
            }
        }catch{this.state.error=_t("Could not read attachment.");}
        finally{this.state.busy=false;}
    }
    async insertImages(ev){await this.addFileList(Array.from(ev.target.files||[]),true);ev.target.value="";}
    pasteImages(ev){
        const files=Array.from(ev.clipboardData?.files||[]).filter(f=>f.type.startsWith("image/"));
        if(files.length){ev.preventDefault();ev.stopPropagation();return this.addFileList(files,true);}
    }
    dragFiles(ev){if(Array.from(ev.dataTransfer?.types||[]).includes("Files"))ev.preventDefault();}
    dropFiles(ev){
        const files=Array.from(ev.dataTransfer?.files||[]);
        if(files.length){ev.preventDefault();ev.stopPropagation();return this.addFileList(files);}
    }
    async attachOriginal() {
        if (this.state.busy||this.state.saving) return;
        this.state.busy = true;
        try {
            const file = await this.orm.call(MESSAGE, "compose_forward_original", [this.state.accountId, this.state.sourceId]);
            if (this.state.data.attachments.length >= 10 || this.attachmentBytes + Math.ceil(file.data.length * 3 / 4) > this.attachmentLimitBytes) {
                this.state.error = _t("Attachment limit exceeded.");
                return;
            }
            this.state.data.attachments.push(file);this.fileVersion++;
        } catch (error) { this.state.error = errorText(error); }
        finally { this.state.busy = false; }
    }
    removeFile(index) {
        const file=this.state.data.attachments[index];
        if(file?.cid){
            const node=document.createElement("template");node.innerHTML=this.currentHTML();
            for(const img of node.content.querySelectorAll("img"))if(["cid:"+file.cid,"data:"+file.mimetype+";base64,"+file.data].includes(img.getAttribute("src")))img.remove();
            this.replaceHTML(node.innerHTML);
        }
        this.state.data.attachments.splice(index,1);this.fileVersion++;
    }

    async save(queue, schedule = false, presenceConfirmed = false, warningsConfirmed = false) {
        if (this.state.busy || this.state.saving || this.state.suggesting || !this.state.initialized) return;
        if(queue&&!warningsConfirmed){
            const missing=!this.state.data.attachments.length&&/\b(adjunt[oa]s?|ad[xj]unt[oa]s?|anex[oa]s?|attach(?:ed|ment|ments)?|acheg[oa]s?)\b/i.test(this.currentHTML().replace(/<[^>]*>/g," "));
            const domain=(this.account?.email||"").split("@").pop().toLowerCase();
            const external=this.account?.warn_external&&["to","cc","bcc"].some(k=>splitRecipients(this.state.data[k]||"").map(addressKey).some(a=>a&&a.split("@").pop()!==domain));
            if(missing||external){
                const warnings=[missing?_t("The message mentions an attachment, but no file is attached."):"",external?_t("Some recipients are outside the mailbox domain."):""].filter(Boolean);
                this.collaborationDialog.add(ConfirmationDialog,{body:warnings.join(" ")+ " "+_t("Send anyway?"),confirm:()=>this.save(queue,schedule,presenceConfirmed,true)});
                return;
            }
        }
        if(queue&&this.isReply&&!presenceConfirmed){
            this.state.busy=true;
            const ok=await this.checkPresence();
            this.state.busy=false;
            if(this.disposed)return;
            if(!ok||this.state.presenceOthers.length){
                this.collaborationDialog.add(ConfirmationDialog,{body:this.state.presenceOthers.length?
                    _t("Another colleague is composing a reply to this conversation. Send anyway?"):
                    _t("Could not verify simultaneous replies. Send anyway?"),
                    confirm:()=>this.save(queue,schedule,true,warningsConfirmed)});
                return;
            }
        }
        this.state.busy = true;
        this.state.error = "";
        ++this.suggestVersion;
        try {
            if (queue && this.duplicateRecipients) { this.state.error = _t("Remove duplicate addresses across To, Cc and Bcc."); return; }
            if (schedule && !this.state.scheduledAt) { this.state.error = _t("Select a future date and time."); return; }
            const data=this.draftData();
            const target = this.state.target ? { model: this.state.target.model, id: this.state.target.id } : null;
            const result = await this.orm.call(DRAFT, "draft_save", [
                this.state.accountId, this.state.token, data, this.state.mode, this.state.sourceId, target, queue, schedule ? this.state.scheduledAt : false, this.state.revision,
            ]);
            this.state.draftId = result.id;
            this.state.revision = result.revision;
            const expected = queue ? "queued" : "draft";
            const undo=queue&&!schedule&&result.state==="queued"&&(this.account?.undo_seconds||0)>0;
            const options={ type: result.state === expected ? "success" : "info" };
            if(undo){options.autocloseDelay=this.account.undo_seconds*1000;options.buttons=[{name:_t("Undo send"),primary:true,onClick:async()=>{
                try {const id=await this.orm.call(DRAFT,"draft_undo",[result.id]);this.props.onUndo?.(id);this.notification.add(_t("Sending cancelled; draft restored."),{type:"success"});}
                catch(e){this.notification.add(errorText(e),{type:"warning"});}
            }}];}
            this.notification.add(result.state !== expected ? _t("This email has already changed state. Check Outbox.") :
                schedule ? _t("Email scheduled.") : queue ? _t("Queued for sending; check Outbox for delivery status.") : _t("Draft saved."),
                options);
            this.props.onChanged?.();
            this.props.close();
        } catch (error) { this.state.error = errorText(error); }
        finally { this.state.busy = false; }
    }
}

class Outbox extends Component {
    static template = "steg_mail_send.Outbox";
    static components = { Dialog };
    static props = { close: Function, openDraft: Function, initialFilter:{optional:true} };
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.state = useState({ rows: [], busy: false, error: "", filter: this.props.initialFilter || "all" });
        onWillStart(() => this.reload());
    }
    async reload() {
        this.state.busy = true; this.state.error = "";
        try { this.state.rows = await this.orm.call(DRAFT, "draft_list", []); }
        catch (error) { this.state.error = errorText(error); }
        finally { this.state.busy = false; }
    }
    edit(id) { this.props.close(); this.props.openDraft(id); }
    cancel(id) {
        this.dialog.add(ConfirmationDialog, {
            body: _t("Cancel this draft or queued email? An already claimed email cannot be cancelled."),
            confirm: async () => {
                try { await this.orm.call(DRAFT, "draft_cancel", [id]); await this.reload(); }
                catch (error) { this.state.error = errorText(error); }
            },
        });
    }
    get filteredRows() { return this.state.filter === "all" ? this.state.rows : this.state.rows.filter(row => row.state === this.state.filter); }
    label(state) {
        const labels = {draft:_t("Draft"),scheduled:_t("Scheduled"),queued:_t("Queued"),sending:_t("Sending / verify if interrupted"),
            sent:_t("Sent"),partial:_t("Partially accepted"),failed:_t("Failed"),uncertain:_t("Uncertain – verify before retry"),
            cancelled:_t("Cancelled")};
        return labels[state] || state;
    }
    async openMessage(id) {
        try {
            const action = await this.orm.call(MESSAGE, "mailbox_open", [id]);
            this.props.close();
            await this.action.doAction(action);
        } catch (error) { this.state.error = errorText(error); }
    }
}

patch(StegMailClient, {components:{...StegMailClient.components, Compose}});

patch(StegMailClient.prototype, {
    setup() {
        super.setup(...arguments);
        this.sendDialog = useService("dialog");
        this.composers=useState([]);
        this.autoReadPending=new Map();
        this.imapEdit = useState({ locationId: false, destinationId: false, busy: false, error: "" });
    },
    get sendAccounts() { return this.state.accounts.filter(a => a.can_send); },
    get currentRemoteLocation() {
        const locs = this.state.detail?.locations || [];
        return locs.find(l => l.id === this.imapEdit.locationId) || (locs.length === 1 ? locs[0] : null);
    },
    get moveFolders() {
        const acc = this.state.accounts.find(a => a.id === this.state.detail?.account_id);
        return (acc?.folders || []).filter(f => f.selectable && f.id !== this.currentRemoteLocation?.folder_id);
    },
    async openMessage(id, force = false) {
        Object.assign(this.imapEdit, { locationId: false, destinationId: false, busy: false, error: "" });
        await super.openMessage(id, force);
        const detail=this.state.detail;
        const account=this.state.accounts.find(a=>a.id===detail?.account_id);
        if(force||!detail||!account?.auto_read||detail.id!==id)return;
        const folder=this.state.remote?(this.state.remoteFolders.length===1?this.state.remoteFolders[0]:false):this.state.folderId;
        const locs=(detail.locations||[]).filter(l=>!folder||l.folder_id===folder);
        if(locs.length!==1||locs[0].seen||(this.autoReadPending.get(locs[0].id)||0)>Date.now()-60000)return;
        this.autoReadPending.set(locs[0].id,Date.now());
        try{
            const result=await this.orm.call(MESSAGE,"mailbox_bulk_enqueue",[[id],"Seen",true,locs[0].folder_id]);
            if(!result.queued)this.autoReadPending.delete(locs[0].id);
        }catch{this.autoReadPending.delete(locs[0].id);}

    },
    openComposer(mode = "new", draftId = false) {
        const source = mode === "new" ? false : this.state.detail?.id;
        const preferred = source ? this.state.detail.account_id : this.state.accountId;
        const account = this.sendAccounts.find(a => a.id === preferred) || (!source && this.sendAccounts[0]);
        if (!account) return;
        if(draftId&&this.composers.some(c=>c.draftId===draftId))return;
        if(this.composers.length>=3){this.notification.add(_t("Close or save one of the three open composers first."),{type:"warning"});return;}
        this.composers.push({key:draftToken(),accounts:this.sendAccounts,accountId:account.id,mode,sourceId:source,draftId});
    },
    closeComposer(key){const i=this.composers.findIndex(c=>c.key===key);if(i>=0)this.composers.splice(i,1);},
    openOutbox(filter="all") {
        this.sendDialog.add(Outbox, {initialFilter:filter, openDraft: id => this.openComposer("new", id) });
    },
    selectImapLocation(ev) {
        this.imapEdit.locationId = Number(ev.target.value);
        this.imapEdit.destinationId = false;
    },
    selectDestination(ev) { this.imapEdit.destinationId = Number(ev.target.value); },
    async changeImap(op, value) {
        const id = this.state.detail?.id, loc = this.currentRemoteLocation;
        if (!id || !loc || this.imapEdit.busy) return;
        this.imapEdit.busy = true; this.imapEdit.error = "";
        try {
            const detail = await this.orm.call(MESSAGE, "mailbox_imap_edit", [id, loc.id, op, value]);
            if (this.state.detail?.id === id) {
                this.state.detail = detail;
                this.imapEdit.locationId = false;
                this.imapEdit.destinationId = false;
                await this.loadList();
            }
        } catch (error) { if (this.state.detail?.id === id) this.imapEdit.error = errorText(error); }
        finally { this.imapEdit.busy = false; }
    },
    confirmMove() {
        if (!this.imapEdit.destinationId) return;
        this.sendDialog.add(ConfirmationDialog, { body: _t("Move this remote location to the selected folder? The destination will appear after synchronization."),
            confirm: () => this.changeImap("MOVE", this.imapEdit.destinationId) });
    },
});
