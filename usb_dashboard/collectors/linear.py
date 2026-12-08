"""Linear assigned issues collector via GraphQL API."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

LINEAR_API_URL = "https://api.linear.app/graphql"
REQUEST_TIMEOUT_SEC = 8
LIST_COLUMN_NAMES = ("Todo", "In Progress", "Next")


def _build_query(with_team: bool) -> str:
    team_arg = "($teamName: String!)" if with_team else ""
    team_filter = "\n          team: { name: { eq: $teamName } }" if with_team else ""
    return f"""
  query DashboardAssignedIssues{team_arg} {{
    viewer {{
      assignedIssues(
        first: 50
        filter: {{
          state: {{ type: {{ nin: ["completed", "canceled"] }} }}{team_filter}
        }}
      ) {{
        nodes {{
          identifier
          title
          priority
          state {{ type name }}
        }}
      }}
    }}
  }}
"""


def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "available": False,
        "reason": reason,
        "total": None,
        "inProgress": None,
        "pending": None,
        "issues": [],
        "mock": False,
    }


def _mock_data() -> dict[str, Any]:
    return {
        "available": True,
        "total": 5,
        "inProgress": 2,
        "pending": 3,
        "mock": True,
        "reason": "configure a API key do Linear nas Configuracoes",
        "issues": [
            {"identifier": "ENG-482", "title": "Corrigir crash ao abrir configuracoes", "priority": 1, "stateType": "started", "stateName": "In Progress"},
            {"identifier": "ENG-479", "title": "Atualizar dependencias do backend", "priority": 2, "stateType": "unstarted", "stateName": "Todo"},
            {"identifier": "ENG-475", "title": "Revisar fluxo de onboarding", "priority": 3, "stateType": "started", "stateName": "In Progress"},
            {"identifier": "ENG-468", "title": "Escrever testes do modulo de pagamentos", "priority": 3, "stateType": "unstarted", "stateName": "Todo"},
            {"identifier": "ENG-461", "title": "Melhorar performance da listagem", "priority": 4, "stateType": "unstarted", "stateName": "Next"},
        ],
    }


def _rank_priority(priority: Any) -> int:
    if isinstance(priority, (int, float)) and priority > 0:
        return int(priority)
    return 99


def normalize_linear_nodes(nodes: list[dict[str, Any]]) -> dict[str, Any]:
    def by_column(name: str) -> int:
        return sum(
            1
            for n in nodes
            if isinstance(n, dict) and isinstance(n.get("state"), dict) and n["state"].get("name") == name
        )

    filtered = [
        n
        for n in nodes
        if isinstance(n, dict) and isinstance(n.get("state"), dict) and n["state"].get("name") in LIST_COLUMN_NAMES
    ]
    filtered.sort(key=lambda n: _rank_priority(n.get("priority")))

    issues = [
        {
            "identifier": n.get("identifier") if isinstance(n.get("identifier"), str) else "?",
            "title": n.get("title") if isinstance(n.get("title"), str) else "(sem titulo)",
            "priority": int(n["priority"]) if isinstance(n.get("priority"), (int, float)) else 0,
            "stateType": n["state"].get("type") if isinstance(n["state"].get("type"), str) else None,
            "stateName": n["state"].get("name") if isinstance(n["state"].get("name"), str) else "?",
        }
        for n in filtered
    ]

    return {
        "available": True,
        "total": sum(by_column(name) for name in LIST_COLUMN_NAMES),
        "inProgress": by_column("In Progress"),
        "pending": by_column("Ready for Testing") + by_column("In Review"),
        "issues": issues,
        "mock": False,
    }


def query_linear(api_key: str, team_name: str | None = None) -> dict[str, Any]:
    payload_obj: dict[str, Any] = {"query": _build_query(bool(team_name))}
    if team_name:
        payload_obj["variables"] = {"teamName": team_name}
    body = json.dumps(payload_obj).encode("utf-8")

    req = urllib.request.Request(
        LINEAR_API_URL,
        data=body,
        method="POST",
        headers={
            "Authorization": api_key,
            "Content-Type": "application/json",
            "User-Agent": "usb-dashboard-linux/2.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SEC) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise RuntimeError("API key do Linear invalida ou sem permissao") from exc
        raise RuntimeError(f"Linear respondeu HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"falha de rede Linear: {exc.reason}") from exc
    except TimeoutError as exc:
        raise RuntimeError("timeout ao chamar a API do Linear") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("resposta do Linear nao e JSON valido") from exc

    return data


def test_linear_connection(api_key: str, team_name: str = "") -> tuple[bool, str]:
    key = api_key.strip() or os.environ.get("LINEAR_API_KEY", "").strip()
    if not key:
        return False, "Informe uma API key do Linear."
    try:
        payload = query_linear(key, team_name.strip() or None)
        if payload.get("errors"):
            msg = payload["errors"][0].get("message", "erro desconhecido")
            return False, f"Linear: {msg}"
        nodes = payload.get("data", {}).get("viewer", {}).get("assignedIssues", {}).get("nodes")
        if not isinstance(nodes, list):
            return False, "Resposta inesperada do Linear."
        norm = normalize_linear_nodes(nodes)
        return True, f"Conectado! {norm['total']} abertas ({norm['inProgress']} em progresso)."
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


class LinearCollector:
    id = "linear"

    def __init__(self, cfg: dict[str, Any]) -> None:
        self._cfg = cfg

    def update_config(self, cfg: dict[str, Any]) -> None:
        self._cfg = cfg

    @property
    def interval_sec(self) -> float:
        return max(10.0, float(self._cfg.get("linear", {}).get("interval_sec", 30)))

    def _resolve_api_key(self) -> str | None:
        from_cfg = str(self._cfg.get("linear", {}).get("api_key") or "").strip()
        if from_cfg:
            return from_cfg
        from_env = os.environ.get("LINEAR_API_KEY", "").strip()
        return from_env or None

    def collect(self) -> dict[str, Any]:
        api_key = self._resolve_api_key()
        if not api_key:
            if self._cfg.get("linear", {}).get("show_sample_when_unconfigured", True):
                return _mock_data()
            return _unavailable("configure a API key do Linear nas Configuracoes")

        team_name = str(self._cfg.get("linear", {}).get("team_name") or "").strip() or None
        try:
            payload = query_linear(api_key, team_name)
        except Exception as exc:  # noqa: BLE001
            return _unavailable(str(exc))

        if payload.get("errors"):
            msg = payload["errors"][0].get("message")
            return _unavailable(f"Linear: {msg}" if msg else "Linear devolveu erro")

        nodes = payload.get("data", {}).get("viewer", {}).get("assignedIssues", {}).get("nodes")
        if not isinstance(nodes, list):
            return _unavailable("resposta do Linear em formato inesperado")

        return normalize_linear_nodes(nodes)
