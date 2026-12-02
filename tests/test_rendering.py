import io
from dataclasses import dataclass
from unittest import TestCase

from prompt_toolkit.utils import get_cwidth

from purchasing_automation.cli import CommandResult
from purchasing_automation.cli.rendering import ResultRenderer
from purchasing_automation.cli.terminal import write_result


class RenderingTests(TestCase):
    def setUp(self):
        self.renderer = ResultRenderer()

    def test_table_has_all_rows_and_handles_empty_results(self):
        result = CommandResult.table(columns=["Store", "Quantity"], rows=[["Bakery", 0], ["東京", 2.5]])
        text = self.renderer.plain_text(result)
        self.assertIn("Bakery", text)
        self.assertIn("0", text)
        positions = [get_cwidth(line[:line.index("|")]) for line in text.splitlines() if "|" in line]
        self.assertEqual(len(set(positions)), 1)
        empty = CommandResult.table(columns=["Store"], rows=[])
        self.assertIn("(no results)", self.renderer.plain_text(empty))

    def test_invalid_table_shape_is_rejected_before_rendering(self):
        with self.assertRaises(ValueError):
            CommandResult.table(columns=["A", "B"], rows=[[1]])

    def test_both_target_is_not_duplicated_in_plain_output(self):
        result = CommandResult.text("Order details", target="both", summary="Loaded")
        self.assertEqual(self.renderer.plain_text(result), "Loaded\nOrder details")

    def test_empty_details_result_explicitly_replaces_old_details(self):
        plan = self.renderer.render(CommandResult.text("", target="side"))
        self.assertEqual(plan.details, "")
        self.assertIsNone(self.renderer.render(CommandResult()).details)

    def test_dataclass_objects_render_as_fields(self):
        @dataclass
        class Item:
            name: str
            quantity: float

        text = self.renderer.plain_text(CommandResult.object(Item("Flour", 1.5)))
        self.assertIn("Flour", text)
        self.assertIn("quantity", text)

    def test_errors_use_stderr_and_success_uses_stdout(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        write_result(CommandResult.text("Ready"), stdout=stdout, stderr=stderr)
        write_result(CommandResult.error("Failed", exit_code=2), stdout=stdout, stderr=stderr)
        self.assertEqual(stdout.getvalue(), "Ready\n")
        self.assertEqual(stderr.getvalue(), "Error: Failed\n")
