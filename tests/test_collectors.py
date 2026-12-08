"""Unit tests for Claude, Antigravity, Linear, WakaTime, Sentry & Setup Assistant."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from usb_dashboard.collectors.ai_usage import (
    AiUsageCollector,
    parse_antigravity_usage_stdout,
    parse_claude_oauth_response,
)
from usb_dashboard.collectors.claude_usage import parse_claude_cache_text
from usb_dashboard.collectors.linear import normalize_linear_nodes
from usb_dashboard.collectors.sentry import _summarize_monitors, _valid_slug
from usb_dashboard.collectors.wakatime import (
    _auth_header_for_credentials,
    read_wakatime_cfg_key,
    resolve_wakatime_credentials,
)
from usb_dashboard.setup_assistant import parse_oauth_token_response, write_wakatime_cfg_key


SAMPLE_AGY_JSON = json.dumps(
    {
        "status": "SUCCESS",
        "command": {
            "name": "usage",
            "data": {
                "groups": [
                    {
                        "name": "Gemini Models",
                        "buckets": [
                            {
                                "id": "gemini-weekly",
                                "window": "weekly",
                                "remaining_fraction": 0.90,
                                "reset_time": "2026-12-13T12:29:24Z",
                            },
                            {
                                "id": "gemini-5h",
                                "window": "5h",
                                "remaining_fraction": 0.92,
                                "reset_time": "2026-12-07T03:29:24Z",
                            },
                        ],
                    },
                    {
                        "name": "Claude and GPT models",
                        "buckets": [
                            {
                                "id": "3p-weekly",
                                "window": "weekly",
                                "remaining_fraction": 0.65,
                                "reset_time": "2026-12-12T00:00:00Z",
                            },
                            {
                                "id": "3p-5h",
                                "window": "5h",
                                "remaining_fraction": 1.0,
                                "reset_time": "1970-01-01T00:00:00Z",
                            },
                        ],
                    },
                ]
            },
        },
    }
)


class CollectorsTests(unittest.TestCase):
    def test_claude_cache_parsing_by_label_not_order(self) -> None:
        payload = {
            "fetchedAt": "2026-12-06T21:00:00Z",
            "windows": [
                {"label": "Weekly", "percent": 42, "resets_at": "2026-12-10T14:00:00Z"},
                {"label": "5-hour window", "percent": 15, "resets_at": "2026-12-06T23:50:00Z"},
            ],
        }
        res = parse_claude_cache_text(json.dumps(payload))
        self.assertTrue(res["available"])
        self.assertEqual(res["fiveHour"]["percent"], 15.0)
        self.assertEqual(res["weekly"]["percent"], 42.0)

    def test_claude_cache_handles_truncated_json(self) -> None:
        res = parse_claude_cache_text('{"fetchedAt": "2026')
        self.assertFalse(res["available"])

    def test_claude_oauth_response_parsing(self) -> None:
        payload = {
            "five_hour": {"utilization": 23.4, "resets_at": "2026-12-07T02:00:00Z"},
            "seven_day": {"utilization": 61.8, "resets_at": "2026-12-11T00:00:00Z"},
        }
        res = parse_claude_oauth_response(payload, plan="max_5x")
        self.assertTrue(res["available"])
        self.assertEqual(res["source"], "oauth")
        self.assertEqual(res["plan"], "max_5x")
        self.assertEqual(res["fiveHour"]["percent"], 23.4)
        self.assertEqual(res["weekly"]["percent"], 61.8)

    def test_antigravity_usage_parsing_groups_and_noise(self) -> None:
        noisy = f"debug log line\n{SAMPLE_AGY_JSON}\n"
        # Auto picks the most constrained group (3p has 35% used vs Gemini 10% used)
        res_auto = parse_antigravity_usage_stdout(noisy, preferred_group="auto")
        self.assertIsNotNone(res_auto)
        assert res_auto is not None
        self.assertTrue(res_auto["available"])
        self.assertEqual(res_auto["groupKey"], "3p")
        self.assertEqual(res_auto["weekly"]["percent"], 35.0)
        self.assertIsNone(res_auto["fiveHour"]["resetsAt"])  # epoch-0 filtered out

        # Explicit Gemini selection
        res_gem = parse_antigravity_usage_stdout(noisy, preferred_group="gemini")
        assert res_gem is not None
        self.assertEqual(res_gem["groupKey"], "gemini")
        self.assertEqual(res_gem["fiveHour"]["percent"], 8.0)
        self.assertEqual(res_gem["weekly"]["percent"], 10.0)

    def test_ai_usage_collector_provider_modes(self) -> None:
        fake_claude = {"provider": "claude", "available": True, "fiveHour": {"percent": 20}, "weekly": None}
        fake_agy = {"provider": "antigravity", "available": True, "fiveHour": {"percent": 10}, "weekly": None}

        with (
            mock.patch("usb_dashboard.collectors.ai_usage.collect_claude_usage", return_value=fake_claude),
            mock.patch("usb_dashboard.collectors.ai_usage.collect_antigravity_usage", return_value=fake_agy),
        ):
            res_both = AiUsageCollector({"ai": {"provider": "auto"}}).collect()
            self.assertEqual(res_both["activeMode"], "both")

            res_agy = AiUsageCollector({"ai": {"provider": "antigravity"}}).collect()
            self.assertEqual(res_agy["activeMode"], "antigravity")
            self.assertIsNone(res_agy["claude"])

            res_cl = AiUsageCollector({"ai": {"provider": "claude"}}).collect()
            self.assertEqual(res_cl["activeMode"], "claude")
            self.assertIsNone(res_cl["antigravity"])

    def test_linear_priority_sort_and_column_counts(self) -> None:
        nodes = [
            {"identifier": "ENG-1", "title": "No prio", "priority": 0, "state": {"type": "unstarted", "name": "Todo"}},
            {"identifier": "ENG-2", "title": "Urgent", "priority": 1, "state": {"type": "started", "name": "In Progress"}},
            {"identifier": "ENG-3", "title": "In review", "priority": 2, "state": {"type": "started", "name": "In Review"}},
            {"identifier": "ENG-4", "title": "Medium", "priority": 3, "state": {"type": "unstarted", "name": "Next"}},
        ]
        res = normalize_linear_nodes(nodes)
        self.assertEqual(res["total"], 3)
        self.assertEqual(res["inProgress"], 1)
        self.assertEqual(res["pending"], 1)
        self.assertEqual([i["identifier"] for i in res["issues"]], ["ENG-2", "ENG-4", "ENG-1"])

    def test_wakatime_cfg_parsing_write_and_oauth_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / ".wakatime.cfg"
            cfg.write_text("[settings]\ndebug = false\n", encoding="utf-8")
            write_wakatime_cfg_key("waka_secret_123", cfg)
            mode = stat.S_IMODE(os.stat(cfg).st_mode)
            self.assertEqual(mode, 0o600)
            self.assertEqual(read_wakatime_cfg_key(cfg), "waka_secret_123")
            self.assertIn("debug = false", cfg.read_text(encoding="utf-8"))

            kind, secret, _ = resolve_wakatime_credentials(
                {"auth_mode": "auto", "oauth_access_token": "tok_abc", "config_path": str(cfg)},
                persist_refresh=False,
            )
            self.assertEqual((kind, secret), ("oauth", "tok_abc"))
            self.assertTrue(_auth_header_for_credentials("oauth", "tok_abc").startswith("Bearer "))
            self.assertTrue(_auth_header_for_credentials("api_key", "waka_123").startswith("Basic "))

        # Token response parser supports both JSON and form-urlencoded
        self.assertEqual(parse_oauth_token_response('{"access_token":"abc","expires_in":3600}')["access_token"], "abc")
        self.assertEqual(
            parse_oauth_token_response("access_token=xyz&refresh_token=ref1")["refresh_token"],
            "ref1",
        )

    def test_sentry_slug_validation_and_monitors(self) -> None:
        self.assertEqual(_valid_slug("bidchex-prod"), "bidchex-prod")
        self.assertIsNone(_valid_slug("bad; rm -rf /"))
        self.assertIsNone(_valid_slug(""))
        total, failing = _summarize_monitors([{"status": "ok"}, {"status": "error"}, {"status": "missed_checkin"}])
        self.assertEqual((total, failing), (3, 2))


if __name__ == "__main__":
    unittest.main()
