import os
import unittest
from unittest.mock import patch

from carvy.core.config import get_settings


class ConfigTests(unittest.TestCase):
    def test_reads_valid_environment_values(self):
        env = {
            "OLLAMA_HOST": "http://127.0.0.1:11434",
            "OLLAMA_MODEL": "test-model",
            "CARVY_NUM_CTX": "2048",
            "OLLAMA_RETRIES": "2",
            "CARVY_LLM_TIMEOUT": "30",
            "CARVY_TOOL_RESULT_MAX_CHARS": "2000",
            "CARVY_HISTORY_MAX_MESSAGES": "5",
            "CARVY_MAX_AUDIO_BYTES": "4096",
            "CARVY_MAX_TEXT_CHARS": "100",
            "CARVY_SKILL_CONTEXT_MAX_CHARS": "700",
            "CARVY_CONTEXT_MAX_CHARS": "3000",
            "CARVY_AUTH_TOKEN": "test-token",
            "CARVY_EXTENSION_TOKEN": "extension-token",
            "CARVY_ALLOWED_ORIGINS": "http://localhost:5173, file://",
            "CARVY_UPLOAD_ROOTS": f"C:\\Allowed{os.pathsep}D:\\Uploads",
            "CARVY_MAX_UPLOAD_BYTES": "12345",
        }
        with patch.dict(os.environ, env, clear=False):
            settings = get_settings()

        self.assertEqual(settings.llm.host, "http://127.0.0.1:11434")
        self.assertEqual(settings.llm.model, "test-model")
        self.assertEqual(settings.llm.num_ctx, 2048)
        self.assertEqual(settings.llm.retries, 2)
        self.assertEqual(settings.llm.timeout_seconds, 30.0)
        self.assertEqual(settings.llm.tool_result_max_chars, 2000)
        self.assertEqual(settings.history_max_messages, 5)
        self.assertEqual(settings.max_audio_bytes, 4096)
        self.assertEqual(settings.max_text_chars, 100)
        self.assertEqual(settings.skill_context_max_chars, 700)
        self.assertEqual(settings.context_max_chars, 3000)
        self.assertEqual(settings.auth_token, "test-token")
        self.assertEqual(settings.extension_token, "extension-token")
        self.assertEqual(
            settings.allowed_origins, ("http://localhost:5173", "file://")
        )
        self.assertEqual(settings.upload_roots, ("C:\\Allowed", "D:\\Uploads"))
        self.assertEqual(settings.max_upload_bytes, 12345)
        self.assertEqual(settings.warnings, ())

    def test_missing_token_warns_and_keeps_loopback_mode(self):
        with patch.dict(
            os.environ,
            {"CARVY_AUTH_TOKEN": "", "CARVY_EXTENSION_TOKEN": ""},
            clear=False,
        ):
            settings = get_settings()

        self.assertEqual(settings.auth_token, "")
        self.assertTrue(
            any("loopback" in warning.lower() for warning in settings.warnings)
        )

    def test_invalid_allowed_origins_falls_back(self):
        with patch.dict(os.environ, {"CARVY_ALLOWED_ORIGINS": " , "}, clear=False):
            settings = get_settings()

        self.assertTrue(settings.allowed_origins)
        self.assertTrue(
            any("CARVY_ALLOWED_ORIGINS" in warning for warning in settings.warnings)
        )

    def test_invalid_values_fall_back_safely(self):
        env = {
            "CARVY_NUM_CTX": "not-a-number",
            "OLLAMA_RETRIES": "0",
            "CARVY_LLM_TIMEOUT": "nope",
        }
        with patch.dict(os.environ, env, clear=False):
            settings = get_settings()

        self.assertEqual(settings.llm.num_ctx, 65536)
        self.assertEqual(settings.llm.retries, 1)
        self.assertEqual(settings.llm.timeout_seconds, 600.0)
        self.assertGreaterEqual(len(settings.warnings), 3)


if __name__ == "__main__":
    unittest.main()
