"""WakaTime coding activity collector (supports OAuth2 Bearer, API key, ~/.wakatime.cfg, and env)."""

from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from usb_dashboard.config import expand_path, load_config, save_config

TODAY_URL = "https://api.wakatime.com/api/v1/users/current/summaries?range=Today"
LAST_7_DAYS_URL = "https://api.wakatime.com/api/v1/users/current/stats/last_7_days"
REQUEST_TIMEOUT_SEC = 8
PROJECT_LIST_LIMIT = 8
API_KEY_RE = re.compile(r"^\s*api_key\s*=\s*(.+?)\s*$", re.MULTILINE)


def read_wakatime_cfg_key(path: Path) -> str | None:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    match = API_KEY_RE.search(raw)
    return match.group(1).strip() if match else None


def _auth_header_for_credentials(auth_kind: str, secret: str) -> str:
    if auth_kind == "oauth":
        return f"Bearer {secret}"
    token = base64.b64encode(secret.encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def _query_wakatime(secret: str, url: str, *, auth_kind: str = "api_key") -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Authorization": _auth_header_for_credentials(auth_kind, secret),
            "User-Agent": "usb-dashboard-linux/2.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SEC) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            if auth_kind == "oauth":
                raise RuntimeError("Token OAuth do WakaTime expirado ou sem permissao") from exc
            raise RuntimeError("API key do WakaTime invalida ou sem permissao") from exc
        raise RuntimeError(f"WakaTime respondeu HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"falha de rede WakaTime: {exc.reason}") from exc
    except TimeoutError as exc:
        raise RuntimeError("timeout ao chamar a API do WakaTime") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("resposta do WakaTime nao e JSON valido") from exc


def _top_projects(raw_list: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_list, list):
        return []
    valid = [e for e in raw_list if isinstance(e, dict) and isinstance(e.get("name"), str)]
    valid.sort(key=lambda e: float(e.get("total_seconds") or 0), reverse=True)
    result: list[dict[str, Any]] = []
    for entry in valid[:PROJECT_LIST_LIMIT]:
        pct = entry.get("percent")
        result.append(
            {
                "name": entry["name"],
                "text": entry.get("text") if isinstance(entry.get("text"), str) else None,
                "percent": round(float(pct)) if isinstance(pct, (int, float)) else None,
            }
        )
    return result


def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "available": False,
        "reason": reason,
        "todayHours": None,
        "weekHours": None,
        "weekPending": False,
        "projects": [],
    }


def _maybe_refresh_oauth(section: dict[str, Any], persist: bool = True) -> str | None:
    access = str(section.get("oauth_access_token") or "").strip()
    refresh = str(section.get("oauth_refresh_token") or "").strip()
    expires_at = int(section.get("oauth_expires_at") or 0)
    cid = str(section.get("oauth_client_id") or "").strip()
    csec = str(section.get("oauth_client_secret") or "").strip()

    if access and (expires_at <= 0 or expires_at > time.time() + 180):
        return access

    if refresh and cid and csec:
        from usb_dashboard.setup_assistant import refresh_wakatime_oauth_token

        try:
            refreshed = refresh_wakatime_oauth_token(cid, csec, refresh)
            new_access = refreshed["access_token"]
            section["oauth_access_token"] = new_access
            if refreshed.get("refresh_token"):
                section["oauth_refresh_token"] = refreshed["refresh_token"]
            section["oauth_expires_at"] = refreshed["expires_at"]
            if persist:
                disk_cfg = load_config()
                disk_waka = disk_cfg.setdefault("wakatime", {})
                disk_waka["oauth_access_token"] = new_access
                if refreshed.get("refresh_token"):
                    disk_waka["oauth_refresh_token"] = refreshed["refresh_token"]
                disk_waka["oauth_expires_at"] = refreshed["expires_at"]
                save_config(disk_cfg)
            return new_access
        except Exception:  # noqa: BLE001
            return access or None

    return access or None


def resolve_wakatime_credentials(
    section: dict[str, Any],
    *,
    persist_refresh: bool = True,
) -> tuple[str | None, str | None, str]:
    """Return (auth_kind, secret, cfg_file_label) for WakaTime API calls."""
    mode = str(section.get("auth_mode") or "auto").strip().lower()
    cfg_file = str(section.get("config_path") or "~/.wakatime.cfg")

    if mode in ("auto", "oauth"):
        oauth_token = _maybe_refresh_oauth(section, persist=persist_refresh)
        if oauth_token:
            return "oauth", oauth_token, cfg_file
        if mode == "oauth":
            return None, None, "OAuth2"

    direct = str(section.get("api_key") or "").strip()
    if direct:
        return "api_key", direct, cfg_file

    cfg_key = read_wakatime_cfg_key(expand_path(cfg_file))
    if cfg_key:
        return "api_key", cfg_key, cfg_file

    env_key = os.environ.get("WAKATIME_API_KEY", "").strip()
    if env_key:
        return "api_key", env_key, "WAKATIME_API_KEY"

    return None, None, cfg_file


def test_wakatime_connection(
    api_key_or_cfg: str | dict[str, Any] = "",
    config_path_str: str = "~/.wakatime.cfg",
) -> tuple[bool, str]:
    if isinstance(api_key_or_cfg, dict):
        section = dict(api_key_or_cfg)
    else:
        section = {
            "auth_mode": "api_key",
            "api_key": api_key_or_cfg,
            "config_path": config_path_str,
        }

    auth_kind, secret, label = resolve_wakatime_credentials(section, persist_refresh=False)
    if not auth_kind or not secret:
        return False, f"Nenhuma credencial WakaTime configurada (OAuth2 ou {label})."

    try:
        payload = _query_wakatime(secret, TODAY_URL, auth_kind=auth_kind)
        data = payload.get("data")
        day = data[0] if isinstance(data, list) and data else None
        gt = day.get("grand_total") if isinstance(day, dict) else None
        if not isinstance(gt, dict):
            return False, "Resposta inesperada do WakaTime."
        secs = float(gt.get("total_seconds") or 0)
        mins = round(secs / 60)
        method_lbl = "OAuth2" if auth_kind == "oauth" else "API Key"
        return True, f"Conectado via {method_lbl}! Hoje: {mins // 60}h {mins % 60}m."
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


class WakaTimeCollector:
    id = "wakatime"

    def __init__(self, cfg: dict[str, Any]) -> None:
        self._cfg = cfg

    def update_config(self, cfg: dict[str, Any]) -> None:
        self._cfg = cfg

    @property
    def interval_sec(self) -> float:
        return max(30.0, float(self._cfg.get("wakatime", {}).get("interval_sec", 120)))

    def collect(self) -> dict[str, Any]:
        section = self._cfg.get("wakatime", {})
        auth_kind, secret, label = resolve_wakatime_credentials(section, persist_refresh=True)
        if not auth_kind or not secret:
            return _unavailable(f"conecte WakaTime nas Configuracoes ({label})")

        try:
            today_payload = _query_wakatime(secret, TODAY_URL, auth_kind=auth_kind)
        except Exception as exc:  # noqa: BLE001
            return _unavailable(str(exc))

        data = today_payload.get("data")
        day = data[0] if isinstance(data, list) and data else None
        gt = day.get("grand_total") if isinstance(day, dict) else None
        if not isinstance(gt, dict):
            return _unavailable("resposta do WakaTime em formato inesperado")

        today_secs = gt.get("total_seconds")
        today_hours = float(today_secs) / 3600.0 if isinstance(today_secs, (int, float)) else None

        week: dict[str, Any] | None = None
        try:
            week_payload = _query_wakatime(secret, LAST_7_DAYS_URL, auth_kind=auth_kind)
            if isinstance(week_payload.get("data"), dict):
                week = week_payload["data"]
        except Exception:  # noqa: BLE001
            week = None

        week_secs = week.get("total_seconds") if week else None
        week_hours = float(week_secs) / 3600.0 if isinstance(week_secs, (int, float)) else None

        return {
            "available": True,
            "todayHours": today_hours,
            "weekHours": week_hours,
            "weekPending": bool(week and week.get("status") == "pending_update"),
            "projects": _top_projects(week.get("projects") if week else None),
        }
