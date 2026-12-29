"""Static QWeb inheritance regression tests using real XPath evaluation.

Checking that XML parses is insufficient: Odoo applies inheritance to the raw
template before evaluating OWL directives such as t-att-class.
"""
import ast
from copy import deepcopy
from pathlib import Path
from unittest import TestCase

from lxml import etree

ROOT = Path(__file__).resolve().parents[1]
ASSET_BUNDLE = "web.assets_backend"


def hasclass(context, *classes):
    """Match literal class tokens on the source element, not t-att-class."""
    tokens = context.context_node.get("class", "").split()
    return all(name in tokens for name in classes)


def xpath(element, expression):
    return element.xpath(expression, extensions={(None, "hasclass"): hasclass})


def local_template_assets():
    manifests = {
        path.parent.name: ast.literal_eval(path.read_text())
        for path in ROOT.glob("steg_mail*/__manifest__.py")
    }
    # Asset declarations are loaded in dependency order. Include all addons;
    # every extension can also be used independently of optional siblings.
    pending = dict(manifests)
    loaded = set()
    while pending:
        ready = sorted(
            name for name, manifest in pending.items()
            if set(manifest.get("depends", ())).intersection(manifests) <= loaded
        )
        if not ready:
            raise AssertionError("Cyclic STEG Mail dependencies")
        for name in ready:
            for path in pending.pop(name).get("assets", {}).get(ASSET_BUNDLE, ()):
                if isinstance(path, str) and path.endswith(".xml"):
                    yield ROOT / path
            loaded.add(name)


def read_templates():
    base, extensions = {}, []
    for path in local_template_assets():
        for node in etree.parse(str(path)).getroot():
            if node.tag != "t" or not node.get("t-name"):
                continue
            if node.get("t-inherit"):
                extensions.append((path, node))
            else:
                name = node.get("t-name")
                if name in base:
                    raise AssertionError(f"Duplicate template: {name}")
                base[name] = deepcopy(node)
    return base, extensions


class TestOWLTemplates(TestCase):
    def test_local_inheritance_anchors(self):
        base, extensions = read_templates()
        checked = 0
        for path, extension in extensions:
            parent = extension.get("t-inherit")
            if parent == "mail.Chatter":
                # External Odoo template: validate separately against Odoo 18.
                continue
            with self.subTest(path=str(path.relative_to(ROOT)), parent=parent):
                self.assertIn(parent, base)
                template = deepcopy(base[parent])
                for patch in extension:
                    self.assertEqual(patch.tag, "xpath")
                    expression = patch.get("expr")
                    matches = xpath(template, expression)
                    self.assertEqual(
                        len(matches), 1,
                        f"{path.name}: {expression} must locate one static element",
                    )
                    checked += 1
        self.assertGreater(checked, 0)

    def test_extensions_can_coexist_in_dependency_order(self):
        templates, extensions = read_templates()
        for path, extension in extensions:
            parent = extension.get("t-inherit")
            if parent == "mail.Chatter":
                continue
            with self.subTest(path=str(path.relative_to(ROOT)), parent=parent):
                template = templates[parent]
                for patch in extension:
                    matches = xpath(template, patch.get("expr"))
                    self.assertEqual(len(matches), 1, patch.get("expr"))
                    target = matches[0]
                    position = patch.get("position")
                    children = [deepcopy(child) for child in patch]
                    if position == "inside":
                        target.extend(children)
                    else:
                        container = target.getparent()
                        self.assertIsNotNone(container)
                        index = container.index(target)
                        if position == "after":
                            index += 1
                        elif position == "replace":
                            container.remove(target)
                        else:
                            self.assertEqual(position, "before")
                        for n, child in enumerate(children, index):
                            container.insert(n, child)
        # The reported failing extension must insert exactly one folder button
        # in the repeated account row, immediately before the status dot.
        mailbox = templates["steg_mail.MailClient"]
        buttons = xpath(mailbox, "//div[hasclass('steg-mail-account-row')]/button[@title='Manage IMAP folders']")
        self.assertEqual(len(buttons), 1)
        self.assertEqual(buttons[0].getnext().get("class"), "steg-mail-status-dot")
        self.assertEqual(buttons[0].getnext().get("t-att-class"), "account.status")
        # v0.7.5: optional contact and document sections must live in the
        # fourth panel, never in the central message body. The send module
        # extends that same context area and the list context menu.
        context = xpath(mailbox, "//aside[hasclass('steg-mail-details-panel')]")[0]
        self.assertEqual(len(xpath(context, ".//NotePanel")), 1)
        self.assertEqual(len(xpath(context, ".//section[@t-if='state.detail.partner_context']")), 1)
        self.assertEqual(len(xpath(context, ".//section[@t-if='state.detail.document_context']")), 1)
        self.assertEqual(len(xpath(context, ".//div[@t-if='state.detail.can_write_imap and state.detail.locations.length']")), 1)
        reader = xpath(mailbox, "//section[hasclass('steg-mail-detail')]")[0]
        self.assertFalse(xpath(reader, ".//NotePanel"))
        self.assertFalse(xpath(reader, ".//section[hasclass('steg-mail-attachments')]"))
        self.assertEqual(len(xpath(reader, ".//section[@t-foreach='readerParts']")), 1)
        self.assertEqual(len(xpath(mailbox, "//div[hasclass('steg-mail-context-imap')]/t[@t-if='contextCanRemote']")), 1)

    def test_compact_list_and_uniform_info_panels(self):
        templates, _extensions = read_templates()
        mailbox = templates["steg_mail.MailClient"]
        listing = xpath(mailbox, "//section[hasclass('steg-mail-list-panel')]")[0]
        self.assertFalse(xpath(listing, ".//*[@t-esc='row.snippet or row.account']"))
        self.assertFalse(xpath(listing, ".//*[hasclass('steg-mail-row-menu')]"))
        self.assertFalse(xpath(listing, ".//*[@t-on-click='toggleThreads' or @t-on-click='toggleLocalSelect']"))
        self.assertEqual(len(xpath(listing, ".//input[hasclass('steg-mail-row-checkbox') and not(@t-if)]")), 1)
        self.assertEqual(len(xpath(listing, ".//img[hasclass('steg-mail-contact-avatar') and @t-if='avatarUrl']")), 1)
        self.assertTrue(xpath(listing, ".//*[@t-on-drop='ev=>this.dropLabel(ev,row)']"))
        self.assertTrue(xpath(mailbox, ".//*[@t-on-dragstart='ev=>this.startLabelDrag(ev,account,tag)']"))
        self.assertTrue(xpath(mailbox, ".//section[hasclass('steg-mail-attachments','steg-mail-info-section')]"))
        self.assertTrue(xpath(templates["steg_mail.NotePanel"], ".//section[hasclass('steg-mail-info-section')]"))
        self.assertIn("steg_mail.MailSettingsDialog", templates)

    def test_merge_actions_are_in_context_menu_and_confirmation_dialog(self):
        templates, _extensions = read_templates()
        mailbox = templates["steg_mail.MailClient"]
        menu = xpath(mailbox, "//div[hasclass('steg-mail-context-menu')]")[0]
        self.assertEqual(len(xpath(menu, ".//button[@t-if='contextCanMerge']")), 1)
        self.assertEqual(len(xpath(menu, ".//button[@t-elif='contextCanMergeSaved']")), 1)
        self.assertEqual(len(xpath(menu, ".//button[@t-elif='contextCanChooseMergeSource']")), 1)
        self.assertTrue(xpath(mailbox, ".//*[@t-if='state.mergeSource']//button[@t-on-click='cancelMergeSource']"))
        dialog = templates["steg_mail.MergeThreadsDialog"]
        self.assertTrue(xpath(dialog, ".//input[@type='radio' and @t-att-checked='state.primary===row.id']"))
        self.assertTrue(xpath(dialog, ".//button[@t-on-click='merge' and @t-att-disabled='state.busy']"))
