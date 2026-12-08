"""Claude/Anthropic local usage cache collector (read-only, zero network calls)."""

from __future__ import annotations

import json
from typing import Any

from usb_dashboard.config import expand_path


def _is_five_hour(label: str) -> bool:
    low = label.lower()
    return "5-hour" in low or "5 hour" in low or "5h" in low


def _is_weekly(label: str) -> bool:
    return "week" in label.lower()


def _normalize_window(win: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(win, dict):
        return None
    raw_pct = win.get("percent")
    try:
        pct = float(raw_pct) if raw_pct is not None else None
    except (TypeError, ValueError):
        pct = None
    return {
        "label": win.get("label") if isinstance(win.get("label"), str) else None,
        "percent": pct,
        "resetsAt": win.get("resets_at") if isinstance(win.get("resets_at"), str) else None,
    }


def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "available": False,
        "reason": reason,
        "fetchedAt": None,
        "fiveHour": None,
        "weekly": None,
    }


def parse_claude_cache_text(raw: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return _unavailable("cache com JSON invalido")

    if not isinstance(parsed, dict):
        return _unavailable("cache com formato inesperado")

    windows = parsed.get("windows")
    if not isinstance(windows, list):
        windows = []

    five_hour = next(
        (w for w in windows if isinstance(w, dict) and isinstance(w.get("label"), str) and _is_five_hour(w["label"])),
        None,
    )
    weekly = next(
        (w for w in windows if isinstance(w, dict) and isinstance(w.get("label"), str) and _is_weekly(w["label"])),
        None,
    )

    return {
        "available": True,
        "fetchedAt": parsed.get("fetchedAt") if isinstance(parsed.get("fetchedAt"), str) else None,
        "fiveHour": _normalize_window(five_hour),
        "weekly": _normalize_window(weekly),
    }


class ClaudeUsageCollector:
    id = "claudeUsage"

    def __init__(self, cfg: dict[str, Any]) -> None:
        self._cfg = cfg

    def update_config(self, cfg: dict[str, Any]) -> None:
        self._cfg = cfg

    @property
    def interval_sec(self) -> float:
        return max(5.0, float(self._cfg.get("claude", {}).get("interval_sec", 30)))

    def collect(self) -> dict[str, Any]:
        raw_path = self._cfg.get("claude", {}).get("cache_path") or "~/.claude/claude-usage-cpe.cache.json"
        path = expand_path(raw_path)
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return _unavailable("cache de uso nao encontrado")
        except OSError as exc:
            return _unavailable(f"falha ao ler cache: {exc.strerror or exc}")
        return parse_claude_cache_text(text)
