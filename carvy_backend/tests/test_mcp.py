import unittest

from carvy.tools.mcp import (
    github_server_spec,
    mcp_tool_specs,
    notion_server_spec,
)


class FakeTool:
    def __init__(self, name, description="", schema=None):
        self.name = name
        self.description = description
        self.inputSchema = schema or {"type": "object", "properties": {}}


class FakeSession:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))

        class Result:
            content = [type("Item", (), {"text": f"{name}:{arguments}"})()]

        return Result()


class MCPTests(unittest.IsolatedAsyncioTestCase):
    def test_github_spec_includes_token(self):
        name, params = github_server_spec("gh-token")

        self.assertEqual(name, "github")
        self.assertEqual(params.env["GITHUB_PERSONAL_ACCESS_TOKEN"], "gh-token")

    def test_notion_spec_includes_headers(self):
        name, params = notion_server_spec("ntn-token")

        self.assertEqual(name, "notion")
        self.assertEqual(params.env["NOTION_TOKEN"], "ntn-token")
        self.assertIn("Bearer ntn-token", params.env["OPENAPI_MCP_HEADERS"])

    def test_allowlist_excludes_other_tools(self):
        specs = mcp_tool_specs(
            FakeSession(),
            [FakeTool("allowed"), FakeTool("blocked")],
            allowlist={"allowed"},
        )

        self.assertEqual([spec.name for spec in specs], ["allowed"])

    def test_exclude_removes_tools(self):
        specs = mcp_tool_specs(
            FakeSession(),
            [FakeTool("keep"), FakeTool("shutdown_browser")],
            exclude={"shutdown_browser"},
        )

        self.assertEqual([spec.name for spec in specs], ["keep"])

    async def test_tool_spec_calls_session(self):
        session = FakeSession()
        spec = mcp_tool_specs(session, [FakeTool("demo")])[0]

        result = await spec.handler({"value": 1})

        self.assertEqual(result, "demo:{'value': 1}")
        self.assertEqual(session.calls, [("demo", {"value": 1})])


if __name__ == "__main__":
    unittest.main()
