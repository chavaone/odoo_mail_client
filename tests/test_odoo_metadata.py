"""Static regression for Odoo 18 Many2one metadata deletion rules.

Odoo rejects restrict (including its default for required Many2one fields)
for the IR_MODELS set in odoo/fields.py during registry setup.
"""
import ast
from pathlib import Path
from unittest import TestCase


ROOT = Path(__file__).resolve().parents[1]
# From Odoo 18.0 odoo/fields.py: IR_MODELS.
IR_MODELS = {
    "ir.model", "ir.model.data", "ir.model.fields",
    "ir.model.fields.selection", "ir.model.relation", "ir.model.constraint",
    "ir.module.module",
}


def metadata_many2ones():
    """Find field declarations with a literal metadata comodel."""
    for path in sorted(ROOT.glob("steg_mail*/**/*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr != "Many2one":
                continue
            kwargs = {kw.arg: kw.value for kw in node.keywords}
            comodel = node.args[0] if node.args else kwargs.get("comodel_name")
            if not isinstance(comodel, ast.Constant) or comodel.value not in IR_MODELS:
                continue
            yield path.relative_to(ROOT), node.lineno, comodel.value, kwargs


class TestOdooMetadata(TestCase):
    def test_metadata_relations_use_supported_ondelete(self):
        declarations = list(metadata_many2ones())
        self.assertTrue(declarations, "The metadata checks must inspect actual declarations")
        for path, line, comodel, kwargs in declarations:
            with self.subTest(path=str(path), line=line, comodel=comodel):
                self.assertIn("ondelete", kwargs, "Choose explicit metadata deletion behavior")
                required = ast.literal_eval(kwargs.get("required", ast.Constant(False)))
                ondelete = ast.literal_eval(kwargs["ondelete"])
                self.assertIn(ondelete, {"cascade", "set null"})
                if required:
                    self.assertEqual(ondelete, "cascade")
