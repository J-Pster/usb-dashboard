"""Unit tests for XDG config persistence, IPC, and Wayland display selection."""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path

from usb_dashboard.config import DEFAULT_CONFIG, load_config, redact_config, save_config, set_config_dotpath
from usb_dashboard.display import MonitorInfo, select_target_monitor, should_use_compact_scale
from usb_dashboard.i18n import format_hud_date, normalize_lang, t
from usb_dashboard.ipc import ControlServer, send_command
from usb_dashboard.setup_assistant import apply_auto_detect_to_config


class ConfigAndDisplayTests(unittest.TestCase):
    def test_config_roundtrip_and_0600_permissions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            cfg = load_config(p)
            cfg["linear"]["api_key"] = "lin_api_test"
            cfg["theme"]["mode"] = "night"
            save_config(cfg, p)

            mode = stat.S_IMODE(os.stat(p).st_mode)
            self.assertEqual(mode, 0o600)

            reloaded = load_config(p)
            self.assertEqual(reloaded["linear"]["api_key"], "lin_api_test")
            self.assertEqual(reloaded["theme"]["mode"], "night")
            self.assertEqual(reloaded["pages"]["durations_sec"]["main"], DEFAULT_CONFIG["pages"]["durations_sec"]["main"])

    def test_select_monitor_prefers_physical_960x640_even_with_fractional_scaling(self) -> None:
        monitors = [
            MonitorInfo(0, "DP-1", "U27B3A", "", 0, 0, 1440, 2560, 3, 3840, 2160),
            MonitorInfo(1, "DP-2", "LG ULTRAWIDE", "", 1440, 0, 3440, 1440, 1, 3440, 1440),
            MonitorInfo(2, "HDMI-1", "HDMI", "", 4880, 0, 768, 512, 2, 960, 640),
        ]
        chosen, reason = select_target_monitor(monitors, DEFAULT_CONFIG["display"])
        self.assertIsNotNone(chosen)
        assert chosen is not None
        self.assertEqual(chosen.connector, "HDMI-1")
        self.assertIn("physical-resolution", reason)
        self.assertTrue(should_use_compact_scale(chosen, "auto"))

    def test_select_monitor_respects_explicit_connector(self) -> None:
        monitors = [
            MonitorInfo(0, "DP-1", "Main", "", 0, 0, 2560, 1440, 1, 2560, 1440),
            MonitorInfo(1, "HDMI-1", "Mini", "", 2560, 0, 960, 640, 1, 960, 640),
        ]
        chosen, reason = select_target_monitor(monitors, {"connector": "DP-1"})
        assert chosen is not None
        self.assertEqual(chosen.connector, "DP-1")
        self.assertEqual(reason, "connector:DP-1")
        self.assertFalse(should_use_compact_scale(chosen, "auto"))

    def test_ipc_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sock = Path(td) / "test.sock"
            srv = ControlServer(lambda cmd: {"ok": True, "echo": cmd}, path=sock)
            srv.start()
            try:
                resp = send_command("status", path=sock)
                self.assertEqual(resp, {"ok": True, "echo": "status"})
            finally:
                srv.stop()

    def test_set_config_dotpath_and_redaction(self) -> None:
        cfg = load_config(Path("/nonexistent/usb-dashboard-test.json"))
        self.assertEqual(set_config_dotpath(cfg, "theme.mode", "night"), "night")
        self.assertEqual(set_config_dotpath(cfg, "pages.auto_rotate", "false"), False)
        self.assertEqual(set_config_dotpath(cfg, "pages.durations_sec.main", "15"), 15)
        set_config_dotpath(cfg, "linear.api_key", "lin_api_secret_123")

        redacted = redact_config(cfg)
        self.assertEqual(redacted["linear"]["api_key"], "***configured***")
        self.assertEqual(redacted["theme"]["mode"], "night")
        self.assertFalse(redacted["pages"]["auto_rotate"])

        with self.assertRaises(KeyError):
            set_config_dotpath(cfg, "nonexistent.key", "123")

    def test_apply_auto_detect_to_config(self) -> None:
        cfg = load_config(Path("/nonexistent/usb-dashboard-test.json"))
        detect = {
            "recommended_ai_provider": "antigravity",
            "wakatime": {},
            "linear": {"discovery": None},
            "sentry": {
                "local": {"cli_logged_in": True},
                "recommended_mode": "cli",
                "discovery": (True, {"orgs": [{"slug": "bidchex", "projects": [{"slug": "backend"}]}]}),
            },
        }
        applied = apply_auto_detect_to_config(cfg, detect)
        self.assertEqual(cfg["ai"]["provider"], "antigravity")
        self.assertEqual(cfg["sentry"]["org"], "bidchex")
        self.assertEqual(cfg["sentry"]["project"], "backend")
        self.assertIn("sentry.org=bidchex", applied)

    def test_i18n_defaults_and_languages(self) -> None:
        from datetime import datetime

        self.assertEqual(normalize_lang(None), "en")
        self.assertEqual(normalize_lang("pt-BR"), "pt")
        self.assertEqual(normalize_lang("es-ES"), "es")
        self.assertEqual(t("hud.temp.title", "en"), "TEMPERATURE")
        self.assertEqual(t("hud.temp.title", "pt"), "TEMPERATURA")
        self.assertEqual(t("hud.temp.title", "es"), "TEMPERATURA")
        self.assertEqual(t("hud.wakatime.today", "en"), "TODAY")
        self.assertEqual(t("hud.wakatime.today", "pt"), "HOJE")
        self.assertEqual(t("hud.wakatime.today", "es"), "HOY")
        dt = datetime(2026, 12, 8, 14, 0, 0)
        self.assertEqual(format_hud_date(dt, "en"), "TUE, DEC 08")
        self.assertEqual(format_hud_date(dt, "pt"), "TER., 08 DE DEZ.")
        self.assertEqual(format_hud_date(dt, "es"), "MAR., 08 DE DIC.")


if __name__ == "__main__":
    unittest.main()
