import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from carvy.core.config import AppSettings, LLMSettings
from carvy.core.runtime import (
    clear_active_provider,
    get_preferences,
    reset_preferences_cache,
    runtime_payload,
    set_active_provider,
    update_preferences,
)


def make_settings(**llm_overrides):
    llm = LLMSettings(
        host="http://127.0.0.1:11434",
        model="qwen-default",
        num_ctx=4096,
        retries=1,
        timeout_seconds=10.0,
        tool_result_max_chars=500,
        provider_order=("openrouter", "ollama"),
        openrouter_models=("model/one:free", "model/two:free"),
        **{"openrouter_api_key": "secret-key", **llm_overrides},
    )
    return AppSettings(llm=llm)


class RuntimePreferencesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "runtime_settings.json"
        self.env_patch = patch.dict(
            "os.environ", {"CARVY_RUNTIME_SETTINGS_PATH": str(self.path)}
        )
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        reset_preferences_cache()
        self.addCleanup(reset_preferences_cache)

    def test_updates_merge_and_persist(self):
        update_preferences({"provider": "local", "voice": "en-US-AriaNeural"})
        prefs = update_preferences({"ollamaModel": "qwen-custom"})

        self.assertEqual(prefs.provider, "ollama")
        self.assertEqual(prefs.openrouter_model, "")
        self.assertEqual(prefs.ollama_model, "qwen-custom")
        self.assertEqual(prefs.voice, "en-US-AriaNeural")

        reset_preferences_cache()
        reloaded = get_preferences()
        self.assertEqual(reloaded.provider, "ollama")
        self.assertEqual(reloaded.ollama_model, "qwen-custom")
        self.assertEqual(reloaded.voice, "en-US-AriaNeural")
        self.assertNotIn("secret-key", self.path.read_text(encoding="utf-8"))

    def test_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            update_preferences({"provider": "unknown"})
        with self.assertRaises(ValueError):
            update_preferences({"voice": "not-a-voice"})
        with self.assertRaises(ValueError):
            update_preferences({"openrouterModel": "bad model\nname"})
        with self.assertRaises(ValueError):
            update_preferences(["not", "a", "dict"])

    def test_runtime_payload_reports_active_model(self):
        update_preferences(
            {"provider": "openrouter", "openrouterModel": "model/two:free"}
        )
        set_active_provider(
            "openrouter",
            "model/two:free",
            fallback=True,
            reason="rate limited",
        )
        self.addCleanup(clear_active_provider)

        payload = runtime_payload(make_settings())

        self.assertEqual(payload["provider"], "openrouter")
        self.assertEqual(payload["openrouterModel"], "model/two:free")
        self.assertEqual(payload["openrouterModels"], ["model/one:free", "model/two:free"])
        self.assertTrue(payload["openrouterConfigured"])
        self.assertEqual(payload["ollamaModelDefault"], "qwen-default")
        self.assertEqual(payload["voice"], "en-GB-RyanNeural")
        self.assertEqual(payload["activeProvider"], "openrouter")
        self.assertEqual(payload["activeModel"], "model/two:free")
        self.assertTrue(payload["activeFallback"])
        self.assertEqual(payload["activeReason"], "rate limited")
        self.assertTrue(any(option["id"] == "en-US-AriaNeural" for option in payload["voices"]))

    def test_missing_openrouter_key_is_reported(self):
        payload = runtime_payload(make_settings(openrouter_api_key=""))
        self.assertFalse(payload["openrouterConfigured"])


if __name__ == "__main__":
    unittest.main()
