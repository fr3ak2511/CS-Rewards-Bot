"""Regression guard for report-comparison normalization call sites."""
import ast
import unittest
from pathlib import Path


class ReportComparisonCallsiteTests(unittest.TestCase):
    def test_master_claimer_never_calls_an_unavailable_dict_helper(self):
        source_path = Path(__file__).resolve().parents[1] / "master_claimer.py"
        tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))

        dict_calls = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_dict"
        ]
        helper_available = any(
            (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name == "_dict"
            )
            or (
                isinstance(node, ast.ImportFrom)
                and any(alias.name == "_dict" or alias.asname == "_dict" for alias in node.names)
            )
            or (
                isinstance(node, ast.Import)
                and any(alias.name == "_dict" or alias.asname == "_dict" for alias in node.names)
            )
            for node in tree.body
        )

        self.assertFalse(
            dict_calls and not helper_available,
            "master_claimer.py calls _dict without defining or importing it; "
            "use explicit isinstance(..., dict) guards or provide the helper",
        )


if __name__ == "__main__":
    unittest.main()
