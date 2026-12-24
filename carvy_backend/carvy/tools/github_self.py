"""Authenticated read-only GitHub account and repository tools."""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .base import ToolSpec


def _github_get(path: str, token: str, *, timeout: float = 12.0) -> Any:
    url = f"https://api.github.com{path}"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Carvy-Assistant/1.0",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"GitHub API HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"GitHub API connection error: {exc.reason}") from exc


def github_self_tool_specs(token: str) -> list[ToolSpec]:
    """Build read-only tools for the authenticated GitHub user and repositories."""
    clean_token = (token or "").strip()
    if not clean_token:
        return []

    async def get_authenticated_user(_arguments: dict[str, Any]) -> str:
        data = await asyncio.to_thread(_github_get, "/user", clean_token)
        public_repos = int(data.get("public_repos") or 0)
        total_private = int(data.get("total_private_repos") or 0)
        owned_private = int(data.get("owned_private_repos") or 0)
        summary = {
            "login": data.get("login"),
            "name": data.get("name"),
            "html_url": data.get("html_url"),
            "public_repos": public_repos,
            "total_private_repos": total_private,
            "owned_private_repos": owned_private,
            "total_accessible_repos": public_repos + total_private,
            "followers": data.get("followers"),
            "following": data.get("following"),
        }
        return json.dumps(summary, indent=2)

    async def list_my_repositories(arguments: dict[str, Any]) -> str:
        visibility = str(arguments.get("visibility") or "all").strip().lower()
        if visibility not in {"all", "public", "private"}:
            visibility = "all"
        try:
            limit = int(arguments.get("limit") or 30)
        except (TypeError, ValueError):
            limit = 30
        limit = max(1, min(100, limit))

        user_data, repos_data = await asyncio.gather(
            asyncio.to_thread(_github_get, "/user", clean_token),
            asyncio.to_thread(
                _github_get,
                f"/user/repos?visibility={urllib.parse.quote(visibility)}&sort=updated&per_page={limit}",
                clean_token,
            ),
        )
        repos = [
            {
                "full_name": repo.get("full_name"),
                "name": repo.get("name"),
                "private": bool(repo.get("private")),
                "language": repo.get("language"),
                "stargazers_count": repo.get("stargazers_count", 0),
                "updated_at": repo.get("updated_at"),
                "html_url": repo.get("html_url"),
            }
            for repo in (repos_data if isinstance(repos_data, list) else [])
        ]
        public_repos = int(user_data.get("public_repos") or 0)
        total_private = int(user_data.get("total_private_repos") or 0)
        payload = {
            "login": user_data.get("login"),
            "public_repos": public_repos,
            "total_private_repos": total_private,
            "total_accessible_repos": public_repos + total_private,
            "returned_count": len(repos),
            "visibility": visibility,
            "repositories": repos,
        }
        return json.dumps(payload, indent=2)

    return [
        ToolSpec(
            name="github_get_authenticated_user",
            description=(
                "Get the currently authenticated user's GitHub profile (login, name, "
                "public_repos, total_private_repos, total_accessible_repos)."
            ),
            parameters={
                "type": "object",
                "properties": {},
                "required": [],
            },
            handler=get_authenticated_user,
            source="github",
            requires_approval=False,
        ),
        ToolSpec(
            name="github_list_my_repositories",
            description=(
                "List the authenticated user's own GitHub repositories and return the "
                "exact public, private, and total repository counts."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "visibility": {
                        "type": "string",
                        "enum": ["all", "public", "private"],
                        "description": "Filter repositories by visibility (default: all).",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of repositories to return (1-100, default 30).",
                    },
                },
                "required": [],
            },
            handler=list_my_repositories,
            source="github",
            requires_approval=False,
        ),
    ]
