/** @odoo-module **/

import { Component, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { Dialog } from "@web/core/dialog/dialog";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";

const LINK = "steg.mail.document.link";

export class StegLinkedMailDialog extends Component {
    static template = "steg_mail_chatter.LinkedMailDialog";
    static components = { Dialog };
    static props = { modelName: String, resId: Number, close: Function,
        onChanged: { type: Function, optional: true } };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.state = useState({ rows: [], offset: 0, pageSize: 25, more: false, count: 0, canLink: false,
            allowConversation: false, query: "", scope: "message", results: [],
            busy: false, error: "", searched: false, adding: false });
        this.version = 0;
        onWillStart(() => this.reload());
        onWillUnmount(() => { this.version++; });
    }

    get title() {
        return _t("Linked emails");
    }

    error(error) {
        return error?.data?.message || error?.message || _t("Unexpected error.");
    }

    async reload() {
        const version = ++this.version;
        this.state.busy = true;
        this.state.error = "";
        try {
            const result = await this.orm.call(LINK, "chatter_list", [this.props.modelName, this.props.resId, this.state.offset]);
            if (version !== this.version) return;
            Object.assign(this.state, { rows: result.rows, pageSize: result.page_size, more: result.more,
                count: result.count, canLink: result.can_link, allowConversation: result.conversation });
            if (!result.conversation) this.state.scope = "message";
        } catch (error) {
            if (version === this.version) {
                this.state.rows = [];
                this.state.error = this.error(error);
            }
        } finally {
            if (version === this.version) this.state.busy = false;
        }
    }

    async page(direction) {
        this.state.offset = Math.max(0, this.state.offset + this.state.pageSize * direction);
        await this.reload();
    }

    async openMessage(id) {
        try {
            const action = await this.orm.call("steg.mail.message", "mailbox_open", [id]);
            this.props.close();
            await this.action.doAction(action);
        } catch (error) {
            this.state.error = this.error(error);
        }
    }

    toggleAdding() {
        this.state.adding = !this.state.adding;
        this.state.results = [];
        this.state.searched = false;
        this.state.query = "";
    }

    async searchMessages() {
        if (this.state.query.trim().length < 2) return;
        const version = ++this.version;
        this.state.busy = true;
        this.state.error = "";
        try {
            const result = await this.orm.call(LINK, "chatter_search", [
                this.props.modelName, this.props.resId, this.state.query,
            ]);
            if (version !== this.version) return;
            this.state.results = result;
            this.state.searched = true;
        } catch (error) {
            if (version === this.version) this.state.error = this.error(error);
        } finally {
            if (version === this.version) this.state.busy = false;
        }
    }

    async addMessage(id) {
        if (this.state.busy) return;
        const version = ++this.version;
        this.state.busy = true;
        this.state.error = "";
        try {
            await this.orm.call(LINK, "link_mail", [id, this.props.modelName, this.props.resId, this.state.scope]);
            if (version !== this.version) return;
            this.state.offset = 0;
            this.state.adding = false;
            this.state.results = [];
            this.props.onChanged?.();
            await this.reload();
        } catch (error) {
            if (version === this.version) this.state.error = this.error(error);
        } finally {
            if (version === this.version) this.state.busy = false;
        }
    }

    confirmUnlink(link) {
        this.dialog.add(ConfirmationDialog, {
            body: link.scope === "conversation"
                ? _t("Remove the reference to this entire conversation? No email will be deleted.")
                : _t("Remove this message reference? No email will be deleted."),
            confirm: async () => {
                try {
                    await this.orm.call(LINK, "unlink_mail", [link.id]);
                    this.state.offset = 0;
                    this.props.onChanged?.();
                    await this.reload();
                } catch (error) {
                    this.state.error = this.error(error);
                }
            },
        });
    }
}
