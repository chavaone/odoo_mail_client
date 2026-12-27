import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

// Execute the actual client methods with stubbed OWL services, without Odoo.
// This checks UI state/RPC arguments, not OWL compilation or browser layout.
const source = await readFile(new URL("../steg_mail/static/src/mail_client.js", import.meta.url), "utf8");
const plain = source.replace(/^import .*;$/gm, "").replace("export class", "class");
const Client = new Function("Component", "registry", "NotePanel", "markup", "_t",
    plain + "\nreturn StegMailClient;")(
    class {}, {category: () => ({add() {}})}, class {}, value => value, value => value);
globalThis.window = {innerWidth: 1400, innerHeight: 900, matchMedia: () => ({matches: false})};

function client() {
    const instance = Object.create(Client.prototype);
    instance.state = {
        accounts: [{id: 1, can_classify: true, can_write_imap: true}, {id: 2, can_classify: false}],
        rows: [1, 2, 3].map(id => ({id, account_id: 1, available: true})).concat({id: 4, account_id: 2}),
        bulkMode: false, localSelect: false, selectedRows: [], localIds: [],
        expandedBodies: {}, contextMenu: null, folderId: 7, detail: null,
    };
    instance.selectionAnchor = false;
    instance.detailVersion = 0;
    instance.refreshCollaboration = async () => {};
    instance.notification = {add() {}};
    return instance;
}
const evt = (values = {}) => ({preventDefault() {}, stopPropagation() {}, currentTarget: {
    getBoundingClientRect: () => ({right: 300, top: 100}), focus() {},
}, clientX: 300, clientY: 100, ...values});
const parts = [
    {id: 1, subject: "Example", date: "2026-01-01"},
    {id: 2, subject: "Re: Example", date: "2026-01-02"},
];
const result = id => ({...parts.find(part => part.id === id), thread_id: 10, account_id: 1,
    conversation: parts, body_text: "Message " + id, body_loaded: true});

test("Ctrl and Shift select a range without including a read-only mailbox", () => {
    const c = client();
    c.rowClick(evt({ctrlKey: true}), c.state.rows[0]);
    c.rowClick(evt({shiftKey: true}), c.state.rows[2]);
    assert.deepEqual(c.state.localIds, [1, 2, 3]);
    c.rowClick(evt({ctrlKey: true}), c.state.rows[3]);
    assert.deepEqual(c.state.localIds, [1, 2, 3]);
    c.rowClick(evt({ctrlKey: true}), c.state.rows[1]);
    assert.deepEqual(c.state.localIds, [1, 3]);
});

test("context menu acts on the selection only when the clicked row belongs to it", async () => {
    const c = client();
    c.state.localIds = [1, 3];
    c.openContextMenu(evt(), c.state.rows[2]);
    assert.deepEqual(c.state.contextMenu.ids, [1, 3]);
    assert.equal(c.contextCanClassify, true);
    c.openContextMenu(evt(), c.state.rows[1]);
    assert.deepEqual(c.state.contextMenu.ids, [2]);
    let called;
    c.orm = {call: async (...args) => { called = args; }};
    await c.contextQuickClassify("pending");
    assert.deepEqual(called, ["steg.mail.message", "mailbox_classify", [[2], [], [], "pending", null]]);
    assert.equal(c.state.contextMenu, null);
    c.openContextMenu(evt(), c.state.rows[3]);
    assert.equal(c.contextCanClassify, false);
});

test("opening older mail keeps expanded bodies in the same reader", async () => {
    const c = client();
    c.orm = {call: async (_model,_method,[id]) => result(id)};
    await c.openMessage(2);
    assert.deepEqual(Object.keys(c.state.expandedBodies), ["2"]);
    assert.equal(c.readerSubject, "Example");
    await c.toggleThreadPart(parts[0]);
    assert.equal(c.state.detail.id, 1);
    assert.equal(c.partBody(parts[1]).body_text, "Message 2");
    assert.equal(c.partBody(parts[0]).body_text, "Message 1");
    c.toggleThreadPart(parts[1]);
    assert.equal(c.partBody(parts[1]), null);
    assert.equal(c.readerParts.length, 2);
    c.clearDetail();
    assert.deepEqual(c.state.expandedBodies, {});
});

test("late response from a previous conversation cannot replace the reader", async () => {
    const c = client();
    let resolve;
    c.orm = {call: async (_model,_method,[id]) => id === 1 ? new Promise(r => {resolve=r;}) : result(id)};
    const old = c.openMessage(1);
    await c.openMessage(2);
    resolve(result(1));
    await old;
    assert.equal(c.state.detail.id, 2);
    assert.equal(c.partBody(parts[0]), null);
});

test("optional Send menu snapshots only the clicked visible messages and source", async () => {
    const management = (await readFile(new URL("../steg_mail_send/static/src/mail_management.js", import.meta.url), "utf8"))
        .replace(/^import .*;$/gm, "");
    const patch = (target, methods) => Object.defineProperties(target, Object.getOwnPropertyDescriptors(methods));
    new Function("Component","Dialog","ConfirmationDialog","patch","StegMailClient",
        "onWillStart","useState","useService","_t",management)(
        class {}, class {}, class {}, patch, Client, () => {}, x => x, () => {}, x => x);
    const c = client();
    c.bulk = {busy: false};
    c.state.localIds = [1, 3];
    c.openContextMenu(evt(), c.state.rows[0]);
    let queued;
    c.queueImap = (...args) => {queued=args;};
    c.contextImap("read");
    assert.deepEqual(queued, [[1,3], "read", 0, 7, true]);
    c.openContextMenu(evt(), c.state.rows[3]);
    assert.equal(c.contextCanRemote, false);
});
