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
        sourceId: { optional: true }, draftId: { optional: true }, onChanged: { type: Function, optional: true } };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.collaborationDialog=useService("dialog");
        this.state = useState({
            accountId: this.props.accountId, mode: this.props.mode, token: draftToken(), draftId: this.props.draftId || false,
            sourceId: this.props.sourceId || false, data: { to: "", cc: "", bcc: "", subject: "", body: "", attachments: [] },
            targets: [], target: false, query: "", busy: false, suggesting: false, error: "", initialized: false,
            editorKey: 0, scheduledAt: "", showSchedule: false, revision: false, signatureNotice: "", signatures: [], legacyEmbedded:false, presenceOthers:[], presenceUnavailable:false,
        });
        this.suggestVersion = 0;
        this.editor = null;
        this.captureSignatureBaseline = true;
        this.signatureBaseline = null;
        this.presenceToken=draftToken();this.presenceTimer=null;this.presenceInFlight=false;this.disposed=false;
        onWillStart(async()=>{await this.initialize();if(this.state.initialized&&this.isReply){await this.checkPresence();if(!this.disposed)this.presenceTimer=setInterval(()=>this.checkPresence(),25000);}});
        onWillDestroy(()=>{
            this.disposed=true;clearInterval(this.presenceTimer);
            if(this.isReply)this.orm.call(MESSAGE,"compose_reply_presence",[this.state.sourceId,this.presenceToken,"leave"]).catch(()=>{});
        });
    }

    get title() {
        return this.state.mode === "reply" ? _t("Reply") : this.state.mode === "reply_all" ? _t("Reply all")
            : this.state.mode === "forward" ? _t("Forward") : _t("New email");
    }
    get richConfig() {
        return editorConfig(this.state.data.body_html || textToHTML(this.state.data.body));
    }
    get timezone() { return user.tz || "UTC"; }
    onEditorLoad(editor) {
        this.editor = editor;
        if (this.captureSignatureBaseline) {
            this.signatureBaseline = this.currentHTML();
            this.captureSignatureBaseline = false;
        }
    }
    currentHTML() {
        return this.editor?.editable ? this.editor.getContent() : (this.state.data.body_html || textToHTML(this.state.data.body));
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
                this.state.legacyEmbedded=!("signature_html" in restored.data)||restored.data.signature_legacy_embedded===true;
                if(this.state.legacyEmbedded){
                    this.state.data.signature_id=0;this.state.data.signature_html="";this.state.data.signature_legacy_embedded=true;
                    this.state.signatureNotice=_t("An older draft may contain an embedded signature. Remove it manually before selecting another signature.");
                }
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
        if (this.state.busy) return;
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
        const apply=()=>{this.state.data.signature_id=row?.id||0;this.state.data.signature_html=row?.html||"";this.state.signatureNotice="";this.state.legacyEmbedded=false;this.state.data.signature_legacy_embedded=false;};
        if(this.state.legacyEmbedded&&row){
            ev.target.value=String(this.state.data.signature_id||0);
            this.collaborationDialog.add(ConfirmationDialog,{body:_t("This older draft may already contain a signature inside the body. Have you removed the old signature manually?"),confirm:apply});
        }else apply();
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
        const files = Array.from(ev.target.files || []);
        if (files.length + this.state.data.attachments.length > 10 || files.reduce((n, f) => n + f.size, 0) + this.attachmentBytes > 5 * 1024 * 1024) {
            this.state.error = _t("Maximum 10 attachments and 5 MB in total.");
            ev.target.value = "";
            return;
        }
        this.state.busy = true;
        try {
            for (const file of files) this.state.data.attachments.push(await readFile(file));
        } catch { this.state.error = _t("Could not read attachment."); }
        finally { this.state.busy = false; ev.target.value = ""; }
    }
    async attachOriginal() {
        if (this.state.busy) return;
        this.state.busy = true;
        try {
            const file = await this.orm.call(MESSAGE, "compose_forward_original", [this.state.accountId, this.state.sourceId]);
            if (this.state.data.attachments.length >= 10 || this.attachmentBytes + Math.ceil(file.data.length * 3 / 4) > 5 * 1024 * 1024) {
                this.state.error = _t("Attachment limit exceeded.");
                return;
            }
            this.state.data.attachments.push(file);
        } catch (error) { this.state.error = errorText(error); }
        finally { this.state.busy = false; }
    }
    removeFile(index) { this.state.data.attachments.splice(index, 1); }

    async save(queue, schedule = false, presenceConfirmed = false) {
        if (this.state.busy || this.state.suggesting || !this.state.initialized) return;
        if(queue&&this.isReply&&!presenceConfirmed){
            this.state.busy=true;
            const ok=await this.checkPresence();
            this.state.busy=false;
            if(this.disposed)return;
            if(!ok||this.state.presenceOthers.length){
                this.collaborationDialog.add(ConfirmationDialog,{body:this.state.presenceOthers.length?
                    _t("Another colleague is composing a reply to this conversation. Send anyway?"):
                    _t("Could not verify simultaneous replies. Send anyway?"),
                    confirm:()=>this.save(queue,schedule,true)});
                return;
            }
        }
        this.state.busy = true;
        this.state.error = "";
        ++this.suggestVersion;
        try {
            if (queue && this.duplicateRecipients) { this.state.error = _t("Remove duplicate addresses across To, Cc and Bcc."); return; }
            if (schedule && !this.state.scheduledAt) { this.state.error = _t("Select a future date and time."); return; }
            this.state.data.body_html = this.currentHTML();
            this.state.data.body = "";
            const target = this.state.target ? { model: this.state.target.model, id: this.state.target.id } : null;
            const result = await this.orm.call(DRAFT, "draft_save", [
                this.state.accountId, this.state.token, this.state.data, this.state.mode, this.state.sourceId, target, queue, schedule ? this.state.scheduledAt : false, this.state.revision,
            ]);
            this.state.draftId = result.id;
            this.state.revision = result.revision;
            const expected = queue ? "queued" : "draft";
            this.notification.add(result.state !== expected ? _t("This email has already changed state. Check Outbox.") :
                schedule ? _t("Email scheduled.") : queue ? _t("Queued for sending; check Outbox for delivery status.") : _t("Draft saved."),
                { type: result.state === expected ? "success" : "info" });
            this.props.onChanged?.();
            this.props.close();
        } catch (error) { this.state.error = errorText(error); }
        finally { this.state.busy = false; }
    }
}

class Outbox extends Component {
    static template = "steg_mail_send.Outbox";
    static components = { Dialog };
    static props = { close: Function, openDraft: Function };
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.state = useState({ rows: [], busy: false, error: "", filter: "all" });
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

patch(StegMailClient.prototype, {
    setup() {
        super.setup(...arguments);
        this.sendDialog = useService("dialog");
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
        return await super.openMessage(id, force);
    },
    openComposer(mode = "new", draftId = false) {
        const source = mode === "new" ? false : this.state.detail?.id;
        const preferred = source ? this.state.detail.account_id : this.state.accountId;
        const account = this.sendAccounts.find(a => a.id === preferred) || (!source && this.sendAccounts[0]);
        if (!account) return;
        this.sendDialog.add(Compose, { accounts: this.sendAccounts, accountId: account.id, mode,
            sourceId: source, draftId, onChanged: () => this.refresh() });
    },
    openOutbox() {
        this.sendDialog.add(Outbox, { openDraft: id => this.openComposer("new", id) });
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
