import os
import socket
import unittest
from unittest.mock import patch

import browser_server


class BrowserSSRFTests(unittest.IsolatedAsyncioTestCase):
    def test_blocks_non_http_schemes(self):
        for url in (
            "file:///C:/Windows/System32/drivers/etc/hosts",
            "javascript:alert(1)",
            "data:text/html,<h1>hi</h1>",
            "chrome://settings",
            "ftp://example.com/file",
        ):
            ok, reason = browser_server.validate_navigation_url(url)
            self.assertFalse(ok, url)
            self.assertIn("scheme", reason.lower())

    def test_blocks_loopback_link_local_and_private_ips(self):
        blocked = (
            "http://localhost:8001/health",
            "http://sub.localhost/test",
            "http://127.0.0.1:9222/json",
            "http://[::1]:8001/",
            "http://0.0.0.0:8001/",
            "http://169.254.169.254/latest/meta-data/",
            "http://[fe80::1]/",
            "http://10.0.0.5/",
            "http://172.16.0.1/",
            "http://192.168.1.1/",
            "http://[fc00::1]/",
        )
        for url in blocked:
            ok, _ = browser_server.validate_navigation_url(url)
            self.assertFalse(ok, url)

    def test_blocks_hostname_resolving_to_private_ip(self):
        fake_addrinfo = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 0))
        ]
        with patch.object(browser_server.socket, "getaddrinfo", return_value=fake_addrinfo):
            ok, reason = browser_server.validate_navigation_url("https://metadata.example")
        self.assertFalse(ok)
        self.assertIn("169.254.169.254", reason)

    def test_allows_public_https_url(self):
        fake_addrinfo = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))
        ]
        with patch.object(browser_server.socket, "getaddrinfo", return_value=fake_addrinfo):
            ok, normalized = browser_server.validate_navigation_url("example.com")
        self.assertTrue(ok)
        self.assertEqual(normalized, "https://example.com")

    def test_allow_local_urls_env_override(self):
        with patch.dict(os.environ, {"CARVY_ALLOW_LOCAL_URLS": "1"}, clear=False):
            ok, normalized = browser_server.validate_navigation_url("http://127.0.0.1:8001/health")
        self.assertTrue(ok)
        self.assertEqual(normalized, "http://127.0.0.1:8001/health")

    async def test_open_website_returns_blocked_message_without_launching_browser(self):
        with (
            patch.object(browser_server, "_is_browser_control_permitted", return_value=True),
            patch.object(browser_server, "audit_record") as audit_record,
            patch.object(browser_server, "async_playwright") as playwright,
        ):
            result = await browser_server.open_website("http://169.254.169.254/latest/meta-data/")
        self.assertTrue(result.startswith("URL blocked:"))
        audit_record.assert_called_once()
        playwright.assert_not_called()


if __name__ == "__main__":
    unittest.main()
