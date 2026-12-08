"""Sentry project health collector (supports official `sentry` CLI or direct Auth Token API)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$", re.IGNORECASE)
CLI_TIMEOUT_SEC = 15
HTTP_TIMEOUT_SEC = 8
ISSUE_FETCH_LIMIT = 50
ISSUE_LIST_LIMIT = 6
HEALTHY_MONITOR_STATUSES = frozenset({"ok", "active", "disabled"})


def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "available": False,
        "reason": reason,
        "org": None,
        "project": None,
        "issuesTotal": None,
        "issuesMore": False,
        "issues": [],
        "alertsTotal": None,
        "cronsTotal": None,
        "cronsFailing": None,
        "feedbackTotal": None,
    }


def _valid_slug(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    val = raw.strip()
    return val if val and SLUG_RE.match(val) else None


from usb_dashboard.collectors.ai_usage import env_with_binary_dir, find_binary


def _run_sentry_cli(args: list[str]) -> Any:
    bin_path = find_binary("sentry")
    if not bin_path:
        raise RuntimeError('CLI "sentry" não encontrado (ou mude para Token API nas Configurações)')
    try:
        proc = subprocess.run(
            [bin_path, *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=CLI_TIMEOUT_SEC,
            env=env_with_binary_dir(bin_path),
            check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError('CLI "sentry" não encontrado (ou mude para Token API nas Configurações)') from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("timeout ao executar CLI sentry") from exc

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip().splitlines()
        msg = err[-1] if err else f"sentry CLI saiu com codigo {proc.returncode}"
        raise RuntimeError(msg)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("saida do sentry CLI nao e JSON valido") from exc


def _http_sentry_json(base_url: str, token: str, path: str) -> Any:
    url = f"{base_url.rstrip('/')}{path}"
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Authorization": f"Bearer {token}",
            "User-Agent": "usb-dashboard-linux/2.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SEC) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise RuntimeError("Token Sentry invalido ou sem permissao") from exc
        raise RuntimeError(f"Sentry respondeu HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"falha de rede Sentry: {exc.reason}") from exc
    except TimeoutError as exc:
        raise RuntimeError("timeout ao chamar API do Sentry") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("resposta do Sentry nao e JSON valido") from exc


def _summarize_monitors(data: Any) -> tuple[int | None, int | None]:
    if not isinstance(data, list):
        return None, None
    failing = sum(
        1
        for m in data
        if isinstance(m, dict)
        and isinstance(m.get("status"), str)
        and m["status"] not in HEALTHY_MONITOR_STATUSES
    )
    return len(data), failing


def _collect_via_cli(org: str, project: str) -> dict[str, Any]:
    target = f"{org}/{project}"
    issues_payload = _run_sentry_cli(
        [
            "issue",
            "list",
            target,
            "--json",
            "--query",
            "is:unresolved",
            "--limit",
            str(ISSUE_FETCH_LIMIT),
            "--fields",
            "shortId,title,level,permalink",
        ]
    )
    raw_issues = issues_payload.get("data") if isinstance(issues_payload, dict) else []
    if not isinstance(raw_issues, list):
        raw_issues = []

    alerts_total: int | None = None
    try:
        rules = _run_sentry_cli(["api", f"/api/0/projects/{org}/{project}/rules/"])
        if isinstance(rules, list):
            alerts_total = len(rules)
    except Exception:  # noqa: BLE001
        pass

    crons_total: int | None = None
    crons_failing: int | None = None
    try:
        monitors = _run_sentry_cli(["api", f"/api/0/organizations/{org}/monitors/?project={project}"])
        crons_total, crons_failing = _summarize_monitors(monitors)
    except Exception:  # noqa: BLE001
        pass

    feedback_total: int | None = None
    try:
        fb = _run_sentry_cli(["api", f"/api/0/organizations/{org}/user-feedback/?project={project}"])
        if isinstance(fb, list):
            feedback_total = len(fb)
    except Exception:  # noqa: BLE001
        pass

    return _build_result(
        org=org,
        project=project,
        raw_issues=raw_issues,
        issues_more=bool(isinstance(issues_payload, dict) and issues_payload.get("hasMore")),
        alerts_total=alerts_total,
        crons_total=crons_total,
        crons_failing=crons_failing,
        feedback_total=feedback_total,
    )


def _collect_via_token(org: str, project: str, token: str, base_url: str) -> dict[str, Any]:
    qs = urllib.parse.urlencode({"query": "is:unresolved", "limit": str(ISSUE_FETCH_LIMIT)})
    raw_issues = _http_sentry_json(base_url, token, f"/api/0/projects/{org}/{project}/issues/?{qs}")
    if not isinstance(raw_issues, list):
        raise RuntimeError("resposta de issues do Sentry inesperada")

    alerts_total: int | None = None
    try:
        rules = _http_sentry_json(base_url, token, f"/api/0/projects/{org}/{project}/rules/")
        if isinstance(rules, list):
            alerts_total = len(rules)
    except Exception:  # noqa: BLE001
        pass

    crons_total: int | None = None
    crons_failing: int | None = None
    try:
        monitors = _http_sentry_json(base_url, token, f"/api/0/organizations/{org}/monitors/?project={project}")
        crons_total, crons_failing = _summarize_monitors(monitors)
    except Exception:  # noqa: BLE001
        pass

    feedback_total: int | None = None
    try:
        fb = _http_sentry_json(base_url, token, f"/api/0/organizations/{org}/user-feedback/?project={project}")
        if isinstance(fb, list):
            feedback_total = len(fb)
    except Exception:  # noqa: BLE001
        pass

    return _build_result(
        org=org,
        project=project,
        raw_issues=raw_issues,
        issues_more=len(raw_issues) >= ISSUE_FETCH_LIMIT,
        alerts_total=alerts_total,
        crons_total=crons_total,
        crons_failing=crons_failing,
        feedback_total=feedback_total,
    )


def _build_result(
    *,
    org: str,
    project: str,
    raw_issues: list[Any],
    issues_more: bool,
    alerts_total: int | None,
    crons_total: int | None,
    crons_failing: int | None,
    feedback_total: int | None,
) -> dict[str, Any]:
    issues = []
    for item in raw_issues[:ISSUE_LIST_LIMIT]:
        if not isinstance(item, dict):
            continue
        issues.append(
            {
                "shortId": item.get("shortId") if isinstance(item.get("shortId"), str) else "?",
                "title": item.get("title") if isinstance(item.get("title"), str) else "(sem titulo)",
                "level": item.get("level") if isinstance(item.get("level"), str) else "error",
            }
        )
    return {
        "available": True,
        "org": org,
        "project": project,
        "issuesTotal": len(raw_issues),
        "issuesMore": issues_more,
        "issues": issues,
        "alertsTotal": alerts_total,
        "cronsTotal": crons_total,
        "cronsFailing": crons_failing,
        "feedbackTotal": feedback_total,
    }


def test_sentry_connection(sentry_cfg: dict[str, Any]) -> tuple[bool, str]:
    org = _valid_slug(sentry_cfg.get("org"))
    project = _valid_slug(sentry_cfg.get("project"))
    if not org or not project:
        return False, "Informe org e project validos (letras, numeros e hifen)."
    mode = str(sentry_cfg.get("mode") or "cli").strip().lower()
    try:
        if mode == "token":
            token = str(sentry_cfg.get("auth_token") or "").strip() or os.environ.get("SENTRY_AUTH_TOKEN", "").strip()
            if not token:
                return False, "Informe o Auth Token do Sentry."
            base_url = str(sentry_cfg.get("base_url") or "https://sentry.io").strip()
            res = _collect_via_token(org, project, token, base_url)
        else:
            res = _collect_via_cli(org, project)
        return True, f"Conectado! {res['issuesTotal']} issues abertas em {org}/{project}."
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


class SentryCollector:
    id = "sentry"

    def __init__(self, cfg: dict[str, Any]) -> None:
        self._cfg = cfg

    def update_config(self, cfg: dict[str, Any]) -> None:
        self._cfg = cfg

    @property
    def interval_sec(self) -> float:
        return max(30.0, float(self._cfg.get("sentry", {}).get("interval_sec", 120)))

    def collect(self) -> dict[str, Any]:
        section = self._cfg.get("sentry", {})
        org = _valid_slug(section.get("org"))
        project = _valid_slug(section.get("project"))
        if not org or not project:
            return _unavailable("configure org e projeto do Sentry nas Configuracoes")

        mode = str(section.get("mode") or "cli").strip().lower()
        try:
            if mode == "token":
                token = str(section.get("auth_token") or "").strip() or os.environ.get("SENTRY_AUTH_TOKEN", "").strip()
                if not token:
                    return _unavailable("informe o Auth Token do Sentry nas Configuracoes")
                base_url = str(section.get("base_url") or "https://sentry.io").strip()
                return _collect_via_token(org, project, token, base_url)
            return _collect_via_cli(org, project)
        except Exception as exc:  # noqa: BLE001
            return _unavailable(str(exc))
