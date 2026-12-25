/** @odoo-module **/
import { Component, onWillStart, useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { registry } from "@web/core/registry";
import { browser } from "@web/core/browser/browser";
import { user } from "@web/core/user";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { StegMailClient } from "@steg_mail/mail_client";

const PREF = "steg.mail.notify.preference";
const NOTICE = "steg.mail.notify.notice";

registry.category("services").add("steg_mail_notifications", {
    dependencies: ["orm", "notification", "action", "bus_service"],
    start(env, { orm, notification, action, bus_service: bus }) {
        let busy = false;
        let debounce = null;
        async function consume() {
            if (busy) return;
            busy = true;
            try {
                const rows = await orm.call(NOTICE, "notification_consume", []);
                for (const row of rows) {
                    const close = notification.add(_t("%s new emails", row.count), {
                        title: row.name, type: "info", sticky: false, autocloseDelay: 10000,
                        buttons: [{ name: _t("Open mailbox"), primary: true, onClick: async () => {
                            try {
                                const target = await orm.call(PREF, "notification_open", [row.account_id]);
                                close();
                                await action.doAction(target);
                            } catch { close(); }
                        } }],
                    });
                }
            } catch {
                // A failed bus/RPC does not interfere with other Odoo applications.
            } finally { busy = false; }
        }
        function wake() {
            if (debounce) browser.clearTimeout(debounce);
            debounce = browser.setTimeout(() => { debounce = null; consume(); }, 600);
        }
        user.hasGroup("steg_mail.group_steg_mail_user").then(allowed => {
            if (!allowed) return;
            bus.subscribe("steg_mail_notify/new", wake);
            bus.start().catch(() => {});
            // Durable queue and slow fallback also handle interrupted websockets.
            consume();
            browser.setInterval(consume, 60000);
        }).catch(() => {});
        return {};
    },
});

class Preferences extends Component {
    static template = "steg_mail_notify.Preferences";
    static components = { Dialog };
    static props = { close: Function };
    setup() {
        this.orm = useService("orm");
        this.state = useState({ rows: [], busy: false, error: "" });
        onWillStart(async () => {
            try { this.state.rows = await this.orm.call(PREF, "notification_preferences", []); }
            catch (e) { this.state.error = e?.data?.message || e.message; }
        });
    }
    get title() { return _t("Mailbox notification preferences"); }
    async toggle(row, ev) {
        this.state.busy = true; this.state.error = "";
        const enabled = ev.target.checked;
        try {
            await this.orm.call(PREF, "notification_set", [row.id, enabled]);
            row.enabled = enabled;
        } catch (e) {
            ev.target.checked = row.enabled;
            this.state.error = e?.data?.message || e.message;
        } finally { this.state.busy = false; }
    }
}

patch(StegMailClient.prototype, {
    setup() { super.setup(...arguments); this.notifyDialog = useService("dialog"); },
    openNotificationPreferences() { this.notifyDialog.add(Preferences, {}); },
});
