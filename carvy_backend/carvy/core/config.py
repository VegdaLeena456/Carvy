"""Central configuration loaded from environment variables.

Secrets are read here but never logged or returned to clients.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_OLLAMA_HOST = "https://juncture-prelaunch-gigabyte.ngrok-free.dev"
DEFAULT_OLLAMA_MODEL = "hf.co/unsloth/Qwen3.5-9B-GGUF:UD-Q4_K_XL"
DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OPENROUTER_MODELS = ("openrouter/free",)
DEFAULT_OPENROUTER_TIMEOUT = 120.0
DEFAULT_PROVIDER_ORDER = ("openrouter", "ollama")
DEFAULT_VOICE = "en-GB-RyanNeural"
DEFAULT_JEV_BASE_URL = "https://api.typesafe.ai/v1/systemone"
DEFAULT_JEV_TIMEOUT = 5.0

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
)

DEFAULT_EXTENSION_ALLOWED_ORIGINS = (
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


def _env_list(
    name: str,
    default: tuple[str, ...],
    warnings: list[str],
) -> tuple[str, ...]:
    """Parse a JSON array or comma-separated list from the environment."""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    text = raw.strip()
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except ValueError:
            warnings.append(
                f"{name} must be a JSON list or comma-separated values; using defaults."
            )
            return default
        if not isinstance(parsed, list):
            warnings.append(
                f"{name} must be a JSON list or comma-separated values; using defaults."
            )
            return default
        values = tuple(str(item).strip() for item in parsed if str(item).strip())
    else:
        values = tuple(item.strip() for item in text.split(",") if item.strip())
    if not values:
        warnings.append(f"{name} must contain at least one value; using defaults.")
        return default
    return values


_PROVIDER_ALIASES = {
    "openrouter": "openrouter",
    "ollama": "ollama",
    "local": "ollama",
}


def _parse_provider_order(
    name: str,
    default: tuple[str, ...],
    warnings: list[str],
) -> tuple[str, ...]:
    raw_values = _env_list(name, default, warnings)
    normalized: list[str] = []
    for value in raw_values:
        mapped = _PROVIDER_ALIASES.get(value.strip().lower())
        if mapped is None:
            warnings.append(f"{name} contains unknown provider '{value}'; ignoring it.")
            continue
        if mapped not in normalized:
            normalized.append(mapped)
    if not normalized:
        warnings.append(
            f"{name} must contain at least one supported provider; using defaults."
        )
        return default
    return tuple(normalized)


def _parse_openrouter_models(
    name: str,
    default: tuple[str, ...],
    warnings: list[str],
) -> tuple[str, ...]:
    raw_values = _env_list(name, default, warnings)
    normalized: list[str] = []
    for value in raw_values:
        model = value.strip()
        if model and model not in normalized:
            normalized.append(model)
    if not normalized:
        warnings.append(f"{name} must contain at least one model; using defaults.")
        return default
    return tuple(normalized)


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
    provider_order: tuple[str, ...] = DEFAULT_PROVIDER_ORDER
    openrouter_models: tuple[str, ...] = DEFAULT_OPENROUTER_MODELS
    openrouter_base_url: str = DEFAULT_OPENROUTER_BASE_URL
    openrouter_api_key: str = field(default="", repr=False)
    openrouter_timeout_seconds: float = DEFAULT_OPENROUTER_TIMEOUT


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
    desktop_agent_token: str = ""
    allowed_origins: tuple[str, ...] = DEFAULT_ALLOWED_ORIGINS
    allow_remote_settings: bool = False
    upload_roots: tuple[str, ...] = ()
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES
    jev_api_key: str = ""
    jev_base_url: str = DEFAULT_JEV_BASE_URL
    jev_timeout: float = DEFAULT_JEV_TIMEOUT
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
            "CARVY_LLM_TIMEOUT", 1000.0, warnings, minimum=1.0, maximum=3600.0
        ),
        tool_result_max_chars=_env_int(
            "CARVY_TOOL_RESULT_MAX_CHARS", 12000, warnings, minimum=500
        ),
        provider_order=_parse_provider_order(
            "LLM_PROVIDER_ORDER", DEFAULT_PROVIDER_ORDER, warnings
        ),
        openrouter_models=_parse_openrouter_models(
            "OPENROUTER_MODELS", DEFAULT_OPENROUTER_MODELS, warnings
        ),
        openrouter_base_url=_env_str(
            "OPENROUTER_BASE_URL", DEFAULT_OPENROUTER_BASE_URL
        ),
        openrouter_api_key=_env_str("OPENROUTER_API_KEY", ""),
        openrouter_timeout_seconds=_env_float(
            "OPENROUTER_TIMEOUT",
            DEFAULT_OPENROUTER_TIMEOUT,
            warnings,
            minimum=1.0,
            maximum=3600.0,
        ),
    )

    auth_token = _env_str("CARVY_AUTH_TOKEN", "")
    extension_token = _env_str("CARVY_EXTENSION_TOKEN", "")
    desktop_agent_token = _env_str("CARVY_DESKTOP_AGENT_TOKEN", "")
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
        desktop_agent_token=desktop_agent_token,
        allowed_origins=_env_csv(
            "CARVY_ALLOWED_ORIGINS", DEFAULT_ALLOWED_ORIGINS, warnings
        ),
        allow_remote_settings=_env_str("CARVY_ALLOW_REMOTE_SETTINGS", "") in {"1", "true", "yes"},
        upload_roots=_env_paths("CARVY_UPLOAD_ROOTS", (), warnings),
        max_upload_bytes=_env_int(
            "CARVY_MAX_UPLOAD_BYTES", DEFAULT_MAX_UPLOAD_BYTES, warnings, minimum=1
        ),
        jev_api_key=_env_str("JEV_AI_API_KEY", ""),
        jev_base_url=_env_str("JEV_BASE_URL", DEFAULT_JEV_BASE_URL),
        jev_timeout=_env_float(
            "JEV_TIMEOUT", DEFAULT_JEV_TIMEOUT, warnings, minimum=0.5, maximum=60.0
        ),
        warnings=tuple(warnings),
    )
