"""Command-line entrypoint for USB Dashboard (HUD, Settings, IPC controls & doctor)."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from usb_dashboard import __version__
from usb_dashboard.collectors.hardware import HardwareCollector, discover_all_temperature_sensors
from usb_dashboard.config import (
    config_path,
    load_config,
    redact_config,
    reset_config,
    save_config,
    set_config_dotpath,
)
from usb_dashboard.ipc import send_command
from usb_dashboard.setup_assistant import (
    LINEAR_API_KEYS_URL,
    SENTRY_TOKENS_URL,
    WAKATIME_API_KEY_URL,
    apply_auto_detect_to_config,
    run_full_auto_detect,
)


def _configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def _cmd_doctor() -> int:
    cfg = load_config()
    print(f"USB Dashboard Linux v{__version__}")
    print(f"Config: {config_path()} ({'exists' if config_path().exists() else 'defaults'})")

    # Hardware probe
    hw = HardwareCollector(cfg)
    data = hw.collect()
    print(f"CPU: {data['cpu']}")
    print(f"RAM: {data['memory']}")
    print(f"GPU: {data['gpu']}")
    print(f"TEMP: {data['temperature']}")
    print("Discovered sensors:")
    for s in discover_all_temperature_sensors():
        mark = "*" if s.default_selected else " "
        print(f"  [{mark}] {s.sensor_id:<30} {s.friendly_name} -> {s.temp_c}°C")

    # Auto-detect integrations & AI providers
    detect = run_full_auto_detect(cfg)
    print("AI & Integrations:")
    print(f"  Recommended AI provider: {detect['recommended_ai_provider']}")
    print(f"  Antigravity: {detect['antigravity']['summary']}")
    cl = detect["claude"]
    print(f"  Claude: ready={cl['ready']} logged_in={cl['logged_in']} plan={cl['plan']} cache={cl['cache_exists']}")
    wk = detect["wakatime"]
    print(f"  WakaTime: ready={wk['ready']} source={wk['source']}")
    ln = detect["linear"]
    print(f"  Linear: key_found={ln['key_found']} source={ln['key_source']}")
    sn = detect["sentry"]
    print(f"  Sentry: mode={sn['recommended_mode']} cli_logged_in={sn['local']['cli_logged_in']}")

    # Monitor probe (only if Wayland/X11 display is reachable)
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Gdk", "4.0")
        from gi.repository import Gdk, Gtk

        if Gtk.init_check():
            from usb_dashboard.display import list_monitors, select_target_monitor

            monitors = list_monitors(Gdk.Display.get_default())
            print("Monitors:")
            for m in monitors:
                print(f"  [{m.index}] {m.display_label}")
            target, reason = select_target_monitor(monitors, cfg.get("display", {}))
            print(f"Selected monitor: {target.display_label if target else 'None'} ({reason})")
    except Exception as exc:  # noqa: BLE001
        print(f"Monitors: unavailable ({exc})")

    status = send_command("status")
    print(f"Running HUD: {json.dumps(status) if status else 'not running'}")
    return 0


def _cmd_config_get() -> int:
    cfg = load_config()
    payload = {
        "ok": True,
        "config_path": str(config_path()),
        "exists": config_path().exists(),
        "config": redact_config(cfg),
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def _cmd_config_set(pairs: list[str]) -> int:
    cfg = load_config()
    updated: dict[str, object] = {}
    for item in pairs:
        if "=" not in item:
            print(json.dumps({"ok": False, "error": f"Expected KEY=VALUE, got: {item}"}), file=sys.stderr)
            return 1
        key, raw_val = item.split("=", 1)
        try:
            coerced = set_config_dotpath(cfg, key.strip(), raw_val)
            updated[key.strip()] = "***configured***" if key.strip().split(".")[-1] in (
                "api_key",
                "auth_token",
                "oauth_client_secret",
                "oauth_access_token",
                "oauth_refresh_token",
            ) and str(coerced).strip() else coerced
        except (KeyError, ValueError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
            return 1

    save_config(cfg)
    reloaded = bool((send_command("reload") or {}).get("ok"))
    print(json.dumps({"ok": True, "updated": updated, "reloaded": reloaded}, indent=2, ensure_ascii=False))
    return 0


def _cmd_auto_setup() -> int:
    cfg = load_config()
    detect = run_full_auto_detect(cfg)
    applied = apply_auto_detect_to_config(cfg, detect)
    save_config(cfg)
    reloaded = bool((send_command("reload") or {}).get("ok"))

    ready: list[str] = []
    needs_attention: list[dict[str, str]] = []

    if detect["antigravity"].get("ready"):
        ready.append("antigravity")
    if detect["claude"].get("ready"):
        ready.append("claude")
    if not detect["antigravity"].get("ready") and not detect["claude"].get("ready"):
        needs_attention.append({"service": "ai", "hint": "Login with `agy` or `claude auth login`"})

    if detect["wakatime"].get("ready"):
        ready.append("wakatime")
    else:
        needs_attention.append({
            "service": "wakatime",
            "hint": f"Get API key at {WAKATIME_API_KEY_URL} then run: usb-dashboard --config-set wakatime.api_key=YOUR_KEY",
        })

    lin_disc = detect["linear"].get("discovery")
    if lin_disc and lin_disc[0]:
        ready.append("linear")
    else:
        needs_attention.append({
            "service": "linear",
            "hint": f"Create API key at {LINEAR_API_KEYS_URL} then run: usb-dashboard --config-set linear.api_key=YOUR_KEY",
        })

    sen_disc = detect["sentry"].get("discovery")
    if sen_disc and sen_disc[0]:
        ready.append("sentry")
    else:
        needs_attention.append({
            "service": "sentry",
            "hint": f"Run `sentry auth login` or get token at {SENTRY_TOKENS_URL}",
        })

    out = {
        "ok": True,
        "config_path": str(config_path()),
        "applied": applied,
        "ready": ready,
        "needs_attention": needs_attention,
        "reloaded": reloaded,
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def _cmd_reset_config() -> int:
    reset_config()
    reloaded = bool((send_command("reload") or {}).get("ok"))
    print(json.dumps({"ok": True, "action": "reset", "reloaded": reloaded}, indent=2, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="usb-dashboard",
        description="Retro-modern GTK 4 secondary display HUD & Libadwaita Settings for Linux.",
    )
    parser.add_argument("--version", action="version", version=f"usb-dashboard {__version__}")
    parser.add_argument("--settings", action="store_true", help="Open the separate Libadwaita Settings window")
    parser.add_argument("--windowed", action="store_true", help="Run HUD in a normal resizable window on the primary monitor")
    parser.add_argument("--monitor", metavar="CONNECTOR", help="Force target monitor connector (e.g. HDMI-1)")
    parser.add_argument("--reload", action="store_true", help="Live-reload a running HUD instance")
    parser.add_argument("--status", action="store_true", help="Print JSON status of the running HUD")
    parser.add_argument("--next", action="store_true", help="Advance running HUD to next page")
    parser.add_argument("--prev", action="store_true", help="Move running HUD to previous page")
    parser.add_argument("--pause", action="store_true", help="Toggle auto-rotation pause on running HUD")
    parser.add_argument("--quit", action="store_true", help="Stop the running HUD cleanly")
    parser.add_argument("--doctor", action="store_true", help="Inspect sensors, monitors, and configuration")
    parser.add_argument("--config-get", action="store_true", help="Print current configuration as redacted JSON (AI/script friendly)")
    parser.add_argument(
        "--config-set",
        nargs="+",
        metavar="KEY=VALUE",
        help="Update one or more dot-path config keys (e.g. theme.mode=night ai.provider=both) and live-reload HUD",
    )
    parser.add_argument(
        "--auto-setup",
        action="store_true",
        help="Auto-detect and apply all available integrations/sensors, save config, and live-reload HUD",
    )
    parser.add_argument("--reset-config", action="store_true", help="Reset configuration to defaults and live-reload HUD")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")

    args = parser.parse_args(argv)
    _configure_logging(args.verbose)

    if args.doctor:
        return _cmd_doctor()
    if args.config_get:
        return _cmd_config_get()
    if args.config_set:
        return _cmd_config_set(args.config_set)
    if args.auto_setup:
        return _cmd_auto_setup()
    if args.reset_config:
        return _cmd_reset_config()

    ipc_map = [
        (args.reload, "reload"),
        (args.status, "status"),
        (args.next, "page:next"),
        (args.prev, "page:prev"),
        (args.pause, "pause:toggle"),
        (args.quit, "quit"),
    ]
    for flag, cmd in ipc_map:
        if flag:
            reply = send_command(cmd)
            if reply is None:
                print("usb-dashboard HUD is not running.", file=sys.stderr)
                return 1
            print(json.dumps(reply, indent=2, ensure_ascii=False))
            return 0 if reply.get("ok") else 1

    if args.settings:
        from usb_dashboard.ui.settings_window import run_settings

        return run_settings()

    # Use X11/XWayland backend when hide_from_taskbar is enabled so EWMH
    # _NET_WM_STATE_SKIP_TASKBAR hides the running kiosk HUD from the GNOME Dock & Alt+Tab.
    cfg = load_config()
    if (
        not args.windowed
        and cfg.get("display", {}).get("hide_from_taskbar", True)
        and os.environ.get("DISPLAY")
        and not os.environ.get("GDK_BACKEND")
    ):
        os.environ["GDK_BACKEND"] = "x11"

    from usb_dashboard.ui.hud_window import run_hud

    return run_hud(force_windowed=args.windowed, monitor_override=args.monitor)


if __name__ == "__main__":
    raise SystemExit(main())
