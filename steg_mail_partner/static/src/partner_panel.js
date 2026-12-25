/** @odoo-module **/

import { useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { StegMailClient } from "@steg_mail/mail_client";

const MODEL = "steg.mail.message";

patch(StegMailClient.prototype, {
    setup() {
        super.setup(...arguments);
        this.partnerPanel = useState({ query: "", results: [], busy: false, error: "", searched: false });
        this.partnerRequest = 0;
    },

    async openMessage(id, force = false) {
        this.partnerRequest++;
        Object.assign(this.partnerPanel, { query: "", results: [], busy: false, error: "", searched: false });
        return await super.openMessage(id, force);
    },

    async searchMailPartners() {
        const id = this.state.detail?.id;
        if (!id || this.partnerPanel.query.trim().length < 2) {
            return;
        }
        const version = ++this.partnerRequest;
        this.partnerPanel.busy = true;
        this.partnerPanel.error = "";
        try {
            const results = await this.orm.call(MODEL, "mailbox_partner_search", [id, this.partnerPanel.query]);
            if (version === this.partnerRequest && this.state.detail?.id === id) {
                this.partnerPanel.results = results;
                this.partnerPanel.searched = true;
            }
        } catch (error) {
            if (version === this.partnerRequest) this.partnerPanel.error = this._error(error);
        } finally {
            if (version === this.partnerRequest) this.partnerPanel.busy = false;
        }
    },

    async changeMailPartner(partnerId, unlink = false) {
        const id = this.state.detail?.id;
        if (!id || this.partnerPanel.busy) return;
        const version = ++this.partnerRequest;
        this.partnerPanel.busy = true;
        this.partnerPanel.error = "";
        try {
            const context = await this.orm.call(MODEL, unlink ? "mailbox_partner_unlink" : "mailbox_partner_link", [id, partnerId]);
            if (version === this.partnerRequest && this.state.detail?.id === id) {
                this.state.detail.partner_context = context;
                this.partnerPanel.results = [];
                this.partnerPanel.query = "";
                this.partnerPanel.searched = false;
            }
        } catch (error) {
            if (version === this.partnerRequest) this.partnerPanel.error = this._error(error);
        } finally {
            if (version === this.partnerRequest) this.partnerPanel.busy = false;
        }
    },

    openMailPartner(id, model = "res.partner") {
        return this.action.doAction({type: "ir.actions.act_window", res_model: model, res_id: id,
            views: [[false, "form"]], target: "current"});
    },

    async openPartnerMailHistory(id) {
        try {
            const action = await this.orm.call(MODEL, "mailbox_partner_history", [this.state.detail.id, id]);
            return await this.action.doAction(action);
        } catch (error) {
            this.partnerPanel.error = this._error(error);
        }
    },
});
