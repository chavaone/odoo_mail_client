/** @odoo-module **/
import { Component, markup, onWillStart, useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { Dialog } from "@web/core/dialog/dialog";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { useService } from "@web/core/utils/hooks";
import { Wysiwyg } from "@html_editor/wysiwyg";
import { _t } from "@web/core/l10n/translation";
import { editorConfig } from "@steg_mail_send/rich_editor";
import { Compose } from "@steg_mail_send/compose";

const MODEL = "steg.mail.template";
const empty = () => ({ id: false, name: "", category: "", scope: "personal", subject: "", body_html: "<p><br/></p>", can_edit: true });

class TemplateDialog extends Component {
    static template = "steg_mail_template.TemplateDialog";
    static components = { Dialog, Wysiwyg };
    static props = { close: Function, accountId: Number, to: String, onApply: Function, current: Object };
    setup() {
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.state = useState({ rows: [], canShare: false, variables: [], editing: false, value: empty(),
            preview: false, query: "", busy: false, error: "", key: 0 });
        this.editor = null;
        onWillStart(() => this.reload());
    }
    get filteredRows() {
        const q = this.state.query.toLowerCase();
        return this.state.rows.filter(row => (row.name + " " + row.category + " " + row.scope).toLowerCase().includes(q));
    }
    get richConfig() { return editorConfig(this.state.value.body_html); }
    get previewHTML() { return markup(this.state.preview?.body_html || ""); }
    onLoad(editor) { this.editor = editor; }
    async reload() {
        this.state.busy = true; this.state.error = "";
        try {
            const result = await this.orm.call(MODEL, "template_list", [this.props.accountId]);
            this.state.rows = result.rows;
            this.state.canShare = result.can_share;
            this.state.variables = await this.orm.call(MODEL, "template_variables", [this.props.accountId, this.props.to]);
        } catch (e) { this.state.error = e?.data?.message || e.message || _t("Unexpected error."); }
        finally { this.state.busy = false; }
    }
    newTemplate(fromCurrent = false) {
        this.state.value = empty();
        if (fromCurrent) {
            this.state.value.subject = this.props.current.subject || "";
            this.state.value.body_html = this.props.current.body_html || "<p><br/></p>";
        }
        this.state.editing = true; this.state.preview = false; this.state.key++;
    }
    async edit(row) {
        this.state.busy = true; this.state.error = "";
        try {
            this.state.value = await this.orm.call(MODEL, "template_read", [this.props.accountId, row.id]);
            this.state.editing = true; this.state.preview = false; this.state.key++;
        } catch (e) { this.state.error = e?.data?.message || e.message; }
        finally { this.state.busy = false; }
    }
    back() { this.state.editing = false; this.state.preview = false; this.state.error = ""; }
    async save() {
        if (this.state.busy) return;
        this.state.busy = true; this.state.error = "";
        try {
            const v = {...this.state.value, body_html: this.editor?.editable ? this.editor.getContent() : this.state.value.body_html};
            await this.orm.call(MODEL, "template_save", [this.props.accountId, v.id, v]);
            this.state.editing = false;
            await this.reload();
        } catch (e) { this.state.error = e?.data?.message || e.message || _t("Unexpected error."); }
        finally { this.state.busy = false; }
    }
    remove(row) {
        this.dialog.add(ConfirmationDialog, { body: _t("Delete this template? Already sent emails are unaffected."),
            confirm: async () => {
                try { await this.orm.call(MODEL, "template_delete", [this.props.accountId, row.id]); await this.reload(); }
                catch (e) { this.state.error = e?.data?.message || e.message; }
            } });
    }
    async preview(row) {
        this.state.busy = true; this.state.error = "";
        try { this.state.preview = await this.orm.call(MODEL, "template_render", [this.props.accountId, row.id, this.props.to]); }
        catch (e) { this.state.error = e?.data?.message || e.message; }
        finally { this.state.busy = false; }
    }
    apply() {
        if (!this.state.preview || this.state.preview.missing.length) return;
        this.props.onApply(this.state.preview);
        this.props.close();
    }
}

patch(Compose.prototype, {
    setup() { super.setup(...arguments); this.templateDialog = useService("dialog"); },
    openTemplates() {
        this.templateDialog.add(TemplateDialog, {
            accountId: this.state.accountId, to: this.state.data.to,
            current: {subject: this.state.data.subject, body_html: this.currentHTML()},
            onApply: result => {
                // Inserting a response prepends it, preserving the existing
                // signature, quoted thread and draft content.
                const current = this.currentHTML();
                if (result.subject && (!this.state.data.subject || this.state.mode === "new")) this.state.data.subject = result.subject;
                this.replaceHTML(result.body_html + "<p><br/></p>" + current);
            },
        });
    },
});
