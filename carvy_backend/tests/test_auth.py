import os
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import main
from carvy.core.auth import (
    authorize_connection,
    extract_token,
    is_loopback_host,
    origin_is_allowed,
    tokens_match,
)


class AuthHelperTests(unittest.TestCase):
    def authorize(self, **overrides):
        values = {
            "headers": {"origin": "http://localhost:5173"},
            "query_params": {},
            "client_host": "127.0.0.1",
            "auth_token": "",
            "allowed_origins": ("http://localhost:5173",),
        }
        values.update(overrides)
        return authorize_connection(**values)

    def test_loopback_hosts_are_recognized(self):
        for host in (
            "127.0.0.1",
            "localhost",
            "::1",
            "[::1]",
            "::ffff:127.0.0.1",
            "127.10.0.2",
        ):
            self.assertTrue(is_loopback_host(host), host)
        self.assertFalse(is_loopback_host("10.0.0.5"))
        self.assertFalse(is_loopback_host(None))

    def test_origin_allowlist(self):
        allowed = ("http://localhost:5173", "file://", "null")
        self.assertFalse(origin_is_allowed(None, allowed))
        self.assertFalse(origin_is_allowed("", allowed))
        self.assertFalse(origin_is_allowed("null", allowed))
        self.assertFalse(origin_is_allowed("file://", allowed))
        self.assertTrue(origin_is_allowed("http://localhost:5173/", allowed))
        self.assertFalse(origin_is_allowed("https://evil.example", allowed))
        self.assertTrue(origin_is_allowed("https://anything.example", ("*",)))

    def test_origin_allowlist_supports_scheme_prefix_wildcards(self):
        allowed = ("chrome-extension://*",)
        self.assertTrue(
            origin_is_allowed("chrome-extension://abcdefghijklmnop", allowed)
        )
        self.assertFalse(origin_is_allowed("https://evil.example", allowed))
        self.assertFalse(origin_is_allowed("chrome-extensionx://abc", allowed))

    def test_chrome_extension_origin_is_only_for_extension_endpoint(self):
        from carvy.core.config import (
            DEFAULT_ALLOWED_ORIGINS,
            DEFAULT_EXTENSION_ALLOWED_ORIGINS,
        )

        self.assertFalse(
            origin_is_allowed(
                "chrome-extension://abcdefghijklmnop", DEFAULT_ALLOWED_ORIGINS
            )
        )
        self.assertFalse(origin_is_allowed("null", DEFAULT_ALLOWED_ORIGINS))
        self.assertFalse(origin_is_allowed("file://", DEFAULT_ALLOWED_ORIGINS))
        self.assertTrue(
            origin_is_allowed(
                "chrome-extension://abcdefghijklmnop",
                DEFAULT_EXTENSION_ALLOWED_ORIGINS,
            )
        )

    def test_extract_token_prefers_bearer_then_header_then_query(self):
        headers = {
            "authorization": "Bearer bearer-token",
            "x-carvy-token": "header-token",
        }
        self.assertEqual(extract_token(headers, {"token": "query-token"}), "bearer-token")
        self.assertEqual(
            extract_token({"x-carvy-token": "header-token"}, {"token": "query-token"}),
            "header-token",
        )
        self.assertEqual(extract_token({}, {"token": "query-token"}), "query-token")
        self.assertEqual(extract_token({}, {"access_token": "query-token"}), "query-token")
        self.assertEqual(extract_token({}, {}), "")

    def test_tokens_match_is_exact_and_rejects_empty(self):
        self.assertTrue(tokens_match("secret", "secret"))
        self.assertFalse(tokens_match("secret", "Secret"))
        self.assertFalse(tokens_match("", ""))
        self.assertFalse(tokens_match("secret", ""))

    def test_loopback_is_allowed_when_no_token_is_configured(self):
        self.assertTrue(self.authorize().allowed)

    def test_remote_clients_are_rejected_when_no_token_is_configured(self):
        decision = self.authorize(client_host="10.0.0.5")
        self.assertFalse(decision.allowed)

    def test_configured_token_is_required_even_on_loopback(self):
        self.assertFalse(self.authorize(auth_token="secret").allowed)
        self.assertTrue(
            self.authorize(auth_token="secret", query_params={"token": "secret"}).allowed
        )
        self.assertTrue(
            self.authorize(
                auth_token="secret",
                headers={"authorization": "Bearer secret", "origin": "http://localhost:5173"},
                client_host="10.0.0.5",
            ).allowed
        )
        self.assertFalse(
            self.authorize(auth_token="secret", query_params={"token": "wrong"}).allowed
        )

    def test_bad_origin_is_rejected_even_with_a_valid_token(self):
        decision = self.authorize(
            auth_token="secret",
            query_params={"token": "secret"},
            headers={"origin": "https://evil.example"},
        )
        self.assertFalse(decision.allowed)

    def test_missing_or_null_origin_is_rejected_even_with_valid_token(self):
        self.assertFalse(
            self.authorize(
                auth_token="secret",
                headers={"x-carvy-token": "secret"},
                client_host="10.0.0.5",
            ).allowed
        )
        self.assertFalse(
            self.authorize(
                auth_token="secret",
                headers={"x-carvy-token": "secret", "origin": "null"},
                allowed_origins=("null", "http://localhost:5173"),
            ).allowed
        )
        self.assertFalse(
            self.authorize(
                auth_token="secret",
                headers={"x-carvy-token": "secret", "origin": "file://"},
                allowed_origins=("file://", "http://localhost:5173"),
            ).allowed
        )


class WebSocketAuthTests(unittest.TestCase):
    def setUp(self):
        self.settings = replace(
            main._settings,
            auth_token="secret",
            extension_token="extension-secret",
            allowed_origins=("http://testserver",),
        )
        self.settings_patch = patch.object(main, "_settings", self.settings)
        self.settings_patch.start()
        self.temp = tempfile.TemporaryDirectory()
        self.audit_patch = patch.dict(
            os.environ,
            {"CARVY_AUDIT_LOG": os.path.join(self.temp.name, "audit.log")},
            clear=False,
        )
        self.audit_patch.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.audit_patch.stop()
        self.temp.cleanup()
        self.settings_patch.stop()

    def test_ws_rejects_missing_token_before_accepting(self):
        with self.assertRaises(WebSocketDisconnect) as ctx:
            with self.client.websocket_connect(
                "/ws", headers={"origin": "http://testserver"}
            ):
                pass
        self.assertEqual(ctx.exception.code, 1008)

    def test_ws_rejects_missing_or_null_origin_even_with_valid_token(self):
        for headers in ({}, {"origin": "null"}, {"origin": "file://"}):
            with self.assertRaises(WebSocketDisconnect) as ctx:
                with self.client.websocket_connect("/ws?token=secret", headers=headers):
                    pass
            self.assertEqual(ctx.exception.code, 1008)

    def test_ws_accepts_a_valid_token(self):
        with self.client.websocket_connect(
            "/ws?token=secret", headers={"origin": "http://testserver"}
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "settings")
            self.assertEqual(ws.receive_json()["type"], "extension_status")

    def test_extension_rejects_a_ws_token_when_extension_token_differs(self):
        with self.assertRaises(WebSocketDisconnect) as ctx:
            with self.client.websocket_connect(
                "/extension?token=secret",
                headers={"origin": "chrome-extension://abcdefghijklmnop"},
            ):
                pass
        self.assertEqual(ctx.exception.code, 1008)

    def test_extension_accepts_its_own_token(self):
        with patch.object(
            main.extension_manager, "handle_connection", new=AsyncMock()
        ):
            with self.client.websocket_connect(
                "/extension?token=extension-secret",
                headers={"origin": "http://testserver"},
            ) as ws:
                self.assertTrue(ws)

    def test_extension_accepts_chrome_extension_origin(self):
        with patch.object(
            main.extension_manager, "handle_connection", new=AsyncMock()
        ):
            with self.client.websocket_connect(
                "/extension?token=extension-secret",
                headers={"origin": "chrome-extension://abcdefghijklmnop"},
            ) as ws:
                self.assertTrue(ws)


if __name__ == "__main__":
    unittest.main()
