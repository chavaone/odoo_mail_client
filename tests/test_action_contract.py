"""Regression for a contact-history action consumed directly by OWL doAction."""
import ast
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


class TestActionContract(TestCase):
    def test_mail_history_action_explicitly_provides_views(self):
        source = ROOT / "steg_mail_partner/models/partner.py"
        tree = ast.parse(source.read_text())
        method = next(node for node in ast.walk(tree)
                      if isinstance(node, ast.FunctionDef)
                      and node.name == "action_steg_mail_history")
        action = next(node.value for node in method.body
                      if isinstance(node, ast.Return))
        fields = {ast.literal_eval(key): value
                  for key, value in zip(action.keys, action.values)}
        self.assertEqual(ast.literal_eval(fields["type"]), "ir.actions.act_window")
        self.assertEqual(ast.literal_eval(fields["res_model"]), "steg.mail.message")
        views = ast.literal_eval(fields["views"])
        self.assertEqual(views, [(False, "list"), (False, "form")])
        self.assertEqual(ast.literal_eval(fields["view_mode"]),
                         ",".join(view[1] for view in views))
        self.assertIn("domain", fields)
