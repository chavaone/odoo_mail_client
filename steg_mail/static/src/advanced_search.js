/** @odoo-module **/
import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";

export class AdvancedSearch extends Component {
    static template = "steg_mail.AdvancedSearch";
    static components = { Dialog };
    static props = { close: Function, accounts: Array, current: {optional:true}, contactSearch: Boolean, workStates: {optional:true}, onApply: Function };
    setup() {
        this.orm = useService("orm");
        this.state = useState({
            filters: Object.assign({accounts: [], folders: [], from:"", to:"", subject:"", body:"",
                date_from:"", date_to:"", attachment:"", filename:"", mimetype:"", read:"", star:"",
                availability:"", direction:"", min_kb:"", max_kb:"", contact_id:false, tags:[], work_state:"", responsible_id:""},
                JSON.parse(JSON.stringify(this.props.current || {}))),
            query:"", contacts: [], contactName:"", busy:false, error:"",
        });
    }
    get title() { return _t("Advanced search"); }
    get folders() {
        const ids = this.state.filters.accounts;
        return this.props.accounts.filter(a => !ids.length || ids.includes(a.id))
            .flatMap(a => a.folders.filter(f => f.selectable).map(f => ({id:f.id, label:a.name + " / " + f.name})));
    }
    get scopedAccounts() {
        const ids=this.state.filters.accounts;
        return this.props.accounts.filter(a=>!ids.length || ids.includes(a.id));
    }
    get tags() { return this.scopedAccounts.flatMap(a=>(a.tags||[]).map(t=>({...t,label:a.name+" / "+t.name}))); }
    get responsibles() { return [...new Map(this.scopedAccounts.flatMap(a=>a.responsibles||[]).map(u=>[u.id,u])).values()]; }
    changeResponsible(ev) { this.state.filters.responsible_id=ev.target.value==="unassigned" ? "unassigned" : Number(ev.target.value)||""; }
    toggle(key, id, checked) {
        const list = this.state.filters[key];
        this.state.filters[key] = checked ? [...new Set([...list, id])] : list.filter(x => x !== id);
        if (key === "accounts") {
            const available = new Set(this.folders.map(f => f.id));
            this.state.filters.folders = this.state.filters.folders.filter(id => available.has(id));
            this.state.filters.tags=this.state.filters.tags.filter(id=>this.tags.some(t=>t.id===id));
            if (Number.isInteger(this.state.filters.responsible_id) && !this.responsibles.some(u=>u.id===this.state.filters.responsible_id)) this.state.filters.responsible_id="";
        }
    }
    lookupKey(ev) { if (ev.key === "Enter") { ev.preventDefault(); this.lookup(); } }
    async lookup() {
        if (this.state.query.trim().length < 2 || this.state.busy) return;
        this.state.busy = true; this.state.error = "";
        try {
            this.state.contacts = await this.orm.call("steg.mail.message", "mailbox_contact_search", [this.state.query.trim()]);
        } catch (e) { this.state.error = e?.data?.message || e.message; }
        finally { this.state.busy = false; }
    }
    selectContact(c) { this.state.filters.contact_id = c.id; this.state.contactName = c.name; this.state.contacts = []; }
    clearContact() { this.state.filters.contact_id = false; this.state.contactName = ""; }
    apply() {
        this.props.onApply(JSON.parse(JSON.stringify(this.state.filters)));
        this.props.close();
    }
}
