"""Regression tests of the RPC's input guard, without a running Odoo instance.

ORM permission, preservation and alias tests are in steg_mail/tests.
"""
import ast
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

class UserError(Exception):
    pass

source = Path(__file__).resolve().parents[1] / "steg_mail/models/collaboration.py"
node = next(n for n in ast.walk(ast.parse(source.read_text())) if isinstance(n, ast.FunctionDef)
            and n.name == "mailbox_merge_threads")
node.decorator_list = []
module = ast.fix_missing_locations(ast.Module(body=[node], type_ignores=[]))
namespace = {"UserError": UserError, "_": lambda s: s}
exec(compile(module, str(source), "exec"), namespace)
merge = namespace["mailbox_merge_threads"]


class TestManualThreadMergeInput(TestCase):
    def test_invalid_args_rejected_before_data_access(self):
        for selection, target in [
            (None, 1), ([[1, 10]], 1), ([[1, 10], [2, 20]], True),
            ([[1, 10], [2, 20]], 3), ([[1, 10], [1, 20]], 1),
            ([[1, 10], [2, 10]], 1), ([[1, 10], [True, 20]], 1),
            ([[1, 10], [2, -1]], 1), ([[1, 10], [2]], 1),
            ([[i, i] for i in range(1, 102)], 1),
        ]:
            with self.subTest(selection=selection, target=target):
                rpc = Mock()
                with self.assertRaises(UserError):
                    merge(rpc, selection, target)
                rpc._client_record.assert_not_called()

    def test_cross_mailbox_rejected_before_lock_and_merge(self):
        rpc = Mock()
        rpc._client_record.side_effect = [Mock(id=1), Mock(id=2)]
        rpc.browse.return_value.mapped.return_value = [Mock(), Mock()]
        with self.assertRaisesRegex(UserError, "different accounts"):
            merge(rpc, [[1, 10], [2, 20]], 1)
        self.assertEqual(rpc._client_record.call_count, 2)
        self.assertEqual(rpc._client_record.call_args.kwargs, {"editing": True})
