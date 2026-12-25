import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { webcrypto } from "node:crypto";

const source = await readFile(new URL("../steg_mail_send/static/src/recipient_utils.js", import.meta.url), "utf8");
const { splitRecipients, addressKey, nextSuggestionIndex, draftToken } =
    await import("data:text/javascript;base64," + Buffer.from(source).toString("base64"));

test("quoted name, nested comment and delimiters", () => {
    assert.deepEqual(splitRecipients('"Name, Person" <p@example.org>; a@example.org (nested (x,y));tail'),
        ['"Name, Person" <p@example.org>', "a@example.org (nested (x,y))", "tail"]);
    assert.deepEqual(splitRecipients('"unclosed, name'), ['"unclosed, name']);
});
test("canonical address and invalid domain detection", () => {
    assert.equal(addressKey('"Name, Person" <USER@EXAMPLE.ORG>'), "user@example.org");
    for (const address of ["a@-example.org", "a@example..org", ".a@example.org", "a".repeat(65) + "@example.org"]) {
        assert.equal(addressKey(address), "");
    }
});
test("keyboard wraps and starts Up at last suggestion", () => {
    assert.equal(nextSuggestionIndex(-1, 4, -1), 3);
    assert.equal(nextSuggestionIndex(-1, 4, 1), 0);
    assert.equal(nextSuggestionIndex(3, 4, 1), 0);
    assert.equal(nextSuggestionIndex(0, 0, -1), -1);
});
test("UUID with secure random fallback", () => {
    const fallback = {getRandomValues: bytes => webcrypto.getRandomValues(bytes)};
    const token = draftToken(fallback);
    assert.match(token, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    assert.notEqual(draftToken(fallback), token);
});
