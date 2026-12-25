/** @odoo-module **/
import { CORE_PLUGINS, MAIN_PLUGINS } from "@html_editor/plugin_sets";

const enabledIds = new Set(["align", "list", "tabulation", "font", "color", "table", "tableUi", "tableResize",
    "toolbar", "link", "linkSelection", "linkPaste", "feff", "localOverlay", "position", "shortCut"]);
const plugins = new Map(MAIN_PLUGINS.map(p => [p.id, p]));
const selected = new Set(CORE_PLUGINS);
function add(p) {
    if (!p || selected.has(p)) return;
    selected.add(p);
    for (const id of p.dependencies || []) add(plugins.get(id));
}
for (const id of enabledIds) add(plugins.get(id));

export function textToHTML(value) {
    const node = document.createElement("div");
    node.textContent = value || "";
    return "<p>" + node.innerHTML.replace(/\r?\n/g, "<br/>") + "</p>";
}

export function editorConfig(content) {
    return { content: content || "<p><br/></p>", Plugins: [...selected],
        dropImageAsAttachment: false, getRecordInfo: () => ({ resModel: false, resId: false }) };
}
