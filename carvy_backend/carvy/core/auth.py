"""Authentication and origin checks for WebSocket endpoints.

Local desktop clients may connect without a token. As soon as
``CARVY_AUTH_TOKEN`` (or a separate ``CARVY_EXTENSION_TOKEN``) is configured,
the matching token is required for every connection, including loopback.
Non-loopback clients are always rejected when no token is configured.
"""

from __future__ import annotations

import hmac
import ipaddress
from dataclasses import dataclass
from typing import Mapping, Sequence


@dataclass(frozen=True)
class AuthDecision:
    allowed: bool
    reason: str = ""


def _clean(value: str | None) -> str:
    return (value or "").strip()


def is_loopback_host(host: str | None) -> bool:
    value = _clean(host).strip("[]").lower()
    if value in {"localhost", "::1", "0:0:0:0:0:0:0:1"}:
        return True
    if value.startswith("::ffff:"):
        value = value[7:]
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


def origin_is_allowed(origin: str | None, allowed_origins: Sequence[str]) -> bool:
    value = _clean(origin).rstrip("/")
    if not value or value.lower() in {"null", "file://"}:
        return False
    for allowed in allowed_origins:
        candidate = _clean(allowed)
        if not candidate or candidate.lower() in {"null", "file://"}:
            continue
        if candidate == "*":
            return True
        if candidate.endswith("*") and value.startswith(candidate[:-1]):
            return True
        if value == candidate.rstrip("/"):
            return True
    return False


def extract_token(
    headers: Mapping[str, str], query_params: Mapping[str, str]
) -> str:
    authorization = _clean(headers.get("authorization"))
    if authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        if token:
            return token

    header_token = _clean(headers.get("x-carvy-token"))
    if header_token:
        return header_token

    return _clean(query_params.get("token") or query_params.get("access_token"))


def tokens_match(provided: str, expected: str) -> bool:
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided, expected)


def authorize_connection(
    *,
    headers: Mapping[str, str],
    query_params: Mapping[str, str],
    client_host: str | None,
    auth_token: str,
    allowed_origins: Sequence[str],
    allow_missing_origin: bool = False,
) -> AuthDecision:
    origin = headers.get("origin")
    if not (allow_missing_origin and not _clean(origin)):
        if not origin_is_allowed(origin, allowed_origins):
            return AuthDecision(False, "Origin is not allowed.")

    expected = _clean(auth_token)
    if expected:
        provided = extract_token(headers, query_params)
        if not tokens_match(provided, expected):
            return AuthDecision(False, "Missing or invalid authentication token.")
        return AuthDecision(True)

    if not is_loopback_host(client_host):
        return AuthDecision(
            False,
            "No authentication token is configured; only loopback clients may connect.",
        )
    return AuthDecision(True)
