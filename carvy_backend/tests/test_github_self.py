import asyncio
import json
import unittest
from unittest.mock import patch

from carvy.tools.github_self import github_self_tool_specs


class GitHubSelfToolTests(unittest.TestCase):
    def test_empty_token_returns_no_tools(self):
        self.assertEqual(github_self_tool_specs(""), [])

    def test_get_authenticated_user_and_list_repos(self):
        specs = {spec.name: spec for spec in github_self_tool_specs("ghp_test_token")}
        self.assertIn("github_get_authenticated_user", specs)
        self.assertIn("github_list_my_repositories", specs)
        self.assertFalse(specs["github_get_authenticated_user"].requires_approval)
        self.assertFalse(specs["github_list_my_repositories"].requires_approval)

        def fake_get(path: str, token: str, *, timeout: float = 12.0):
            self.assertEqual(token, "ghp_test_token")
            if path == "/user":
                return {
                    "login": "leena-dev",
                    "name": "Leena",
                    "html_url": "https://github.com/leena-dev",
                    "public_repos": 12,
                    "total_private_repos": 5,
                    "owned_private_repos": 5,
                    "followers": 10,
                    "following": 4,
                }
            if path.startswith("/user/repos"):
                return [
                    {
                        "full_name": "leena-dev/Carvy-assistant",
                        "name": "Carvy-assistant",
                        "private": False,
                        "language": "Python",
                        "stargazers_count": 3,
                        "updated_at": "2026-12-17T00:00:00Z",
                        "html_url": "https://github.com/leena-dev/Carvy-assistant",
                    }
                ]
            raise AssertionError(f"Unexpected path: {path}")

        with patch("carvy.tools.github_self._github_get", side_effect=fake_get):
            user_out = json.loads(
                asyncio.run(specs["github_get_authenticated_user"].handler({}))
            )
            self.assertEqual(user_out["login"], "leena-dev")
            self.assertEqual(user_out["total_accessible_repos"], 17)

            repos_out = json.loads(
                asyncio.run(
                    specs["github_list_my_repositories"].handler(
                        {"visibility": "all", "limit": 10}
                    )
                )
            )
            self.assertEqual(repos_out["total_accessible_repos"], 17)
            self.assertEqual(repos_out["returned_count"], 1)
            self.assertEqual(
                repos_out["repositories"][0]["full_name"], "leena-dev/Carvy-assistant"
            )


if __name__ == "__main__":
    unittest.main()
