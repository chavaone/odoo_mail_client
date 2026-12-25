/** @odoo-module **/

// Delimit only outside quoted names, angle addresses and nested RFC comments.
// Semicolon is also accepted as a convenient visual list separator.
export function splitRecipients(value) {
    const parts = [];
    let start = 0, quoted = false, escaped = false, angle = 0, comment = 0;
    for (let i = 0; i < value.length; i++) {
        const c = value[i];
        if (escaped) { escaped = false; continue; }
        if ((quoted || comment) && c === "\\") { escaped = true; continue; }
        if (!quoted && c === "(") { comment++; continue; }
        if (!quoted && comment && c === ")") { comment--; continue; }
        if (comment) continue;
        if (c === '"') quoted = !quoted;
        if (!quoted && c === "<") angle++;
        if (!quoted && c === ">") angle = Math.max(0, angle - 1);
        if (!quoted && !angle && (c === "," || c === ";")) {
            parts.push(value.slice(start, i).trim());
            start = i + 1;
        }
    }
    parts.push(value.slice(start));
    return parts;
}

// Lightweight UI check for chips and duplicate detection only. The server
// performs the authoritative RFC parsing, including malformed display names.
export function addressKey(value) {
    const match = /<([^<>]+)>\s*$/.exec(value);
    const address = (match ? match[1] : value).trim();
    if (!/^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+$/.test(address) || address.length > 254) return "";
    const [local, domain] = address.split("@");
    if (local.length > 64 || local.startsWith(".") || local.endsWith(".") || local.includes("..") ||
        domain.split(".").some(part => !part || part.length > 63 || part.startsWith("-") || part.endsWith("-"))) return "";
    return address.toLowerCase();
}

export function nextSuggestionIndex(current, count, direction) {
    if (!count) return -1;
    if (current < 0 || current >= count) return direction < 0 ? count - 1 : 0;
    return (current + direction + count) % count;
}

export function draftToken(cryptoApi = globalThis.crypto) {
    if (cryptoApi?.randomUUID) return cryptoApi.randomUUID();
    // randomUUID is secure-context-only. getRandomValues is still available
    // for a local HTTP test instance; never fall back to Math.random().
    const bytes = cryptoApi.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    const hex = Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
    return [hex.slice(0,8), hex.slice(8,12), hex.slice(12,16), hex.slice(16,20), hex.slice(20)].join("-");
}
