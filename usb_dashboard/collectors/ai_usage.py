"""Unified AI usage collector supporting Claude (OAuth + local cache) and Antigravity (`agy` CLI)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from usb_dashboard.collectors.claude_usage import parse_claude_cache_text
from usb_dashboard.config import expand_path

CLAUDE_OAUTH_USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
CLAUDE_HTTP_TIMEOUT_SEC = 8
AGY_CLI_TIMEOUT_SEC = 18

# Hold rejected/rate-limited Claude OAuth tokens in memory so we never hammer Anthropic
_CLAUDE_HOLD_UNTIL: float = 0.0
_CLAUDE_HOLD_MTIME: float = 0.0
_CLAUDE_HOLD_REASON: str = ""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _extra_binary_dirs() -> list[Path]:
    home = Path.home()
    dirs: list[Path] = [
        home / ".local" / "bin",
        home / ".volta" / "bin",
        home / ".fnm" / "aliases" / "default" / "bin",
        home / ".asdf" / "shims",
        home / ".local" / "share" / "mise" / "shims",
        home / ".local" / "share" / "pnpm",
        home / ".npm-global" / "bin",
        home / ".bun" / "bin",
        home / ".cargo" / "bin",
    ]
    nvm_versions = home / ".nvm" / "versions" / "node"
    if nvm_versions.is_dir():
        try:
            node_dirs = sorted(nvm_versions.iterdir(), reverse=True)
            for node_dir in node_dirs:
                bin_dir = node_dir / "bin"
                if bin_dir.is_dir():
                    dirs.append(bin_dir)
        except OSError:
            pass
    dirs.extend([Path("/usr/local/bin"), Path("/usr/bin")])
    return dirs


def find_binary(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for directory in _extra_binary_dirs():
        candidate = directory / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def env_with_binary_dir(bin_path: str | None) -> dict[str, str]:
    """Return process env with bin_path's directory prepended to PATH (needed for nvm/fnm Node CLIs under systemd/GNOME)."""
    env = os.environ.copy()
    if bin_path:
        parent = str(Path(bin_path).parent)
        cur = env.get("PATH", "")
        parts = cur.split(os.pathsep) if cur else []
        if parent not in parts:
            env["PATH"] = f"{parent}{os.pathsep}{cur}" if cur else parent
    return env


def _unavailable_provider(provider: str, reason: str) -> dict[str, Any]:
    return {
        "provider": provider,
        "available": False,
        "source": "none",
        "reason": reason,
        "fetchedAt": None,
        "fiveHour": None,
        "weekly": None,
    }


# --------------------------------------------------------------------------- Claude OAuth + Cache


def _parse_plan_type(subscription: Any, tier: Any) -> str | None:
    plan = subscription.strip() if isinstance(subscription, str) else ""
    if not plan:
        return None
    tier_str = tier.strip() if isinstance(tier, str) else ""
    match = re.search(r"(?:^|_)max_(\d+x)$", tier_str, re.IGNORECASE)
    if plan.lower() == "max" and match:
        return f"max_{match.group(1).lower()}"
    return plan


def read_claude_oauth_credentials(credentials_path: Path | None = None) -> dict[str, Any]:
    """Read Claude Code OAuth credentials from ~/.claude/.credentials.json (never logs secrets)."""
    path = credentials_path or (Path.home() / ".claude" / ".credentials.json")
    if not path.is_file():
        return {"present": False, "token": None, "has_refresh": False, "plan": None, "mtime": 0.0}
    try:
        mtime = path.stat().st_mtime
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"present": True, "token": None, "has_refresh": False, "plan": None, "mtime": 0.0}

    oauth = raw.get("claudeAiOauth") if isinstance(raw, dict) else None
    if not isinstance(oauth, dict):
        return {"present": True, "token": None, "has_refresh": False, "plan": None, "mtime": mtime}

    token = oauth.get("accessToken")
    token_str = token.strip() if isinstance(token, str) and token.strip() else None
    refresh = oauth.get("refreshToken")
    has_refresh = bool(isinstance(refresh, str) and refresh.strip())
    expires_at = oauth.get("expiresAt")
    expires_ms = float(expires_at) if isinstance(expires_at, (int, float)) else None
    plan = _parse_plan_type(oauth.get("subscriptionType"), oauth.get("rateLimitTier"))
    return {
        "present": True,
        "token": token_str,
        "has_refresh": has_refresh,
        "expires_ms": expires_ms,
        "plan": plan,
        "mtime": mtime,
    }


def _normalize_reset_iso(value: Any) -> str | None:
    if isinstance(value, (int, float)):
        secs = float(value) / 1000.0 if float(value) > 10_000_000_000 else float(value)
        if secs <= 86400:
            return None
        return datetime.fromtimestamp(secs, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.startswith("1970-01-01") or text.startswith("1969-12-31"):
        return None
    try:
        num = float(text)
        secs = num / 1000.0 if num > 10_000_000_000 else num
        if secs <= 86400:
            return None
        return datetime.fromtimestamp(secs, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    except ValueError:
        return text


def parse_claude_oauth_response(payload: dict[str, Any], plan: str | None = None) -> dict[str, Any]:
    def _extract_window(raw_win: Any, label: str) -> dict[str, Any] | None:
        if not isinstance(raw_win, dict):
            return None
        raw_pct = raw_win.get("utilization")
        if not isinstance(raw_pct, (int, float)):
            raw_pct = raw_win.get("used_percentage")
        if not isinstance(raw_pct, (int, float)):
            return None
        pct = max(0.0, min(100.0, float(raw_pct)))
        return {
            "label": label,
            "percent": round(pct, 1),
            "resetsAt": _normalize_reset_iso(raw_win.get("resets_at")),
        }

    five_hour = _extract_window(payload.get("five_hour"), "5 HORAS")
    weekly = _extract_window(payload.get("seven_day"), "SEMANAL")
    if five_hour is None and weekly is None:
        return _unavailable_provider("claude", "sem janelas de uso na resposta OAuth")
    return {
        "provider": "claude",
        "available": True,
        "source": "oauth",
        "plan": plan,
        "fetchedAt": _now_iso(),
        "fiveHour": five_hour,
        "weekly": weekly,
    }


def _fetch_claude_oauth_usage(creds: dict[str, Any]) -> dict[str, Any]:
    global _CLAUDE_HOLD_UNTIL, _CLAUDE_HOLD_MTIME, _CLAUDE_HOLD_REASON

    token = creds.get("token")
    if not token:
        return _unavailable_provider("claude", "faça login com `claude auth login`")

    mtime = float(creds.get("mtime") or 0.0)
    now = time.time()
    if now < _CLAUDE_HOLD_UNTIL and mtime == _CLAUDE_HOLD_MTIME:
        return _unavailable_provider("claude", _CLAUDE_HOLD_REASON or "aguardando renovacao do token")

    req = urllib.request.Request(
        CLAUDE_OAUTH_USAGE_URL,
        method="GET",
        headers={
            "Authorization": f"Bearer {token}",
            "anthropic-beta": "oauth-2025-04-20",
            "User-Agent": "claude-code/2.1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=CLAUDE_HTTP_TIMEOUT_SEC) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            delay = int(retry_after) if retry_after and retry_after.isdigit() else 300
            _CLAUDE_HOLD_UNTIL = now + max(60, min(delay, 3600))
            _CLAUDE_HOLD_MTIME = mtime
            _CLAUDE_HOLD_REASON = "rate-limit da API Claude (aguardando)"
            return _unavailable_provider("claude", _CLAUDE_HOLD_REASON)
        if exc.code in (401, 403):
            _CLAUDE_HOLD_UNTIL = now + 300
            _CLAUDE_HOLD_MTIME = mtime
            _CLAUDE_HOLD_REASON = "sessao Claude expirada — refaca login OAuth"
            return _unavailable_provider("claude", _CLAUDE_HOLD_REASON)
        return _unavailable_provider("claude", f"Claude API HTTP {exc.code}")
    except urllib.error.URLError as exc:
        return _unavailable_provider("claude", f"falha de rede Claude: {exc.reason}")
    except TimeoutError:
        return _unavailable_provider("claude", "timeout ao consultar uso do Claude")
    except json.JSONDecodeError:
        return _unavailable_provider("claude", "resposta invalida da API Claude")

    _CLAUDE_HOLD_UNTIL = 0.0
    if not isinstance(payload, dict):
        return _unavailable_provider("claude", "formato inesperado da API Claude")
    return parse_claude_oauth_response(payload, plan=creds.get("plan"))


def _collect_claude_cache(cfg: dict[str, Any]) -> dict[str, Any]:
    ai_cfg = cfg.get("ai", {})
    raw_path = (
        ai_cfg.get("claude_cache_path")
        or cfg.get("claude", {}).get("cache_path")
        or "~/.claude/claude-usage-cpe.cache.json"
    )
    path = expand_path(str(raw_path))
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return _unavailable_provider("claude", "cache de uso nao encontrado")
    except OSError as exc:
        return _unavailable_provider("claude", f"falha ao ler cache: {exc.strerror or exc}")
    parsed = parse_claude_cache_text(text)
    parsed["provider"] = "claude"
    parsed["source"] = "cache" if parsed.get("available") else "none"
    return parsed


def collect_claude_usage(cfg: dict[str, Any]) -> dict[str, Any]:
    source_mode = str(cfg.get("ai", {}).get("claude_source") or "auto").lower()
    if source_mode == "cache":
        return _collect_claude_cache(cfg)

    creds = read_claude_oauth_credentials()
    if source_mode == "oauth":
        return _fetch_claude_oauth_usage(creds)

    # Auto: try OAuth if token exists, else fallback to local JSON cache
    if creds.get("token"):
        res = _fetch_claude_oauth_usage(creds)
        if res.get("available"):
            return res
        cached = _collect_claude_cache(cfg)
        if cached.get("available"):
            return cached
        return res

    cached = _collect_claude_cache(cfg)
    if cached.get("available"):
        return cached
    return _unavailable_provider("claude", "faca login OAuth no Claude ou configure o cache")


# --------------------------------------------------------------------------- Antigravity (`agy`)


def _group_key_for_name(name: str, bucket_ids: list[str]) -> str:
    low = name.lower()
    if any(bid.startswith("gemini-") for bid in bucket_ids) or "gemini" in low:
        return "gemini"
    if any(bid.startswith("3p-") for bid in bucket_ids) or "claude" in low or "gpt" in low:
        return "3p"
    return "other"


def parse_antigravity_usage_envelope(
    envelope: Any,
    preferred_group: str = "auto",
) -> dict[str, Any] | None:
    if not isinstance(envelope, dict):
        return None
    if envelope.get("status") != "SUCCESS":
        return None
    cmd = envelope.get("command")
    if not isinstance(cmd, dict) or cmd.get("name") != "usage":
        return None
    data = cmd.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("groups"), list):
        return None

    parsed_groups: list[dict[str, Any]] = []
    for raw_grp in data["groups"]:
        if not isinstance(raw_grp, dict):
            continue
        grp_name = raw_grp.get("name")
        raw_buckets = raw_grp.get("buckets")
        if not isinstance(grp_name, str) or not grp_name.strip() or not isinstance(raw_buckets, list):
            continue

        five_hour: dict[str, Any] | None = None
        weekly: dict[str, Any] | None = None
        bucket_ids: list[str] = []

        for raw_b in raw_buckets:
            if not isinstance(raw_b, dict) or raw_b.get("disabled") is True:
                continue
            bid = raw_b.get("id")
            frac = raw_b.get("remaining_fraction")
            if not isinstance(bid, str) or not isinstance(frac, (int, float)):
                continue
            bucket_ids.append(bid)
            used_pct = round(max(0.0, min(100.0, (1.0 - float(frac)) * 100.0)), 1)
            win_obj = {
                "id": bid,
                "label": "5 HORAS" if raw_b.get("window") == "5h" else "SEMANAL",
                "percent": used_pct,
                "remainingPercent": round(max(0.0, min(100.0, float(frac) * 100.0)), 1),
                "resetsAt": _normalize_reset_iso(raw_b.get("reset_time")),
            }
            if raw_b.get("window") == "5h":
                five_hour = win_obj
            elif raw_b.get("window") == "weekly":
                weekly = win_obj

        if five_hour is None and weekly is None:
            continue

        max_used = max(
            float(five_hour["percent"]) if five_hour else 0.0,
            float(weekly["percent"]) if weekly else 0.0,
        )
        parsed_groups.append(
            {
                "key": _group_key_for_name(grp_name, bucket_ids),
                "name": grp_name.strip(),
                "shortName": "Gemini" if _group_key_for_name(grp_name, bucket_ids) == "gemini" else "Claude/GPT",
                "fiveHour": five_hour,
                "weekly": weekly,
                "maxUsed": max_used,
            }
        )

    if not parsed_groups:
        return _unavailable_provider("antigravity", "nenhuma cota retornada pelo agy")

    pref = (preferred_group or "auto").lower()
    chosen: dict[str, Any] | None = None
    if pref in ("gemini", "3p"):
        chosen = next((g for g in parsed_groups if g["key"] == pref), None)
    if chosen is None:
        # Auto: pick most constrained group; tie-break prefers Gemini (primary pool)
        chosen = max(
            parsed_groups,
            key=lambda g: (g["maxUsed"], 1 if g["key"] == "gemini" else 0),
        )

    return {
        "provider": "antigravity",
        "available": True,
        "source": "agy-cli",
        "groupKey": chosen["key"],
        "groupName": chosen["name"],
        "shortGroup": chosen["shortName"],
        "fetchedAt": _now_iso(),
        "fiveHour": chosen["fiveHour"],
        "weekly": chosen["weekly"],
        "groups": parsed_groups,
    }


def parse_antigravity_usage_stdout(
    stdout: str,
    preferred_group: str = "auto",
) -> dict[str, Any] | None:
    """Parse JSON envelope from `agy usage --json` stdout, tolerating leading log lines."""
    for line in stdout.splitlines():
        trimmed = line.strip()
        if not trimmed.startswith("{"):
            continue
        try:
            obj = json.loads(trimmed)
        except json.JSONDecodeError:
            continue
        parsed = parse_antigravity_usage_envelope(obj, preferred_group=preferred_group)
        if parsed is not None:
            return parsed
    return None


def collect_antigravity_usage(cfg: dict[str, Any]) -> dict[str, Any]:
    agy_bin = find_binary("agy")
    if not agy_bin:
        return _unavailable_provider("antigravity", "CLI `agy` nao encontrado no PATH")

    preferred_group = str(cfg.get("ai", {}).get("antigravity_group") or "auto")
    try:
        proc = subprocess.run(
            [agy_bin, "usage", "--json"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=AGY_CLI_TIMEOUT_SEC,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return _unavailable_provider("antigravity", "timeout ao executar `agy usage`")
    except OSError as exc:
        return _unavailable_provider("antigravity", f"erro ao rodar agy: {exc}")

    parsed = parse_antigravity_usage_stdout(proc.stdout or "", preferred_group=preferred_group)
    if parsed is not None:
        return parsed

    combined = f"{proc.stderr or ''}\n{proc.stdout or ''}".lower()
    if any(k in combined for k in ("sign in", "log in", "login", "authenticate", "unauthenticated", "oauth")):
        return _unavailable_provider("antigravity", "faca login OAuth no Antigravity")
    if proc.returncode != 0:
        err_lines = [ln.strip() for ln in (proc.stderr or proc.stdout or "").splitlines() if ln.strip()]
        msg = err_lines[-1][:80] if err_lines else f"agy saiu com codigo {proc.returncode}"
        return _unavailable_provider("antigravity", msg)
    return _unavailable_provider("antigravity", "saida inesperada de `agy usage`")


# --------------------------------------------------------------------------- Test Helpers


def test_claude_connection(cfg: dict[str, Any]) -> tuple[bool, str]:
    res = collect_claude_usage(cfg)
    if not res.get("available"):
        return False, str(res.get("reason") or "Claude indisponivel.")
    fh = res.get("fiveHour")
    wk = res.get("weekly")
    fh_txt = f"{round(fh['percent'])}%" if isinstance(fh, dict) and fh.get("percent") is not None else "--"
    wk_txt = f"{round(wk['percent'])}%" if isinstance(wk, dict) and wk.get("percent") is not None else "--"
    src = "OAuth API" if res.get("source") == "oauth" else "Cache local"
    plan = f" ({res['plan']})" if res.get("plan") else ""
    return True, f"Claude conectado via {src}{plan}! 5h: {fh_txt} usado · Semanal: {wk_txt} usado."


def test_antigravity_connection(cfg: dict[str, Any]) -> tuple[bool, str]:
    res = collect_antigravity_usage(cfg)
    if not res.get("available"):
        return False, str(res.get("reason") or "Antigravity indisponivel.")
    fh = res.get("fiveHour")
    wk = res.get("weekly")
    fh_txt = f"{round(fh['percent'])}%" if isinstance(fh, dict) and fh.get("percent") is not None else "--"
    wk_txt = f"{round(wk['percent'])}%" if isinstance(wk, dict) and wk.get("percent") is not None else "--"
    grp = res.get("groupName") or "Antigravity"
    return True, f"Antigravity conectado ({grp})! 5h: {fh_txt} usado · Semanal: {wk_txt} usado."


# --------------------------------------------------------------------------- Unified Collector


class AiUsageCollector:
    """Collects Claude and/or Antigravity usage according to user preference."""

    id = "aiUsage"

    def __init__(self, cfg: dict[str, Any]) -> None:
        self._cfg = cfg

    def update_config(self, cfg: dict[str, Any]) -> None:
        self._cfg = cfg

    @property
    def interval_sec(self) -> float:
        ai_cfg = self._cfg.get("ai", {})
        return max(15.0, float(ai_cfg.get("interval_sec", 45)))

    def collect(self) -> dict[str, Any]:
        provider = str(self._cfg.get("ai", {}).get("provider") or "auto").strip().lower()
        if provider not in ("auto", "claude", "antigravity", "both"):
            provider = "auto"

        claude_data: dict[str, Any] | None = None
        agy_data: dict[str, Any] | None = None

        if provider in ("claude", "both", "auto"):
            claude_data = collect_claude_usage(self._cfg)
        if provider in ("antigravity", "both", "auto"):
            agy_data = collect_antigravity_usage(self._cfg)

        if provider == "claude":
            active_mode = "claude"
        elif provider == "antigravity":
            active_mode = "antigravity"
        elif provider == "both":
            active_mode = "both"
        else:
            c_ok = bool(claude_data and claude_data.get("available"))
            a_ok = bool(agy_data and agy_data.get("available"))
            if c_ok and a_ok:
                active_mode = "both"
            elif a_ok:
                active_mode = "antigravity"
            elif c_ok:
                active_mode = "claude"
            else:
                active_mode = "antigravity" if find_binary("agy") else "claude"

        return {
            "configuredProvider": provider,
            "activeMode": active_mode,
            "claude": claude_data,
            "antigravity": agy_data,
            "fetchedAt": _now_iso(),
        }
