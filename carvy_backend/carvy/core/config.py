"""Central configuration loaded from environment variables.

Secrets are read here but never logged or returned to clients.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_OLLAMA_HOST = "https://juncture-prelaunch-gigabyte.ngrok-free.dev"
DEFAULT_OLLAMA_MODEL = "hf.co/unsloth/Qwen3.5-9B-GGUF:UD-Q4_K_XL"

DEFAULT_MAX_UPLOAD_BYTES = 25 * 1024 * 1024

DEFAULT_ALLOWED_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://localhost:4174",
    "http://127.0.0.1:4174",
    "http://localhost:8001",
    "http://127.0.0.1:8001",
    "file://",
    "null",
    "chrome-extension://*",
)

_ENV_LOADED = False


def load_environment() -> None:
    """Load carvy_backend/.env exactly once. Existing env vars win."""
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    load_dotenv(BACKEND_ROOT / ".env")
    _ENV_LOADED = True


def _env_str(name: str, default: str) -> str:
    value = os.getenv(name)
    if value is None:
        return default
    value = value.strip()
    return value or default


def _env_int(
    name: str,
    default: int,
    warnings: list[str],
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError:
        warnings.append(f"{name} must be an integer; using {default}.")
        return default
    if minimum is not None and value < minimum:
        warnings.append(f"{name} must be >= {minimum}; using {minimum}.")
        return minimum
    if maximum is not None and value > maximum:
        warnings.append(f"{name} must be <= {maximum}; using {maximum}.")
        return maximum
    return value


def _env_csv(
    name: str,
    default: tuple[str, ...],
    warnings: list[str],
) -> tuple[str, ...]:
    raw = os.getenv(name)
    if raw is None:
        return default
    values = tuple(item.strip() for item in raw.split(",") if item.strip())
    if not values:
        warnings.append(f"{name} must contain at least one value; using defaults.")
        return default
    return values


def _env_paths(
    name: str,
    default: tuple[str, ...],
    warnings: list[str],
) -> tuple[str, ...]:
    raw = os.getenv(name)
    if raw is None:
        return default
    values = tuple(
        item.strip() for item in raw.split(os.pathsep) if item.strip()
    )
    if not values:
        warnings.append(f"{name} must contain at least one path; using defaults.")
        return default
    return values


def _env_float(
    name: str,
    default: float,
    warnings: list[str],
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        warnings.append(f"{name} must be a number; using {default}.")
        return default
    if minimum is not None and value < minimum:
        warnings.append(f"{name} must be >= {minimum}; using {minimum}.")
        return minimum
    if maximum is not None and value > maximum:
        warnings.append(f"{name} must be <= {maximum}; using {maximum}.")
        return maximum
    return value


@dataclass(frozen=True)
class LLMSettings:
    host: str
    model: str
    num_ctx: int
    retries: int
    timeout_seconds: float
    tool_result_max_chars: int


@dataclass(frozen=True)
class AppSettings:
    llm: LLMSettings
    history_max_messages: int = 12
    max_audio_bytes: int = 10 * 1024 * 1024
    max_text_chars: int = 8000
    skill_context_max_chars: int = 6000
    context_max_chars: int = 20000
    auth_token: str = ""
    extension_token: str = ""
    allowed_origins: tuple[str, ...] = DEFAULT_ALLOWED_ORIGINS
    upload_roots: tuple[str, ...] = ()
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES
    warnings: tuple[str, ...] = field(default_factory=tuple)


def get_settings() -> AppSettings:
    """Build settings from the current environment.

    Invalid values fall back to safe defaults and are reported through
    ``settings.warnings`` instead of crashing at startup.
    """
    load_environment()
    warnings: list[str] = []

    llm = LLMSettings(
        host=_env_str("OLLAMA_HOST", DEFAULT_OLLAMA_HOST),
        model=_env_str("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL),
        num_ctx=_env_int("CARVY_NUM_CTX", 65536, warnings, minimum=512),
        retries=_env_int("OLLAMA_RETRIES", 3, warnings, minimum=1, maximum=10),
        timeout_seconds=_env_float(
            "CARVY_LLM_TIMEOUT", 600.0, warnings, minimum=1.0, maximum=3600.0
        ),
        tool_result_max_chars=_env_int(
            "CARVY_TOOL_RESULT_MAX_CHARS", 12000, warnings, minimum=500
        ),
    )

    auth_token = _env_str("CARVY_AUTH_TOKEN", "")
    extension_token = _env_str("CARVY_EXTENSION_TOKEN", "")
    if not auth_token and not extension_token:
        warnings.append(
            "CARVY_AUTH_TOKEN is not set; only loopback clients can connect."
        )

    return AppSettings(
        llm=llm,
        history_max_messages=_env_int(
            "CARVY_HISTORY_MAX_MESSAGES", 12, warnings, minimum=1, maximum=100
        ),
        max_audio_bytes=_env_int(
            "CARVY_MAX_AUDIO_BYTES", 10 * 1024 * 1024, warnings, minimum=1024
        ),
        max_text_chars=_env_int(
            "CARVY_MAX_TEXT_CHARS", 8000, warnings, minimum=1
        ),
        skill_context_max_chars=_env_int(
            "CARVY_SKILL_CONTEXT_MAX_CHARS", 6000, warnings, minimum=500
        ),
        context_max_chars=_env_int(
            "CARVY_CONTEXT_MAX_CHARS", 20000, warnings, minimum=1000
        ),
        auth_token=auth_token,
        extension_token=extension_token,
        allowed_origins=_env_csv(
            "CARVY_ALLOWED_ORIGINS", DEFAULT_ALLOWED_ORIGINS, warnings
        ),
        upload_roots=_env_paths("CARVY_UPLOAD_ROOTS", (), warnings),
        max_upload_bytes=_env_int(
            "CARVY_MAX_UPLOAD_BYTES", DEFAULT_MAX_UPLOAD_BYTES, warnings, minimum=1
        ),
        warnings=tuple(warnings),
    )
