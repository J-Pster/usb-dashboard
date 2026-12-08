"""Configuration management for USB Dashboard (XDG-compliant, 0600 atomic writes)."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

DEFAULT_CONFIG: dict[str, Any] = {
    "ui": {
        "language": "en",  # "en" | "pt" | "es"
    },
    "display": {
        "connector": "",  # Empty = auto-detect secondary mini display (e.g. HDMI-1)
        "target_width": 960,
        "target_height": 640,
        "windowed_fallback": True,
        "hide_cursor": True,
        "hide_from_taskbar": True,
        "scale_mode": "auto",  # "auto" | "normal" | "compact"
    },
    "theme": {
        "mode": "day",  # "day" | "night" | "auto"
        "night_start_hour": 21,
        "night_end_hour": 7,
    },
    "pages": {
        "auto_rotate": True,
        "enabled": {
            "main": True,
            "tasks": True,
            "coding": True,
            "errors": True,
        },
        "durations_sec": {
            "main": 12,
            "tasks": 5,
            "coding": 6,
            "errors": 6,
        },
    },
    "hardware": {
        "interval_sec": 2,
        "temperature_sensors": [],  # Empty = auto-select sensible hwmon + GPU sensors
        "cpu_warn": 75,
        "cpu_critical": 90,
        "ram_warn": 80,
        "ram_critical": 92,
        "gpu_warn": 75,
        "gpu_critical": 90,
        "temp_warn": 80,
        "temp_critical": 95,
    },
    "ai": {
        "provider": "auto",  # "auto" | "claude" | "antigravity" | "both"
        "antigravity_group": "auto",  # "auto" | "gemini" | "3p"
        "claude_source": "auto",  # "auto" | "oauth" | "cache"
        "claude_cache_path": "~/.claude/claude-usage-cpe.cache.json",
        "interval_sec": 45,
    },
    "claude": {
        "cache_path": "~/.claude/claude-usage-cpe.cache.json",
        "interval_sec": 30,
    },
    "linear": {
        "api_key": "",
        "team_name": "",
        "interval_sec": 30,
        "show_sample_when_unconfigured": True,
    },
    "wakatime": {
        "auth_mode": "auto",  # "auto" | "oauth" | "api_key"
        "api_key": "",
        "config_path": "~/.wakatime.cfg",
        "oauth_client_id": "",
        "oauth_client_secret": "",
        "oauth_access_token": "",
        "oauth_refresh_token": "",
        "oauth_expires_at": 0,
        "interval_sec": 120,
    },
    "sentry": {
        "org": "",
        "project": "",
        "mode": "cli",  # "cli" | "token"
        "auth_token": "",
        "base_url": "https://sentry.io",
        "interval_sec": 120,
    },
}


def config_dir() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "usb-dashboard"


def config_path() -> Path:
    return config_dir() / "config.json"


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_config(path: Path | None = None) -> dict[str, Any]:
    target = path or config_path()
    if not target.exists():
        return copy.deepcopy(DEFAULT_CONFIG)
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return copy.deepcopy(DEFAULT_CONFIG)
        return deep_merge(DEFAULT_CONFIG, raw)
    except (OSError, json.JSONDecodeError):
        return copy.deepcopy(DEFAULT_CONFIG)


def save_config(cfg: dict[str, Any], path: Path | None = None) -> Path:
    target = path or config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    merged = deep_merge(DEFAULT_CONFIG, cfg)
    tmp = target.with_suffix(".json.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(merged, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, target)
        os.chmod(target, 0o600)
    except Exception:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise
    return target


def reset_config(path: Path | None = None) -> dict[str, Any]:
    fresh = copy.deepcopy(DEFAULT_CONFIG)
    save_config(fresh, path=path)
    return fresh


def expand_path(raw: str) -> Path:
    return Path(os.path.expandvars(raw)).expanduser()


SECRET_KEYS = frozenset({
    "api_key",
    "auth_token",
    "oauth_client_secret",
    "oauth_access_token",
    "oauth_refresh_token",
})


def redact_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """Return a deep copy of cfg with secret values masked for safe CLI/AI inspection."""
    out: dict[str, Any] = {}
    for k, v in cfg.items():
        if isinstance(v, dict):
            out[k] = redact_config(v)
        elif k in SECRET_KEYS and isinstance(v, str) and v.strip():
            out[k] = "***configured***"
        else:
            out[k] = copy.deepcopy(v)
    return out


def _coerce_value(raw: str, template: Any) -> Any:
    """Coerce a CLI string value to match the type of DEFAULT_CONFIG's template value."""
    if isinstance(template, bool):
        low = raw.strip().lower()
        if low in ("1", "true", "yes", "on", "sim"):
            return True
        if low in ("0", "false", "no", "off", "nao", "não"):
            return False
        raise ValueError(f"Expected boolean (true/false), got {raw!r}")
    if isinstance(template, int):
        return int(raw.strip())
    if isinstance(template, float):
        return float(raw.strip())
    if isinstance(template, list):
        stripped = raw.strip()
        if stripped.startswith("["):
            parsed = json.loads(stripped)
            if not isinstance(parsed, list):
                raise ValueError(f"Expected JSON list, got {raw!r}")
            return parsed
        return [item.strip() for item in stripped.split(",") if item.strip()]
    return raw


def set_config_dotpath(cfg: dict[str, Any], dotpath: str, raw_value: str) -> Any:
    """Set a nested config value by dot-separated path (validated against DEFAULT_CONFIG)."""
    parts = [p.strip() for p in dotpath.split(".") if p.strip()]
    if not parts:
        raise KeyError("Empty config key path")

    schema_node: Any = DEFAULT_CONFIG
    target_node: Any = cfg
    for part in parts[:-1]:
        if not isinstance(schema_node, dict) or part not in schema_node:
            raise KeyError(f"Unknown config section: {'.'.join(parts)}")
        schema_node = schema_node[part]
        if part not in target_node or not isinstance(target_node[part], dict):
            target_node[part] = {}
        target_node = target_node[part]

    leaf = parts[-1]
    if not isinstance(schema_node, dict) or leaf not in schema_node:
        raise KeyError(f"Unknown config key: {'.'.join(parts)}")
    if isinstance(schema_node[leaf], dict):
        raise ValueError(f"'{'.'.join(parts)}' is a section, not a leaf key")

    coerced = _coerce_value(raw_value, schema_node[leaf])
    target_node[leaf] = coerced
    return coerced
