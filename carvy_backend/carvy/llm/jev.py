"""Lightweight async client for fast structured decisions via Jev AI."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any
from urllib import error as urllib_error
from urllib import request as urllib_request

DEFAULT_JEV_BASE_URL = "https://api.typesafe.ai/v1/systemone"
DEFAULT_JEV_TIMEOUT = 5.0


@dataclass(frozen=True)
class RouteDecision:
    use_tools: bool
    browser: bool = False
    github: bool = False
    notion: bool = False
    source: str = "jev"


class JevDecisionClient:
    """Async wrapper over Jev's HTTP endpoint with safe fallback on failure."""

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_JEV_BASE_URL,
        timeout_seconds: float = DEFAULT_JEV_TIMEOUT,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or DEFAULT_JEV_BASE_URL).strip().rstrip("/")
        self.timeout_seconds = max(0.5, float(timeout_seconds))

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def _post_sync(self, path: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any] | None]:
        url = f"{self.base_url}/{path.lstrip('/')}" if path else self.base_url
        body = json.dumps(payload).encode("utf-8")
        req = urllib_request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "Carvy-Backend/1.0",
            },
        )
        try:
            with urllib_request.urlopen(req, timeout=self.timeout_seconds) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                parsed = json.loads(raw) if raw.strip() else {}
                return int(getattr(resp, "status", 200)), (
                    parsed if isinstance(parsed, dict) else {"raw": parsed}
                )
        except urllib_error.HTTPError as exc:
            return int(exc.code), None
        except Exception:
            return 0, None

    async def probe(self) -> int:
        """Check endpoint reachability and return HTTP status code (0 on network error)."""
        if not self.configured:
            return 0
        status, _ = await asyncio.to_thread(
            self._post_sync,
            "chat/completions",
            {
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 1,
            },
        )
        return status

    async def decide(
        self,
        prompt: str,
        instruction: str,
    ) -> dict[str, Any] | None:
        """Request a structured JSON decision; returns None on error/unconfigured."""
        if not self.configured:
            return None
        status, data = await asyncio.to_thread(
            self._post_sync,
            "chat/completions",
            {
                "messages": [
                    {"role": "system", "content": instruction},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0,
                "max_tokens": 128,
            },
        )
        if status < 200 or status >= 300 or not isinstance(data, dict):
            return None

        content = _extract_content(data)
        if not content:
            return None
        try:
            parsed = json.loads(content)
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None

    async def classify_route(self, prompt: str) -> RouteDecision | None:
        """Classify whether a user prompt needs browser, github, or notion tools."""
        if not self.configured or not (prompt or "").strip():
            return None
        instruction = (
            "Return ONLY a JSON object with boolean keys: "
            "use_tools, browser, github, notion."
        )
        result = await self.decide(prompt, instruction)
        if not isinstance(result, dict):
            return None
        browser = result.get("browser") is True
        github = result.get("github") is True
        notion = result.get("notion") is True
        use_tools = (result.get("use_tools") is True) or browser or github or notion
        return RouteDecision(
            use_tools=use_tools,
            browser=browser,
            github=github,
            notion=notion,
        )


def _extract_content(data: dict[str, Any]) -> str:
    choices = data.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            message = first.get("message")
            if isinstance(message, dict) and isinstance(message.get("content"), str):
                return message["content"].strip()
            if isinstance(first.get("text"), str):
                return first["text"].strip()
    if isinstance(data.get("content"), str):
        return data["content"].strip()
    return ""
