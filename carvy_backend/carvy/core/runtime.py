"""Persisted user preferences for provider, model and voice selection.

Secrets (API keys) stay in the environment/.env file and are never written to
this file.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .config import BACKEND_ROOT, DEFAULT_VOICE, AppSettings, get_settings

RUNTIME_SETTINGS_ENV = "CARVY_RUNTIME_SETTINGS_PATH"
DEFAULT_RUNTIME_SETTINGS_FILE = "runtime_settings.json"

PROVIDER_AUTO = "auto"
PROVIDER_OPENROUTER = "openrouter"
PROVIDER_OLLAMA = "ollama"
VALID_PROVIDERS = (PROVIDER_AUTO, PROVIDER_OPENROUTER, PROVIDER_OLLAMA)

_MODEL_RE = re.compile(r"^[A-Za-z0-9._:/@+\- ]{1,200}$")

VOICE_OPTIONS: tuple[dict[str, str], ...] = (
    {
        "id": "en-GB-RyanNeural",
        "label": "Ryan (British, male)",
        "locale": "en-GB",
        "gender": "male",
    },
    {
        "id": "en-GB-SoniaNeural",
        "label": "Sonia (British, female)",
        "locale": "en-GB",
        "gender": "female",
    },
    {
        "id": "en-GB-ThomasNeural",
        "label": "Thomas (British, male)",
        "locale": "en-GB",
        "gender": "male",
    },
    {
        "id": "en-US-GuyNeural",
        "label": "Guy (American, male)",
        "locale": "en-US",
        "gender": "male",
    },
    {
        "id": "en-US-AriaNeural",
        "label": "Aria (American, female)",
        "locale": "en-US",
        "gender": "female",
    },
    {
        "id": "en-US-JennyNeural",
        "label": "Jenny (American, female)",
        "locale": "en-US",
        "gender": "female",
    },
    {
        "id": "en-US-ChristopherNeural",
        "label": "Christopher (American, male)",
        "locale": "en-US",
        "gender": "male",
    },
    {
        "id": "en-AU-WilliamNeural",
        "label": "William (Australian, male)",
        "locale": "en-AU",
        "gender": "male",
    },
    {
        "id": "en-AU-NatashaNeural",
        "label": "Natasha (Australian, female)",
        "locale": "en-AU",
        "gender": "female",
    },
    {
        "id": "en-CA-LiamNeural",
        "label": "Liam (Canadian, male)",
        "locale": "en-CA",
        "gender": "male",
    },
    {
        "id": "en-CA-ClaraNeural",
        "label": "Clara (Canadian, female)",
        "locale": "en-CA",
        "gender": "female",
    },
    {
        "id": "en-IN-NeerjaNeural",
        "label": "Neerja (Indian, female)",
        "locale": "en-IN",
        "gender": "female",
    },
    {
        "id": "en-IN-PrabhatNeural",
        "label": "Prabhat (Indian, male)",
        "locale": "en-IN",
        "gender": "male",
    },
    {
        "id": "en-IE-ConnorNeural",
        "label": "Connor (Irish, male)",
        "locale": "en-IE",
        "gender": "male",
    },
    {
        "id": "en-NZ-MitchellNeural",
        "label": "Mitchell (New Zealand, male)",
        "locale": "en-NZ",
        "gender": "male",
    },
    {
        "id": "en-ZA-LukeNeural",
        "label": "Luke (South African, male)",
        "locale": "en-ZA",
        "gender": "male",
    },
)

VOICE_IDS = tuple(option["id"] for option in VOICE_OPTIONS)


@dataclass(frozen=True)
class RuntimePreferences:
    provider: str = PROVIDER_AUTO
    openrouter_model: str = ""
    ollama_model: str = ""
    voice: str = ""


_lock = threading.RLock()
_cache_path: Path | None = None
_cache: RuntimePreferences | None = None

_active: dict[str, Any] = {
    "provider": "",
    "model": "",
    "fallback": False,
    "reason": "",
    "updatedAt": None,
}


def settings_path() -> Path:
    override = (os.getenv(RUNTIME_SETTINGS_ENV) or "").strip()
    if override:
        return Path(override)
    return BACKEND_ROOT / DEFAULT_RUNTIME_SETTINGS_FILE


def default_voice() -> str:
    raw = (os.getenv("CARVY_VOICE") or "").strip()
    return raw if raw in VOICE_IDS else DEFAULT_VOICE


def _normalize_provider(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in {"local", "ollama"}:
        return PROVIDER_OLLAMA
    if text in {"openrouter", "auto"}:
        return text
    raise ValueError(f"Unsupported provider: {value!r}")


def _normalize_model(value: Any, field_name: str) -> str:
    model = str(value or "").strip()
    if not model:
        return ""
    if not _MODEL_RE.fullmatch(model):
        raise ValueError(
            f"{field_name} must be 1-200 characters using letters, numbers, . _ : / @ + - or spaces."
        )
    return model


def _normalize_voice(value: Any, fallback: str) -> str:
    voice = str(value or "").strip()
    if not voice:
        return fallback
    if voice not in VOICE_IDS:
        raise ValueError(f"Unsupported voice: {value!r}")
    return voice


def _normalize_preferences(raw: dict[str, Any], base: RuntimePreferences) -> RuntimePreferences:
    provider = base.provider
    openrouter_model = base.openrouter_model
    ollama_model = base.ollama_model
    voice = base.voice
    if "provider" in raw:
        provider = _normalize_provider(raw.get("provider"))
    if "openrouterModel" in raw or "openrouter_model" in raw:
        key = "openrouterModel" if "openrouterModel" in raw else "openrouter_model"
        openrouter_model = _normalize_model(raw.get(key), "openrouterModel")
    if "ollamaModel" in raw or "ollama_model" in raw:
        key = "ollamaModel" if "ollamaModel" in raw else "ollama_model"
        ollama_model = _normalize_model(raw.get(key), "ollamaModel")
    if "voice" in raw:
        voice = _normalize_voice(raw.get("voice"), default_voice())
    return RuntimePreferences(
        provider=provider,
        openrouter_model=openrouter_model,
        ollama_model=ollama_model,
        voice=voice,
    )


def _cached_preferences(path: Path) -> RuntimePreferences:
    global _cache_path, _cache
    with _lock:
        if _cache is not None and _cache_path == path:
            return _cache
        loaded = RuntimePreferences()
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            if isinstance(data, dict):
                try:
                    loaded = _normalize_preferences(data, loaded)
                except ValueError:
                    loaded = RuntimePreferences()
        _cache_path = path
        _cache = loaded
        return loaded


def get_preferences() -> RuntimePreferences:
    return _cached_preferences(settings_path())


def update_preferences(patch: dict[str, Any]) -> RuntimePreferences:
    """Validate and persist a partial runtime preferences update."""
    global _cache, _cache_path
    if not isinstance(patch, dict):
        raise ValueError("Runtime settings payload must be an object.")
    path = settings_path()
    with _lock:
        current = _cached_preferences(path)
        updated = _normalize_preferences(patch, current)
        payload = asdict(updated)
        payload["voice"] = updated.voice or default_voice()
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_suffix(path.suffix + ".tmp")
        temp_path.write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(temp_path, path)
        _cache_path = path
        _cache = updated
        return updated


def reset_preferences_cache() -> None:
    global _cache, _cache_path
    with _lock:
        _cache = None
        _cache_path = None
        _active.update(
            {
                "provider": "",
                "model": "",
                "fallback": False,
                "reason": "",
                "updatedAt": None,
            }
        )


def set_active_provider(
    provider: str,
    model: str,
    *,
    fallback: bool = False,
    reason: str = "",
) -> None:
    with _lock:
        _active.update(
            {
                "provider": str(provider or ""),
                "model": str(model or ""),
                "fallback": bool(fallback),
                "reason": str(reason or "")[:200],
                "updatedAt": time.time(),
            }
        )


def get_active_provider() -> dict[str, Any]:
    with _lock:
        return dict(_active)


def clear_active_provider() -> None:
    with _lock:
        _active.update(
            {
                "provider": "",
                "model": "",
                "fallback": False,
                "reason": "",
                "updatedAt": None,
            }
        )


def get_effective_voice(prefs: RuntimePreferences | None = None) -> str:
    prefs = prefs or get_preferences()
    return prefs.voice or default_voice()


def runtime_payload(settings: AppSettings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    prefs = get_preferences()
    active = get_active_provider()
    return {
        "provider": prefs.provider,
        "openrouterModel": prefs.openrouter_model,
        "openrouterModels": list(settings.llm.openrouter_models),
        "openrouterConfigured": bool(
            settings.llm.openrouter_api_key and settings.llm.openrouter_models
        ),
        "ollamaModel": prefs.ollama_model,
        "ollamaModelDefault": settings.llm.model,
        "providerOrder": list(settings.llm.provider_order),
        "voice": get_effective_voice(prefs),
        "voices": [dict(option) for option in VOICE_OPTIONS],
        "activeProvider": active.get("provider", ""),
        "activeModel": active.get("model", ""),
        "activeFallback": bool(active.get("fallback")),
        "activeReason": active.get("reason", ""),
    }
