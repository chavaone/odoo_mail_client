/** @odoo-module **/

import { useEffect, useState, onWillUnmount } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { Chatter } from "@mail/chatter/web_portal/chatter";
import { StegLinkedMailDialog } from "@steg_mail_chatter/chatter_dialog";

patch(Chatter.prototype, {
    setup() {
        super.setup(...arguments);
        this.stegChatterORM = useService("orm");
        this.stegChatterDialog = useService("dialog");
        this.stegChatter = useState({ visible: false, count: 0 });
        this.stegChatterVersion = 0;
        useEffect(() => {
            this.refreshStegChatter();
            return () => { this.stegChatterVersion++; };
        }, () => [this.props.threadModel, this.props.threadId]);
        onWillUnmount(() => { this.stegChatterVersion++; });
    },

    async refreshStegChatter() {
        const model = this.props.threadModel;
        const id = Number(this.props.threadId);
        const version = ++this.stegChatterVersion;
        this.stegChatter.visible = false;
        this.stegChatter.count = 0;
        if (!model || !Number.isInteger(id) || id <= 0) return;
        try {
            const info = await this.stegChatterORM.call("steg.mail.document.link", "chatter_summary", [model, id]);
            if (version !== this.stegChatterVersion) return;
            this.stegChatter.visible = info.visible;
            this.stegChatter.count = info.count;
        } catch {
            // Do not break the native chatter if the mail feature is unavailable.
            if (version === this.stegChatterVersion) this.stegChatter.visible = false;
        }
    },

    openStegChatterMail() {
        const modelName = this.props.threadModel;
        const resId = Number(this.props.threadId);
        if (!this.stegChatter.visible || !modelName || !Number.isInteger(resId) || resId <= 0) return;
        this.stegChatterDialog.add(StegLinkedMailDialog, {
            modelName, resId,
            onChanged: () => {
                if (this.props.threadModel === modelName && Number(this.props.threadId) === resId) {
                    this.refreshStegChatter();
                }
            },
        });
    },
});
