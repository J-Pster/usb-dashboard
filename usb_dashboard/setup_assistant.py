"""Setup Assistant: OAuth2 loopback flows, CLI auth launchers & parameter auto-detection."""

from __future__ import annotations

import configparser
import http.server
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from usb_dashboard.collectors.ai_usage import (
    collect_antigravity_usage,
    env_with_binary_dir,
    find_binary,
    read_claude_oauth_credentials,
)
from usb_dashboard.collectors.hardware import discover_all_temperature_sensors
from usb_dashboard.config import expand_path

WAKATIME_OAUTH_PORT = 48921
WAKATIME_REDIRECT_URI = f"http://127.0.0.1:{WAKATIME_OAUTH_PORT}/callback"
WAKATIME_AUTHORIZE_URL = "https://wakatime.com/oauth/authorize"
WAKATIME_TOKEN_URL = "https://wakatime.com/oauth/token"
WAKATIME_OAUTH_APPS_URL = "https://wakatime.com/apps"
WAKATIME_API_KEY_URL = "https://wakatime.com/settings/api-key"
LINEAR_API_KEYS_URL = "https://linear.app/settings/account/security"
SENTRY_TOKENS_URL = "https://sentry.io/settings/account/api/auth-tokens/"


def open_browser_url(url: str) -> bool:
    """Open URL in user's default browser cleanly without blocking."""
    try:
        if shutil.which("xdg-open"):
            subprocess.Popen(
                ["xdg-open", url],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True
        return bool(webbrowser.open(url))
    except OSError:
        return False


# --------------------------------------------------------------------------- Interactive Terminal Auth


def _find_terminal_command(inner_cmd: list[str], title: str, banner: str = "") -> list[str] | None:
    shell_snippet = " ".join(shlex_quote(part) for part in inner_cmd)
    banner_snippet = f"printf '%s\\n\\n' {shlex_quote(banner)}; " if banner else ""
    wrapped = (
        f"printf '\\033[1m[%s]\\033[0m\\n\\n' {shlex_quote(title)}; "
        f"{banner_snippet}"
        f"{shell_snippet}; "
        "rc=$?; echo; "
        "if [ $rc -eq 0 ]; then echo '✔ Processo concluido! Voce pode fechar esta janela.'; "
        "else echo '✖ O processo retornou erro (codigo '$rc').'; fi; "
        "printf 'Pressione Enter para fechar... '; read -r _"
    )
    if shutil.which("ptyxis"):
        return ["ptyxis", "--new-window", "--", "bash", "-lc", wrapped]
    if shutil.which("xdg-terminal-exec"):
        return ["xdg-terminal-exec", f"--title={title}", "--", "bash", "-lc", wrapped]
    if shutil.which("kgx"):
        return ["kgx", "--title", title, "--", "bash", "-lc", wrapped]
    if shutil.which("gnome-terminal"):
        return ["gnome-terminal", "--title", title, "--", "bash", "-lc", wrapped]
    if shutil.which("kitty"):
        return ["kitty", "--title", title, "bash", "-lc", wrapped]
    if shutil.which("alacritty"):
        return ["alacritty", "--title", title, "-e", "bash", "-lc", wrapped]
    if shutil.which("x-terminal-emulator"):
        return ["x-terminal-emulator", "-e", "bash", "-lc", wrapped]
    return None


def shlex_quote(text: str) -> str:
    import shlex

    return shlex.quote(text)


def launch_cli_oauth(provider: str) -> tuple[bool, str]:
    """Launch official OAuth browser login for claude, antigravity, or sentry in a terminal."""
    banner = ""
    if provider == "claude":
        bin_path = find_binary("claude")
        if not bin_path:
            return False, "CLI `claude` nao encontrado no sistema."
        cmd = [bin_path, "auth", "login"]
        title = "System HUD — Login OAuth Claude"
        banner = "Conclua o login OAuth do Claude no navegador que sera aberto."
    elif provider == "antigravity":
        bin_path = find_binary("agy")
        if not bin_path:
            return False, "CLI `agy` (Antigravity) nao encontrado no sistema."
        cmd = [bin_path]
        title = "System HUD — Login OAuth Antigravity"
        banner = (
            "Conclua o login Google OAuth do Antigravity (se ja estiver logado, "
            "use /login para trocar de conta e /exit ou Ctrl+D para sair)."
        )
    elif provider == "sentry":
        bin_path = find_binary("sentry")
        if not bin_path:
            return False, "CLI `sentry` nao encontrado. Use o modo Auth Token ou instale o Sentry CLI."
        cmd = [bin_path, "auth", "login"]
        title = "System HUD — Login OAuth Sentry"
        banner = "Conclua o login OAuth do Sentry no navegador."
    else:
        return False, f"Provedor desconhecido: {provider}"

    term_cmd = _find_terminal_command(cmd, title, banner=banner)
    if not term_cmd:
        return False, f"Nenhum terminal grafico encontrado. Rode manualmente: {' '.join(cmd)}"

    try:
        subprocess.Popen(
            term_cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True, f"Janela de login OAuth aberta para {provider.title()}. Conclua no navegador e clique em Auto-detectar."
    except OSError as exc:
        return False, f"Falha ao abrir terminal de login: {exc}"


# --------------------------------------------------------------------------- WakaTime OAuth2 & .wakatime.cfg


def parse_oauth_token_response(raw_body: str) -> dict[str, Any]:
    """Parse WakaTime token response (supports both JSON and x-www-form-urlencoded)."""
    text = raw_body.strip()
    if text.startswith("{"):
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    qs = urllib.parse.parse_qs(text, keep_blank_values=False)
    return {k: v[0] for k, v in qs.items() if v}


def _exchange_wakatime_token(payload: dict[str, str]) -> dict[str, Any]:
    encoded = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(
        WAKATIME_TOKEN_URL,
        data=encoded,
        method="POST",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": "usb-dashboard-linux/2.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")[:200]
        raise RuntimeError(f"WakaTime OAuth HTTP {exc.code}: {err_body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Falha de rede no OAuth WakaTime: {exc.reason}") from exc

    parsed = parse_oauth_token_response(raw)
    if parsed.get("error"):
        desc = parsed.get("error_description") or parsed.get("error")
        raise RuntimeError(f"WakaTime OAuth erro: {desc}")
    access_token = str(parsed.get("access_token") or "").strip()
    if not access_token:
        raise RuntimeError("WakaTime OAuth nao retornou access_token.")

    refresh_token = str(parsed.get("refresh_token") or "").strip()
    expires_in_raw = parsed.get("expires_in")
    try:
        expires_in = int(float(expires_in_raw)) if expires_in_raw is not None else 3600 * 24 * 30
    except (TypeError, ValueError):
        expires_in = 3600 * 24 * 30

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_at": int(time.time()) + max(300, expires_in),
        "scope": str(parsed.get("scope") or ""),
    }


def refresh_wakatime_oauth_token(
    client_id: str,
    client_secret: str,
    refresh_token: str,
) -> dict[str, Any]:
    return _exchange_wakatime_token(
        {
            "client_id": client_id.strip(),
            "client_secret": client_secret.strip(),
            "grant_type": "refresh_token",
            "refresh_token": refresh_token.strip(),
            "redirect_uri": WAKATIME_REDIRECT_URI,
        }
    )


class _ReusableHTTPServer(http.server.HTTPServer):
    allow_reuse_address = True


def run_wakatime_oauth_flow(
    client_id: str,
    client_secret: str,
    *,
    timeout_sec: int = 180,
    cancel_event: threading.Event | None = None,
) -> tuple[bool, dict[str, Any] | str]:
    """Run full local-loopback OAuth2 authorization code flow for WakaTime."""
    cid = client_id.strip()
    csec = client_secret.strip()
    if not cid or not csec:
        return False, "Informe o Client ID e o Client Secret do seu App OAuth do WakaTime."

    state = secrets.token_urlsafe(16)
    result_box: dict[str, Any] = {"done": False, "code": None, "error": None}

    class CallbackHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path not in ("/callback", "/"):
                self.send_response(404)
                self.end_headers()
                return
            params = urllib.parse.parse_qs(parsed.query)
            got_state = (params.get("state") or [""])[0]
            if params.get("error"):
                result_box["error"] = (params.get("error_description") or params["error"])[0]
                result_box["done"] = True
                self._send_html(400, "Autorizacao cancelada", str(result_box["error"]))
                return
            if got_state != state:
                result_box["error"] = "Estado OAuth invalido (possivel CSRF)."
                result_box["done"] = True
                self._send_html(400, "Erro de seguranca", "Parametro state nao confere.")
                return
            code = (params.get("code") or [""])[0].strip()
            if not code:
                result_box["error"] = "Codigo OAuth ausente no callback."
                result_box["done"] = True
                self._send_html(400, "Erro", "Nenhum codigo recebido.")
                return
            result_box["code"] = code
            result_box["done"] = True
            self._send_html(
                200,
                "WakaTime Conectado!",
                "Autenticacao OAuth2 concluida com sucesso. Voce pode fechar esta aba e voltar ao System HUD Config.",
            )

        def _send_html(self, status: int, heading: str, body: str) -> None:
            html = (
                "<!doctype html><html><head><meta charset='utf-8'>"
                "<title>System HUD — WakaTime OAuth</title>"
                "<style>body{background:#f6efdd;color:#1c1a17;font-family:sans-serif;"
                "display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;}"
                ".card{background:#fffaf0;border:3px solid #1c1a17;border-radius:12px;"
                "box-shadow:5px 5px 0 #1c1a17;padding:28px 34px;max-width:440px;}"
                "h1{margin:0 0 10px;font-size:22px;}p{margin:0;line-height:1.5;color:#4b4640;}</style>"
                f"</head><body><div class='card'><h1>{heading}</h1><p>{body}</p></div></body></html>"
            ).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

        def log_message(self, _fmt: str, *_args: Any) -> None:
            return

    try:
        server = _ReusableHTTPServer(("127.0.0.1", WAKATIME_OAUTH_PORT), CallbackHandler)
    except OSError as exc:
        return False, f"Porta local {WAKATIME_OAUTH_PORT} ocupada ({exc}). Tente novamente."

    server.timeout = 0.5
    query = urllib.parse.urlencode(
        {
            "client_id": cid,
            "response_type": "code",
            "redirect_uri": WAKATIME_REDIRECT_URI,
            "scope": "email,read_logged_time,read_stats",
            "state": state,
        }
    )
    open_browser_url(f"{WAKATIME_AUTHORIZE_URL}?{query}")

    deadline = time.monotonic() + timeout_sec
    try:
        while not result_box["done"] and time.monotonic() < deadline:
            if cancel_event is not None and cancel_event.is_set():
                return False, "Conexao OAuth cancelada."
            server.handle_request()
    finally:
        server.server_close()

    if not result_box["done"]:
        return False, "Tempo esgotado aguardando autorizacao no navegador."
    if result_box["error"]:
        return False, str(result_box["error"])

    try:
        tokens = _exchange_wakatime_token(
            {
                "client_id": cid,
                "client_secret": csec,
                "grant_type": "authorization_code",
                "code": str(result_box["code"]),
                "redirect_uri": WAKATIME_REDIRECT_URI,
            }
        )
        return True, tokens
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def write_wakatime_cfg_key(api_key: str, cfg_path: Path | None = None) -> Path:
    """Create or safely update api_key inside ~/.wakatime.cfg with 0600 permissions."""
    key = api_key.strip()
    if not key:
        raise ValueError("API key vazia.")
    target = cfg_path or expand_path("~/.wakatime.cfg")
    lines: list[str] = []
    if target.is_file():
        lines = target.read_text(encoding="utf-8").splitlines()

    key_re = re.compile(r"^\s*api_key\s*=")
    sec_re = re.compile(r"^\s*\[settings\]\s*$", re.IGNORECASE)

    replaced = False
    settings_idx: int | None = None
    for idx, line in enumerate(lines):
        if sec_re.match(line):
            settings_idx = idx
        elif key_re.match(line) and not replaced:
            lines[idx] = f"api_key = {key}"
            replaced = True

    if not replaced:
        if settings_idx is not None:
            lines.insert(settings_idx + 1, f"api_key = {key}")
        else:
            if lines and lines[-1].strip():
                lines.append("")
            lines.extend(["[settings]", f"api_key = {key}"])

    content = "\n".join(lines).rstrip("\n") + "\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".cfg.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp, target)
        os.chmod(target, 0o600)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return target


# --------------------------------------------------------------------------- Auto-Discovery Helpers


def detect_claude_status(cfg: dict[str, Any]) -> dict[str, Any]:
    cli_path = find_binary("claude")
    creds = read_claude_oauth_credentials()
    cache_raw = (
        cfg.get("ai", {}).get("claude_cache_path")
        or cfg.get("claude", {}).get("cache_path")
        or "~/.claude/claude-usage-cpe.cache.json"
    )
    cache_exists = expand_path(str(cache_raw)).is_file()

    logged_in = bool(creds.get("token"))
    email = None
    auth_method = "oauth" if logged_in else "none"
    if cli_path:
        try:
            proc = subprocess.run(
                [cli_path, "auth", "status"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.stdout.strip().startswith("{"):
                st = json.loads(proc.stdout)
                if isinstance(st, dict):
                    logged_in = bool(st.get("loggedIn")) or logged_in
                    email = st.get("email") if isinstance(st.get("email"), str) else None
                    auth_method = str(st.get("authMethod") or auth_method)
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            pass

    return {
        "cli_found": bool(cli_path),
        "cli_path": cli_path,
        "logged_in": logged_in,
        "email": email,
        "auth_method": auth_method,
        "plan": creds.get("plan"),
        "cache_exists": cache_exists,
        "ready": logged_in or cache_exists,
    }


def detect_antigravity_status(cfg: dict[str, Any]) -> dict[str, Any]:
    cli_path = find_binary("agy")
    if not cli_path:
        return {
            "cli_found": False,
            "cli_path": None,
            "logged_in": False,
            "groups": [],
            "ready": False,
            "summary": "CLI `agy` nao encontrado",
        }
    usage = collect_antigravity_usage(cfg)
    if usage.get("available"):
        groups = [
            {"key": g["key"], "name": g["name"], "maxUsed": g["maxUsed"]}
            for g in (usage.get("groups") or [])
        ]
        fh = usage.get("fiveHour")
        wk = usage.get("weekly")
        fh_pct = f"{round(fh['percent'])}%" if isinstance(fh, dict) else "--"
        wk_pct = f"{round(wk['percent'])}%" if isinstance(wk, dict) else "--"
        return {
            "cli_found": True,
            "cli_path": cli_path,
            "logged_in": True,
            "groups": groups,
            "ready": True,
            "summary": f"Conectado ({usage.get('groupName')}) · 5h: {fh_pct} · Sem: {wk_pct}",
        }
    return {
        "cli_found": True,
        "cli_path": cli_path,
        "logged_in": False,
        "groups": [],
        "ready": False,
        "summary": str(usage.get("reason") or "Nao autenticado"),
    }


def detect_wakatime_status(cfg: dict[str, Any]) -> dict[str, Any]:
    from usb_dashboard.collectors.wakatime import read_wakatime_cfg_key

    waka = cfg.get("wakatime", {})
    cfg_file = str(waka.get("config_path") or "~/.wakatime.cfg")
    cfg_key = read_wakatime_cfg_key(expand_path(cfg_file))
    env_key = os.environ.get("WAKATIME_API_KEY", "").strip() or None
    direct_key = str(waka.get("api_key") or "").strip() or None
    oauth_token = str(waka.get("oauth_access_token") or "").strip() or None
    oauth_expires = int(waka.get("oauth_expires_at") or 0)
    cli_found = bool(find_binary("wakatime-cli") or find_binary("wakatime"))

    source = "none"
    if oauth_token:
        source = "oauth"
    elif direct_key:
        source = "config_key"
    elif cfg_key:
        source = "wakatime_cfg"
    elif env_key:
        source = "env"

    return {
        "ready": source != "none",
        "source": source,
        "has_oauth": bool(oauth_token),
        "oauth_expired": bool(oauth_token and oauth_expires > 0 and oauth_expires < time.time()),
        "has_cfg_key": bool(cfg_key),
        "has_env_key": bool(env_key),
        "detected_env_key": env_key,
        "cli_found": cli_found,
    }


def detect_linear_local_key(cfg: dict[str, Any]) -> tuple[str | None, str]:
    direct = str(cfg.get("linear", {}).get("api_key") or "").strip()
    if direct:
        return direct, "config"
    env_key = os.environ.get("LINEAR_API_KEY", "").strip()
    if env_key:
        return env_key, "env"
    return None, "none"


def discover_linear_params(api_key: str) -> tuple[bool, dict[str, Any] | str]:
    """Query Linear GraphQL to auto-discover authenticated user & all workspace teams."""
    key = api_key.strip() or os.environ.get("LINEAR_API_KEY", "").strip()
    if not key:
        return False, "Informe ou defina LINEAR_API_KEY para auto-detectar os times."

    query = """
    query DiscoverDashboardLinear {
      viewer { name email }
      teams(first: 50) {
        nodes { id name key }
      }
    }
    """
    body = json.dumps({"query": query}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.linear.app/graphql",
        data=body,
        method="POST",
        headers={
            "Authorization": key,
            "Content-Type": "application/json",
            "User-Agent": "usb-dashboard-linux/2.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return False, "API key do Linear invalida ou sem permissao."
        return False, f"Linear respondeu HTTP {exc.code}."
    except Exception as exc:  # noqa: BLE001
        return False, f"Falha ao consultar Linear: {exc}"

    if payload.get("errors"):
        return False, str(payload["errors"][0].get("message") or "Erro GraphQL Linear")

    data = payload.get("data") or {}
    viewer = data.get("viewer") or {}
    nodes = (data.get("teams") or {}).get("nodes") or []
    teams = [
        {"id": str(t.get("id") or ""), "name": str(t.get("name") or ""), "key": str(t.get("key") or "")}
        for t in nodes
        if isinstance(t, dict) and isinstance(t.get("name"), str) and t["name"].strip()
    ]
    teams.sort(key=lambda t: t["name"].lower())
    return True, {
        "viewer_name": str(viewer.get("name") or ""),
        "viewer_email": str(viewer.get("email") or ""),
        "teams": teams,
    }


def detect_sentry_local_credentials() -> dict[str, Any]:
    """Check sentry CLI, SENTRY_AUTH_TOKEN env, and ~/.sentryclirc."""
    cli_path = find_binary("sentry")
    env_token = os.environ.get("SENTRY_AUTH_TOKEN", "").strip() or None
    rc_token: str | None = None
    rc_org: str | None = None
    rc_project: str | None = None
    rc_url: str | None = None

    rc_path = Path.home() / ".sentryclirc"
    if rc_path.is_file():
        parser = configparser.ConfigParser()
        try:
            parser.read(rc_path, encoding="utf-8")
            rc_token = parser.get("auth", "token", fallback="").strip() or None
            rc_org = parser.get("defaults", "org", fallback="").strip() or None
            rc_project = parser.get("defaults", "project", fallback="").strip() or None
            rc_url = parser.get("defaults", "url", fallback="").strip() or None
        except (configparser.Error, OSError):
            pass

    cli_logged_in = False
    if cli_path:
        try:
            proc = subprocess.run(
                [cli_path, "auth", "status"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=6,
                env=env_with_binary_dir(cli_path),
                check=False,
            )
            cli_logged_in = proc.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            pass

    return {
        "cli_found": bool(cli_path),
        "cli_logged_in": cli_logged_in,
        "token": env_token or rc_token,
        "token_source": "env" if env_token else ("sentryclirc" if rc_token else "none"),
        "org": rc_org,
        "project": rc_project,
        "url": rc_url,
    }


def discover_sentry_params(
    mode: str,
    auth_token: str = "",
    base_url: str = "https://sentry.io",
) -> tuple[bool, dict[str, Any] | str]:
    """Auto-discover Sentry organizations and projects via CLI or REST API."""
    from usb_dashboard.collectors.sentry import _http_sentry_json, _run_sentry_cli

    use_mode = (mode or "cli").strip().lower()
    token = auth_token.strip()
    url = (base_url or "https://sentry.io").strip()

    if use_mode == "token":
        if not token:
            local = detect_sentry_local_credentials()
            token = str(local.get("token") or "")
        if not token:
            return False, "Informe o Auth Token do Sentry (ou defina SENTRY_AUTH_TOKEN)."

    try:
        if use_mode == "token":
            raw_orgs = _http_sentry_json(url, token, "/api/0/organizations/")
        else:
            raw_orgs = _run_sentry_cli(["api", "/api/0/organizations/"])
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)

    if not isinstance(raw_orgs, list):
        return False, "Resposta inesperada ao listar organizacoes do Sentry."

    orgs: list[dict[str, Any]] = []
    for raw_org in raw_orgs[:12]:
        if not isinstance(raw_org, dict) or not isinstance(raw_org.get("slug"), str):
            continue
        slug = raw_org["slug"].strip()
        name = str(raw_org.get("name") or slug)
        projects: list[dict[str, str]] = []
        try:
            if use_mode == "token":
                raw_projs = _http_sentry_json(url, token, f"/api/0/organizations/{slug}/projects/")
            else:
                raw_projs = _run_sentry_cli(["api", f"/api/0/organizations/{slug}/projects/"])
            if isinstance(raw_projs, list):
                for p in raw_projs[:40]:
                    if isinstance(p, dict) and isinstance(p.get("slug"), str):
                        projects.append(
                            {
                                "slug": p["slug"].strip(),
                                "name": str(p.get("name") or p["slug"]).strip(),
                            }
                        )
        except Exception:  # noqa: BLE001
            pass
        projects.sort(key=lambda item: item["slug"])
        orgs.append({"slug": slug, "name": name, "projects": projects})

    orgs.sort(key=lambda item: item["slug"])
    if not orgs:
        return False, "Nenhuma organizacao encontrada nesta conta Sentry."
    return True, {"orgs": orgs}


def run_full_auto_detect(cfg: dict[str, Any]) -> dict[str, Any]:
    """Run all safe local + authenticated API parameter discoveries in parallel."""
    with ThreadPoolExecutor(max_workers=6) as pool:
        f_sensors = pool.submit(discover_all_temperature_sensors)
        f_claude = pool.submit(detect_claude_status, cfg)
        f_agy = pool.submit(detect_antigravity_status, cfg)
        f_waka = pool.submit(detect_wakatime_status, cfg)
        f_sentry_local = pool.submit(detect_sentry_local_credentials)

        lin_key, lin_src = detect_linear_local_key(cfg)
        f_linear = pool.submit(discover_linear_params, lin_key) if lin_key else None

        sensors = f_sensors.result()
        claude = f_claude.result()
        antigravity = f_agy.result()
        wakatime = f_waka.result()
        sentry_local = f_sentry_local.result()
        linear_disc = f_linear.result() if f_linear else None

    # Optional Sentry org/project auto-discovery if already authenticated
    sentry_cfg = cfg.get("sentry", {})
    sentry_token = str(sentry_cfg.get("auth_token") or "").strip() or str(sentry_local.get("token") or "")
    sentry_url = str(sentry_cfg.get("base_url") or sentry_local.get("url") or "https://sentry.io")
    sentry_disc: tuple[bool, Any] | None = None
    sentry_recommended_mode = str(sentry_cfg.get("mode") or "cli")
    if sentry_token:
        sentry_recommended_mode = "token"
        sentry_disc = discover_sentry_params("token", sentry_token, sentry_url)
    elif sentry_local.get("cli_logged_in"):
        sentry_recommended_mode = "cli"
        sentry_disc = discover_sentry_params("cli")

    # Recommended AI provider
    if claude["ready"] and antigravity["ready"]:
        rec_ai = "both"
    elif antigravity["ready"]:
        rec_ai = "antigravity"
    elif claude["ready"]:
        rec_ai = "claude"
    else:
        rec_ai = "auto"

    return {
        "sensors_count": len(sensors),
        "sensors_default_count": sum(1 for s in sensors if s.default_selected),
        "claude": claude,
        "antigravity": antigravity,
        "recommended_ai_provider": rec_ai,
        "wakatime": wakatime,
        "linear": {
            "key_found": bool(lin_key),
            "key_source": lin_src,
            "detected_key": lin_key if lin_src == "env" else None,
            "discovery": linear_disc,
        },
        "sentry": {
            "local": sentry_local,
            "recommended_mode": sentry_recommended_mode,
            "discovery": sentry_disc,
        },
    }


def apply_auto_detect_to_config(cfg: dict[str, Any], detect: dict[str, Any]) -> list[str]:
    """
    Merge all safely auto-detected parameters into cfg in-place and return
    a human-readable list of applied items. Shared by CLI `--auto-setup` and
    the Settings UI's 1-click Auto-Configure button.
    """
    applied: list[str] = []

    # 1. Recommended AI provider
    rec_ai = str(detect.get("recommended_ai_provider") or "auto")
    if rec_ai in ("auto", "antigravity", "claude", "both"):
        cfg.setdefault("ai", {})["provider"] = rec_ai
        applied.append(f"ai.provider={rec_ai}")

    # 2. WakaTime env key if not configured yet
    waka = detect.get("wakatime") or {}
    waka_cfg = cfg.setdefault("wakatime", {})
    if waka.get("detected_env_key") and not str(waka_cfg.get("api_key") or "").strip() and not str(waka_cfg.get("oauth_access_token") or "").strip():
        waka_cfg["api_key"] = str(waka["detected_env_key"])
        applied.append("wakatime.api_key")

    # 3. Linear env key & single discovered team
    lin = detect.get("linear") or {}
    lin_cfg = cfg.setdefault("linear", {})
    if lin.get("detected_key") and not str(lin_cfg.get("api_key") or "").strip():
        lin_cfg["api_key"] = str(lin["detected_key"])
        applied.append("linear.api_key")
    lin_disc = lin.get("discovery")
    if lin_disc and lin_disc[0] and not str(lin_cfg.get("team_name") or "").strip():
        teams = (lin_disc[1] or {}).get("teams") or []
        if len(teams) == 1 and teams[0].get("name"):
            lin_cfg["team_name"] = str(teams[0]["name"])
            applied.append(f"linear.team_name={teams[0]['name']}")

    # 4. Sentry local credentials & discovered org/project
    sen = detect.get("sentry") or {}
    sen_local = sen.get("local") or {}
    sen_cfg = cfg.setdefault("sentry", {})
    if sen_local.get("token") and not str(sen_cfg.get("auth_token") or "").strip():
        sen_cfg["auth_token"] = str(sen_local["token"])
        applied.append("sentry.auth_token")
    if sen_local.get("url") and str(sen_cfg.get("base_url") or "") in ("", "https://sentry.io"):
        sen_cfg["base_url"] = str(sen_local["url"])
    rec_mode = str(sen.get("recommended_mode") or "")
    if rec_mode in ("cli", "token"):
        sen_cfg["mode"] = rec_mode
        applied.append(f"sentry.mode={rec_mode}")

    sen_disc = sen.get("discovery")
    discovered_orgs = (sen_disc[1] or {}).get("orgs") if (sen_disc and sen_disc[0]) else []
    if not str(sen_cfg.get("org") or "").strip():
        if sen_local.get("org"):
            sen_cfg["org"] = str(sen_local["org"])
            applied.append(f"sentry.org={sen_local['org']}")
        elif discovered_orgs:
            first_org = discovered_orgs[0]
            sen_cfg["org"] = str(first_org["slug"])
            applied.append(f"sentry.org={first_org['slug']}")
            if not str(sen_cfg.get("project") or "").strip() and first_org.get("projects"):
                first_proj = str(first_org["projects"][0]["slug"])
                sen_cfg["project"] = first_proj
                applied.append(f"sentry.project={first_proj}")
    if not str(sen_cfg.get("project") or "").strip() and sen_local.get("project"):
        sen_cfg["project"] = str(sen_local["project"])
        applied.append(f"sentry.project={sen_local['project']}")

    return applied
