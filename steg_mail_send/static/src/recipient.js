/** @odoo-module **/
import { Component, onWillUnmount, onWillUpdateProps, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";

// Preserve commas within quoted display names and angle addresses. The server
// remains the authority for RFC address validation and the outgoing envelope.
export function splitRecipients(value) {
    const parts = [];
    let start = 0, quoted = false, escaped = false, angle = 0;
    for (let i=0; i<value.length; i++) {
        const c = value[i];
        if (escaped) { escaped=false; continue; }
        if (quoted && c === "\\") { escaped=true; continue; }
        if (c === '"') quoted = !quoted;
        if (!quoted && c === "<") angle++;
        if (!quoted && c === ">") angle = Math.max(0, angle-1);
        if (!quoted && !angle && (c === "," || c === ";")) {
            parts.push(value.slice(start,i).trim()); start=i+1;
        }
    }
    parts.push(value.slice(start));
    return parts;
}
export function addressKey(value) {
    const match = /<([^<>]+)>\s*$/.exec(value);
    const address = (match ? match[1] : value).trim();
    return /^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$/.test(address) ? address.toLowerCase() : "";
}

export class RecipientField extends Component {
    static template = "steg_mail_send.RecipientField";
    static props = { value:String, accountId:Number, label:String, disabled:Boolean, onChange:Function, onBlur:{type:Function,optional:true} };
    setup() {
        this.orm = useService("orm");
        this.state = useState({ tokens: splitRecipients(this.props.value).map(v=>v.trim()).filter(Boolean), input:"", suggestions:[],
            focus:false, active:-1, busy:false, error:"" });
        this.lastValue = this.props.value;
        this.version = 0; this.timer = null;
        onWillUpdateProps(next => {
            if (next.accountId !== this.props.accountId || next.disabled) this.cancelSearch();
            if (next.value !== this.lastValue) {
                this.state.tokens = splitRecipients(next.value).map(v=>v.trim()).filter(Boolean);
                this.state.input = ""; this.lastValue = next.value;
            }
        });
        onWillUnmount(() => this.cancelSearch());
    }
    emit() {
        const text = [...this.state.tokens, this.state.input.trim()].filter(Boolean).join(", ");
        this.lastValue = text; this.props.onChange(text);
    }
    cancelSearch() {
        this.version++;
        if (this.timer !== null) browser.clearTimeout(this.timer);
        this.timer = null;
        this.state.suggestions = []; this.state.active=-1; this.state.busy=false;
    }
    addToken(value) {
        const key = addressKey(value);
        if (key && this.state.tokens.some(t => addressKey(t) === key)) {
            this.state.error = _t("Recipient already selected.");
            return;
        }
        if (value) this.state.tokens.push(value);
    }
    onInput(ev) {
        this.state.error = "";
        const parts = splitRecipients(ev.target.value);
        this.state.input = parts.pop() || "";
        for (const p of parts) this.addToken(p);
        this.emit(); this.lookup();
    }
    lookup() {
        this.cancelSearch();
        const q = this.state.input.trim();
        if (q.length < 2 || q.length > 200 || !this.state.focus || this.props.disabled) return;
        const version = this.version, account = this.props.accountId;
        this.timer = browser.setTimeout(async () => {
            this.timer = null; this.state.busy=true;
            try {
                const suggestions = await this.orm.call("steg.mail.message", "compose_recipient_search", [account,q]);
                if (version === this.version) {
                    const chosen = new Set(this.state.tokens.map(addressKey));
                    this.state.suggestions = suggestions.filter(s => !chosen.has(addressKey(s.email)));
                    this.state.active = -1;
                }
            } catch (e) {
                if (version === this.version) this.state.error = e?.data?.message || e.message || _t("Contact search unavailable.");
            } finally { if (version === this.version) this.state.busy=false; }
        }, 250);
    }
    focusInput() { this.state.focus=true; this.lookup(); }
    blurInput() {
        this.state.focus=false; this.cancelSearch();
        // Keep invalid manual text visible and in parent state so it cannot be
        // silently lost if the user saves or sends.
        if (addressKey(this.state.input)) {
            this.addToken(this.state.input.trim()); this.state.input=""; this.emit();
        }
        this.props.onBlur?.();
    }
    choose(item) {
        this.addToken(item.email); this.state.input=""; this.cancelSearch(); this.emit();
        this.props.onBlur?.();
    }
    remove(index) { this.state.tokens.splice(index,1); this.state.error=""; this.emit(); this.props.onBlur?.(); }
    keydown(ev) {
        const n = this.state.suggestions.length;
        if (ev.key === "ArrowDown" && n) { ev.preventDefault(); this.state.active=(this.state.active+1)%n; }
        else if (ev.key === "ArrowUp" && n) { ev.preventDefault(); this.state.active=(this.state.active+n-1)%n; }
        else if (ev.key === "Escape") { ev.stopPropagation(); this.cancelSearch(); }
        else if (ev.key === "Enter") {
            ev.preventDefault();
            if (this.state.active >= 0 && n) this.choose(this.state.suggestions[this.state.active]);
            else if (addressKey(this.state.input)) {
                this.addToken(this.state.input); this.state.input=""; this.cancelSearch(); this.emit(); this.props.onBlur?.();
            } else if (this.state.input) this.state.error = _t("Select a contact or enter a valid email address.");
        } else if (ev.key === "Backspace" && !this.state.input && this.state.tokens.length) {
            this.remove(this.state.tokens.length-1);
        }
    }
}
