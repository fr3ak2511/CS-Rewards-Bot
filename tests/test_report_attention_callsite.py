"""Regression guard for the final report-attention summary call.

The live reporting crash happened after claims completed because the call site
passed only account_activity_records to a helper that requires both player
results and activity records. Keep this orchestration boundary covered.
"""
import ast
import unittest
from pathlib import Path


class ReportAttentionCallsiteTests(unittest.TestCase):
    def test_final_attention_summary_passes_results_and_activity_records(self):
        source_path = Path(__file__).resolve().parents[1] / "master_claimer.py"
        tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))

        matching_assignments = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            targets_attention_count = any(
                isinstance(target, ast.Subscript)
                and isinstance(target.value, ast.Name)
                and target.value.id == "report_counts"
                and isinstance(target.slice, ast.Constant)
                and target.slice.value == "attention_count"
                for target in node.targets
            )
            if not targets_attention_count:
                continue
            value = node.value
            if (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Name)
                and value.func.id == "summarize_report_attention_count"
            ):
                matching_assignments.append(value)

        self.assertEqual(
            len(matching_assignments),
            1,
            "Expected exactly one final report-attention summary assignment",
        )
        call = matching_assignments[0]
        self.assertEqual(
            [ast.unparse(argument) for argument in call.args],
            ["results", "account_activity_records"],
            "The final summary must pass both required helper arguments",
        )
        self.assertFalse(
            call.keywords,
            "The required positional arguments must remain explicit at this call site",
        )


if __name__ == "__main__":
    unittest.main()
