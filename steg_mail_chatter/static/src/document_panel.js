/** @odoo-module **/

import { useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { StegMailClient } from "@steg_mail/mail_client";

const LINK = "steg.mail.document.link";

patch(StegMailClient.prototype, {
    setup() {
        super.setup(...arguments);
        this.stegDocumentDialog = useService("dialog");
        this.documentPanel = useState({
            open: false, models: [], model: "", scope: "message", query: "", results: [],
            busy: false, error: "", searched: false,
        });
        this.documentRequest = 0;
    },

    async openMessage(id, force = false) {
        this.documentRequest++;
        Object.assign(this.documentPanel, { open: false, models: [], model: "", scope: "message",
            query: "", results: [], busy: false, error: "", searched: false });
        return await super.openMessage(id, force);
    },

    async startDocumentLink() {
        const id = this.state.detail?.id;
        if (!id) return;
        this.documentPanel.open = !this.documentPanel.open;
        if (!this.documentPanel.open || this.documentPanel.models.length) return;
        const version = ++this.documentRequest;
        this.documentPanel.busy = true;
        this.documentPanel.error = "";
        try {
            const models = await this.orm.call(LINK, "mailbox_document_models", [id]);
            if (version === this.documentRequest && this.state.detail?.id === id) {
                this.documentPanel.models = models;
                this.documentPanel.model = models[0]?.model || "";
            }
        } catch (error) {
            if (version === this.documentRequest) this.documentPanel.error = this._error(error);
        } finally {
            if (version === this.documentRequest) this.documentPanel.busy = false;
        }
    },

    changeDocumentModel(event) {
        this.documentRequest++;
        Object.assign(this.documentPanel, { model: event.target.value, scope: "message",
            results: [], query: "", busy: false, error: "", searched: false });
    },

    get documentAllowsConversation() {
        return Boolean(this.documentPanel.models.find(model => model.model === this.documentPanel.model)?.conversation &&
            this.state.detail?.thread_id);
    },

    async searchMailDocuments() {
        const id = this.state.detail?.id;
        if (!id || !this.documentPanel.model || !this.documentPanel.query.trim()) return;
        const version = ++this.documentRequest;
        this.documentPanel.busy = true;
        this.documentPanel.error = "";
        try {
            const results = await this.orm.call(LINK, "mailbox_document_search", [
                id, this.documentPanel.model, this.documentPanel.query,
            ]);
            if (version === this.documentRequest && this.state.detail?.id === id) {
                this.documentPanel.results = results;
                this.documentPanel.searched = true;
            }
        } catch (error) {
            if (version === this.documentRequest) this.documentPanel.error = this._error(error);
        } finally {
            if (version === this.documentRequest) this.documentPanel.busy = false;
        }
    },

    async linkMailDocument(targetId) {
        const id = this.state.detail?.id;
        if (!id || this.documentPanel.busy) return;
        const version = ++this.documentRequest;
        this.documentPanel.busy = true;
        this.documentPanel.error = "";
        try {
            const context = await this.orm.call(LINK, "link_mail", [
                id, this.documentPanel.model, targetId, this.documentPanel.scope,
            ]);
            if (version === this.documentRequest && this.state.detail?.id === id) {
                this.state.detail.document_context = context;
                this.documentPanel.results = [];
                this.documentPanel.query = "";
                this.documentPanel.open = false;
                this.documentPanel.searched = false;
            }
        } catch (error) {
            if (version === this.documentRequest) this.documentPanel.error = this._error(error);
        } finally {
            if (version === this.documentRequest) this.documentPanel.busy = false;
        }
    },

    openMailDocument(link) {
        return this.action.doAction({type: "ir.actions.act_window", res_model: link.model,
            res_id: link.res_id, views: [[false, "form"]], target: "current"});
    },

    confirmUnlinkMailDocument(link) {
        const id = this.state.detail?.id;
        this.stegDocumentDialog.add(ConfirmationDialog, {
            body: link.scope === "conversation"
                ? _t("Remove the reference to this entire conversation? No email will be deleted.")
                : _t("Remove this message reference? No email will be deleted."),
            confirm: async () => {
                try {
                    await this.orm.call(LINK, "unlink_mail", [link.id]);
                    if (this.state.detail?.id === id) {
                        await this.openMessage(id);
                    }
                } catch (error) {
                    if (this.state.detail?.id === id) this.documentPanel.error = this._error(error);
                }
            },
        });
    },
});
