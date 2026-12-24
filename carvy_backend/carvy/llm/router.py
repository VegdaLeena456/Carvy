"""Ordered provider/model fallback chain for Carvy's LLM calls."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from typing import Any, Callable

from carvy.core.config import AppSettings
from carvy.core.runtime import (
    PROVIDER_OLLAMA,
    PROVIDER_OPENROUTER,
    RuntimePreferences,
    get_preferences,
)

from .base import (
    LLMConnectionError,
    LLMContextError,
    LLMError,
    LLMProvider,
    LLMResponse,
    TextCallback,
)
from .openrouter import OpenRouterProvider

ActiveObserver = Callable[[str, str, bool, str], None]


@dataclass
class ProviderCandidate:
    provider: str
    model: str
    client: LLMProvider
    fallback: bool = False
    fallback_reason: str = ""


def _short_reason(value: Any) -> str:
    text = str(value or "").strip().replace("\n", " ")
    return text[:200]


def _as_llm_error(exc: Exception) -> LLMError:
    if isinstance(exc, LLMError):
        return exc
    text = _short_reason(exc)
    return LLMError(text or "The AI provider request failed.")


class ProviderRouter(LLMProvider):
    """Tries each provider/model candidate in order until one succeeds."""

    def __init__(
        self,
        candidates: list[ProviderCandidate],
        *,
        on_active: ActiveObserver | None = None,
    ) -> None:
        self.candidates = list(candidates)
        self._on_active = on_active
        self._last_active: tuple[str, str] = ("", "")

    @property
    def active(self) -> tuple[str, str]:
        return self._last_active

    def _notify(
        self,
        candidate: ProviderCandidate,
        *,
        fallback: bool,
        reason: str = "",
    ) -> None:
        self._last_active = (candidate.provider, candidate.model)
        if self._on_active is not None:
            try:
                self._on_active(
                    candidate.provider,
                    candidate.model,
                    bool(fallback),
                    _short_reason(reason),
                )
            except Exception:
                pass

    def _final_error(self, last_error: LLMError | None) -> LLMError:
        if last_error is None:
            return LLMError("No AI providers are configured.")
        if isinstance(last_error, LLMContextError):
            return last_error
        prefix = "All AI providers failed" if len(self.candidates) > 1 else None
        message = (
            f"{prefix}. Last error: {last_error}" if prefix else str(last_error)
        )
        if isinstance(last_error, LLMConnectionError):
            return LLMConnectionError(message)
        return LLMError(message)

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        options: dict[str, Any] | None = None,
    ) -> LLMResponse:
        last_error: LLMError | None = None
        for index, candidate in enumerate(self.candidates):
            fallback = candidate.fallback or index > 0
            reason = (
                _short_reason(last_error)
                if fallback and last_error
                else candidate.fallback_reason
            )
            self._notify(candidate, fallback=fallback, reason=reason)
            try:
                response = await candidate.client.chat(
                    messages, tools=tools, options=options
                )
                if not (response.content or "").strip() and not response.tool_calls:
                    raise LLMError(
                        f"{candidate.provider} model {candidate.model} returned an empty response."
                    )
                return response
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_error = _as_llm_error(exc)
                continue
        raise self._final_error(last_error)

    async def stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        options: dict[str, Any] | None = None,
        on_text: TextCallback | None = None,
    ) -> str:
        last_error: LLMError | None = None
        for index, candidate in enumerate(self.candidates):
            fallback = candidate.fallback or index > 0
            emitted = False

            def guarded(piece: str) -> Any:
                nonlocal emitted
                if piece:
                    emitted = True
                if on_text is not None:
                    return on_text(piece)
                return None

            reason = (
                _short_reason(last_error)
                if fallback and last_error
                else candidate.fallback_reason
            )
            self._notify(candidate, fallback=fallback, reason=reason)
            try:
                reply = await candidate.client.stream(
                    messages,
                    tools=tools,
                    options=options,
                    on_text=guarded,
                )
                if not (reply or "").strip() and not emitted:
                    raise LLMError(
                        f"{candidate.provider} model {candidate.model} returned an empty response."
                    )
                return reply or ""
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_error = _as_llm_error(exc)
                if emitted:
                    raise last_error from exc
                continue
        raise self._final_error(last_error)

    async def aclose(self) -> None:
        for candidate in self.candidates:
            try:
                await candidate.client.aclose()
            except Exception:
                continue


def ordered_openrouter_models(
    settings: AppSettings, prefs: RuntimePreferences
) -> list[str]:
    selected = (prefs.openrouter_model or "").strip()
    models: list[str] = []
    if selected:
        models.append(selected)
    for model in settings.llm.openrouter_models:
        name = str(model).strip()
        if name and name not in models:
            models.append(name)
    return models


def provider_order_for(
    settings: AppSettings, prefs: RuntimePreferences
) -> tuple[str, ...]:
    if prefs.provider == PROVIDER_OLLAMA:
        return (PROVIDER_OLLAMA,)
    if prefs.provider == PROVIDER_OPENROUTER:
        return (PROVIDER_OPENROUTER, PROVIDER_OLLAMA)
    order = tuple(settings.llm.provider_order or (PROVIDER_OLLAMA,))
    return order or (PROVIDER_OLLAMA,)


def build_provider_router(
    settings: AppSettings,
    prefs: RuntimePreferences | None = None,
    *,
    on_active: ActiveObserver | None = None,
) -> ProviderRouter:
    prefs = prefs or get_preferences()
    order = provider_order_for(settings, prefs)
    candidates: list[ProviderCandidate] = []
    fallback_reason = ""

    for name in order:
        if name == PROVIDER_OPENROUTER:
            if not settings.llm.openrouter_api_key:
                fallback_reason = (
                    fallback_reason or "OpenRouter API key is not configured."
                )
                continue
            models = ordered_openrouter_models(settings, prefs)
            if not models:
                fallback_reason = (
                    fallback_reason or "No OpenRouter models are configured."
                )
                continue
            for model in models:
                candidates.append(
                    ProviderCandidate(
                        provider=PROVIDER_OPENROUTER,
                        model=model,
                        client=OpenRouterProvider(settings.llm, model),
                    )
                )
        elif name == PROVIDER_OLLAMA:
            from .ollama import OllamaProvider

            model = prefs.ollama_model or settings.llm.model
            candidates.append(
                ProviderCandidate(
                    provider=PROVIDER_OLLAMA,
                    model=model,
                    client=OllamaProvider(replace(settings.llm, model=model)),
                    fallback=not candidates and bool(fallback_reason),
                    fallback_reason=fallback_reason if not candidates else "",
                )
            )

    if not candidates:
        from .ollama import OllamaProvider

        model = prefs.ollama_model or settings.llm.model
        candidates.append(
            ProviderCandidate(
                provider=PROVIDER_OLLAMA,
                model=model,
                client=OllamaProvider(replace(settings.llm, model=model)),
            )
        )

    return ProviderRouter(candidates, on_active=on_active)
