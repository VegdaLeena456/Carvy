import io
import json
import os
import unittest
from unittest.mock import patch

from carvy.core.config import DEFAULT_JEV_BASE_URL, get_settings
from carvy.core.planner import build_plan
from carvy.llm.jev import JevDecisionClient, RouteDecision


class _FakeResponse:
    def __init__(self, status: int, body: dict):
        self.status = status
        self._raw = json.dumps(body).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class JevClientTests(unittest.IsolatedAsyncioTestCase):
    def test_config_reads_jev_settings(self):
        env = {
            "JEV_AI_API_KEY": "jev-test-key",
            "JEV_BASE_URL": "https://api.example.test/v1/systemone",
            "JEV_TIMEOUT": "3.5",
        }
        with patch.dict(os.environ, env, clear=False):
            settings = get_settings()

        self.assertEqual(settings.jev_api_key, "jev-test-key")
        self.assertEqual(settings.jev_base_url, "https://api.example.test/v1/systemone")
        self.assertEqual(settings.jev_timeout, 3.5)

    def test_config_uses_default_jev_base_url(self):
        with patch.dict(os.environ, {"JEV_BASE_URL": ""}, clear=False):
            settings = get_settings()
        self.assertEqual(settings.jev_base_url, DEFAULT_JEV_BASE_URL)

    async def test_missing_key_returns_none_without_http_call(self):
        client = JevDecisionClient(api_key="")
        with patch("carvy.llm.jev.urllib_request.urlopen") as urlopen:
            decision = await client.classify_route("open my notes")
        self.assertIsNone(decision)
        urlopen.assert_not_called()

    async def test_sends_bearer_header_and_parses_decision(self):
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["auth"] = req.get_header("Authorization")
            captured["timeout"] = timeout
            return _FakeResponse(
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "use_tools": True,
                                        "browser": False,
                                        "github": False,
                                        "notion": True,
                                    }
                                )
                            }
                        }
                    ]
                },
            )

        client = JevDecisionClient(
            api_key="jev-secret-token",
            base_url="https://api.typesafe.ai/v1/systemone",
            timeout_seconds=4.0,
        )
        with patch("carvy.llm.jev.urllib_request.urlopen", side_effect=fake_urlopen):
            decision = await client.classify_route("check my project roadmap")

        self.assertEqual(
            captured["url"], "https://api.typesafe.ai/v1/systemone/chat/completions"
        )
        self.assertEqual(captured["auth"], "Bearer jev-secret-token")
        self.assertEqual(captured["timeout"], 4.0)
        self.assertEqual(
            decision,
            RouteDecision(use_tools=True, browser=False, github=False, notion=True),
        )

    async def test_network_error_falls_back_to_none(self):
        client = JevDecisionClient(api_key="jev-secret-token")
        with patch(
            "carvy.llm.jev.urllib_request.urlopen",
            side_effect=OSError("connection failed"),
        ):
            decision = await client.classify_route("check my project roadmap")
        self.assertIsNone(decision)

    def test_planner_uses_route_override_only_when_regex_is_plain_chat(self):
        plan = build_plan(
            "check my project roadmap",
            browser_control_enabled=True,
            extension_connected=True,
            github_token=None,
            notion_token="ntn_test",
            route_override=RouteDecision(use_tools=True, notion=True),
        )
        self.assertTrue(plan.use_tools)
        self.assertTrue(plan.include_notion)
        self.assertFalse(plan.include_browser)

        # Regex match still wins over a conflicting route_override.
        regex_plan = build_plan(
            "open example.com",
            browser_control_enabled=True,
            extension_connected=True,
            github_token=None,
            notion_token="ntn_test",
            route_override=RouteDecision(use_tools=True, notion=True),
        )
        self.assertTrue(regex_plan.include_browser)
        self.assertFalse(regex_plan.include_notion)


if __name__ == "__main__":
    unittest.main()
