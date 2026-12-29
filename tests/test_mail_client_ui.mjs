import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

// Execute the actual client methods with stubbed OWL services, without Odoo.
// This checks UI state/RPC arguments, not OWL compilation or browser layout.
const source = await readFile(new URL("../steg_mail/static/src/mail_client.js", import.meta.url), "utf8");
const plain = source.replace(/^import .*;$/gm, "").replace("export class", "class");
const Client = new Function("Component", "registry", "NotePanel", "markup", "_t", "MergeThreadsDialog",
    plain + "\nreturn StegMailClient;")(
    class {}, {category: () => ({add() {}})}, class {}, value => value, value => value, class {});
globalThis.window = {innerWidth: 1400, innerHeight: 900, matchMedia: () => ({matches: false})};

function client() {
    const instance = Object.create(Client.prototype);
    instance.state = {
        accounts: [{id: 1, can_classify: true, can_write_imap: true, tags: [{id: 11, active: true}], folders: [{id: 8, sent: true}]}, {id: 2, can_classify: false}],
        rows: [1, 2, 3].map(id => ({id, account_id: 1, available: true})).concat({id: 4, account_id: 2}),
        selectedIds: [], grouped: true, dropTarget: false, labelBusy: false,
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
    assert.deepEqual(c.state.selectedIds, [1, 2, 3]);
    c.rowClick(evt({ctrlKey: true}), c.state.rows[3]);
    assert.deepEqual(c.state.selectedIds, [1, 2, 3]);
    c.rowClick(evt({ctrlKey: true}), c.state.rows[1]);
    assert.deepEqual(c.state.selectedIds, [1, 3]);
});

test("context menu acts on the selection only when the clicked row belongs to it", async () => {
    const c = client();
    c.state.selectedIds = [1, 3];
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
    c.state.selectedIds = [1, 3];
    c.openContextMenu(evt(), c.state.rows[0]);
    let queued;
    c.queueImap = (...args) => {queued=args;};
    c.contextImap("read");
    assert.deepEqual(queued, [[1,3], "read", 0, 7, true]);
    c.openContextMenu(evt(), c.state.rows[3]);
    assert.equal(c.contextCanRemote, false);
});

test("always-visible selection can select and clear the editable page", () => {
    const c = client();
    c.selectRow(1, true);
    c.selectRow(4, true);
    assert.deepEqual(c.activeSelection, [1]);
    c.selectPage();
    assert.deepEqual(c.activeSelection, [1, 2, 3]);
    assert.equal(c.pageSelected, true);
    c.openSelectionMenu(evt());
    assert.deepEqual(c.contextRows.map(row => row.id), [1, 2, 3]);
    c.selectPage();
    assert.deepEqual(c.activeSelection, []);
});

function dragEvent() {
    return evt({dataTransfer: {setData() {}, effectAllowed: "", dropEffect: ""}});
}
test("drop a label on a single row or an existing selection", async () => {
    const c = client(), account = c.state.accounts[0], tag = account.tags[0];
    const calls = [];
    c.orm = {call: async (...args) => calls.push(args)};
    c.startLabelDrag(dragEvent(), account, tag);
    const over = dragEvent();
    c.dragLabelOver(over, c.state.rows[1]);
    assert.equal(c.state.dropTarget, 2);
    assert.equal(over.dataTransfer.dropEffect, "copy");
    await c.dropLabel(dragEvent(), c.state.rows[1]);
    assert.deepEqual(calls[0], ["steg.mail.message", "mailbox_classify", [[2], [11], [], null, null]]);
    assert.equal(c.draggedLabel, null);
    assert.equal(c.state.dropTarget, false);
    c.state.selectedIds = [1, 3];
    c.startLabelDrag(dragEvent(), account, tag);
    await c.dropLabel(dragEvent(), c.state.rows[0]);
    assert.deepEqual(calls[1][2], [[1, 3], [11], [], null, null]);
});

test("reject foreign, read-only, inactive and mixed-mailbox label drops", async () => {
    const c = client(), account = c.state.accounts[0], tag = account.tags[0];
    c.orm = {call: async () => assert.fail("Invalid drop must not call RPC")};
    await c.dropLabel(dragEvent(), c.state.rows[0]); // external drag
    c.startLabelDrag(dragEvent(), account, tag);
    await c.dropLabel(dragEvent(), c.state.rows[3]);
    c.state.accounts[1].can_classify = true;
    c.state.selectedIds = [1, 4];
    c.startLabelDrag(dragEvent(), account, tag);
    await c.dropLabel(dragEvent(), c.state.rows[0]);
    c.state.selectedIds = [];
    c.startLabelDrag(dragEvent(), account, tag);
    account.tags = [];
    await c.dropLabel(dragEvent(), c.state.rows[0]);
    c.startLabelDrag(dragEvent(), {...account, can_classify: false}, tag);
    assert.equal(c.draggedLabel, null);
});

test("list uses the recipient in Sent and omits placeholder avatars", () => {
    const c = client();
    const row = {...c.state.rows[0], from: "Sender", to: "Recipient", avatar_from_id: 12, avatar_to_id: 21};
    assert.equal(c.rowCorrespondent(row), "Sender");
    assert.equal(c.rowAvatar(row), "/web/image/res.partner/12/image_128");
    c.state.folderId = 8;
    assert.equal(c.rowCorrespondent(row), "Recipient");
    assert.equal(c.rowAvatar(row), "/web/image/res.partner/21/image_128");
    assert.equal(c.rowAvatar({...row, avatar_to_id: false}), false);
});

test("view preference reloads the local list but preserves favorite and remote results", async () => {
    const c = client();
    let reloads = 0;
    c.loadList = async () => reloads++;
    await c.setViewPreference(false);
    assert.equal(c.state.grouped, false);
    assert.equal(reloads, 1);
    c.state.remote = true;
    await c.setViewPreference(true);
    assert.equal(c.state.grouped, false);
    assert.equal(c.preferredGrouped, true);
    c.state.remote = false;
    c.state.favoriteId = 7;
    await c.setViewPreference(true);
    assert.equal(reloads, 1);
});

test("remote search pagination stays on explicit remote folders",async()=>{
    const c=client();
    Object.assign(c.state,{remote:true,remoteFolders:[7,8],offset:0,pageSize:30,more:true,searchHistory:[]});
    let argument;
    c.loadList=async remote=>{argument=remote;};
    await c.changePage(1);
    assert.equal(c.state.offset,30);
    assert.equal(argument,true);
});

test("message drag is restricted to same editable mailbox and selected source",()=>{
    const c=client();
    c.bulk={busy:false};c.state.remote=false;c.state.selectedIds=[1,3];
    let args;
    c.queueImap=(...values)=>{args=values;};
    c.startMessageDrag(dragEvent(),c.state.rows[0]);
    c.folderDrop(dragEvent(),c.state.accounts[1],{id:20,selectable:true});
    assert.equal(args,undefined);
    c.startMessageDrag(dragEvent(),c.state.rows[0]);
    c.folderDrop(dragEvent(),c.state.accounts[0],{id:8,selectable:true});
    assert.deepEqual(args,[[1,3],"move",8,7,true]);
});

test("merge uses distinct editable threads from one mailbox, not multiple messages in one thread", async () => {
    const c = client();
    c.state.rows = [
        {id: 1, account_id: 1, thread_id: 10, subject: "A"},
        {id: 2, account_id: 1, thread_id: 10, subject: "Re: A"},
        {id: 3, account_id: 1, thread_id: 20, subject: "B"},
        {id: 4, account_id: 2, thread_id: 30, subject: "C"},
    ];
    c.state.contextMenu = {ids: [1,2]};
    assert.equal(c.contextCanMerge, false);
    c.state.contextMenu = {ids: [1,3,4]};
    assert.equal(c.contextCanMerge, false);
    c.state.contextMenu = {ids: [4]};
    assert.equal(c.contextCanChooseMergeSource, false);
    c.state.contextMenu = {ids: [1,2,3]};
    assert.equal(c.contextCanMerge, true);
    let dialog;
    c.searchDialog = {add: (_component, props) => dialog = props};
    c.contextMerge();
    assert.deepEqual(dialog.rows.map(r => [r.id, r.thread_id]), [[2,10],[3,20]]);
    assert.equal(c.state.contextMenu, null);
    c.state.mergeSource = {id: 1};
    c.state.offset = 30;
    c.refresh = async () => { c.reloaded = true; };
    await dialog.onMerged();
    assert.equal(c.state.mergeSource, null);
    assert.equal(c.state.offset, 0);
    assert.equal(c.reloaded, true);
});

test("a chosen thread can be merged across pages or folders, but not with another mailbox", () => {
    const c = client();
    c.state.rows = [{id: 1, account_id: 1, thread_id: 10, subject: "A"}];
    c.state.contextMenu = {ids: [1]};
    c.chooseMergeSource();
    assert.equal(c.state.mergeSource.id, 1);
    // Simulate selecting a row after navigating to a different folder.
    c.state.folderId = 99;
    c.state.rows = [{id: 7, account_id: 1, thread_id: 10}, {id: 8, account_id: 1, thread_id: 20},
        {id: 9, account_id: 2, thread_id: 30}];
    c.state.contextMenu = {ids: [7]};
    assert.equal(c.contextCanMergeSaved, false);
    c.state.contextMenu = {ids: [9]};
    assert.equal(c.contextCanMergeSaved, false);
    c.state.contextMenu = {ids: [8]};
    assert.equal(c.contextCanMergeSaved, true);
    let props;
    c.searchDialog = {add: (_, value) => props = value};
    c.contextMerge(true);
    assert.deepEqual(props.rows.map(r => [r.id, r.thread_id]), [[1,10],[8,20]]);
    c.cancelMergeSource();
    assert.equal(c.state.mergeSource, null);
});

test("merge confirmation sends expected thread IDs and chosen principal only once", async () => {
    const src = (await readFile(new URL("../steg_mail/static/src/collaboration.js", import.meta.url), "utf8"))
        .replace(/^import .*;$/gm, "").replaceAll("export class", "class");
    const DialogClass = new Function("Component","Dialog","useService","useState","_t",
        src+"\nreturn MergeThreadsDialog;")(class {}, class {}, () => ({}), v => v, v => v);
    const dialog = Object.create(DialogClass.prototype);
    let req, closed = 0, merged = 0;
    dialog.props = {rows:[{id:7,thread_id:101},{id:8,thread_id:102}],
        close:()=>closed++,onMerged:()=>merged++};
    dialog.setup();
    assert.equal(dialog.state.primary, 7);
    dialog.selectPrimary(8);
    dialog.orm = {call: async (...args) => {req=args;return {thread_id:102};}};
    await dialog.merge();
    assert.deepEqual(req, ["steg.mail.message","mailbox_merge_threads", [[[7,101],[8,102]],8]]);
    assert.equal(closed,1);
    assert.equal(merged,1);
    await dialog.merge();
    assert.equal(closed,1);
});
