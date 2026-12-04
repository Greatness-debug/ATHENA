import unittest
from unittest.mock import Mock

from core.permissions import PermissionLevel
from core.tool_registry import ToolRegistry


class ToolRegistryTests(unittest.TestCase):

    def test_independent_tool_runs_without_approval(self):
        approval = Mock(return_value="n")
        registry = ToolRegistry(approval_provider=approval)

        registry.register(
            "get_time",
            PermissionLevel.INDEPENDENT,
            lambda: "Time retrieved."
        )

        result = registry.execute("get_time")

        self.assertEqual(result, "Time retrieved.")
        approval.assert_not_called()

    def test_unapproved_tool_is_blocked(self):
        registry = ToolRegistry(
            approval_provider=lambda _: "n"
        )
        handler = Mock(return_value="Executed.")

        registry.register(
            "delete_file",
            PermissionLevel.EXPLICIT_APPROVAL,
            handler
        )

        result = registry.execute("delete_file")

        self.assertIn("Blocked", result)
        handler.assert_not_called()

    def test_approved_tool_runs(self):
        registry = ToolRegistry(
            approval_provider=lambda _: "y"
        )

        registry.register(
            "delete_file",
            PermissionLevel.EXPLICIT_APPROVAL,
            lambda: "SIMULATION ONLY"
        )

        result = registry.execute("delete_file")

        self.assertEqual(result, "SIMULATION ONLY")

    def test_unknown_tool_is_rejected(self):
        registry = ToolRegistry()

        result = registry.execute("unknown_tool")

        self.assertIn("unknown tool", result)

    def test_approval_prompt_shows_inputs(self):
        approval = Mock(return_value="n")
        registry = ToolRegistry(approval_provider=approval)
        registry.register(
            "delete_file",
            PermissionLevel.EXPLICIT_APPROVAL,
            Mock(),
        )

        registry.execute("delete_file", "notes.txt", force=True)

        prompt = approval.call_args.args[0]
        self.assertIn("'notes.txt'", prompt)
        self.assertIn("force=True", prompt)
        self.assertIn("EXPLICIT_APPROVAL", prompt)

    def test_input_cannot_fake_extra_prompt_lines(self):
        approval = Mock(return_value="n")
        registry = ToolRegistry(approval_provider=approval)
        registry.register("delete_file", PermissionLevel.CONFIRM, Mock())

        registry.execute("delete_file", "safe.txt\nApproved already")

        prompt = approval.call_args.args[0]
        self.assertNotIn("\nApproved already", prompt)


if __name__ == "__main__":
    unittest.main()
