"""Separate native Libadwaita Settings & Setup Assistant for System HUD."""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

from usb_dashboard import APP_ID_SETTINGS, __version__
from usb_dashboard.i18n import DEFAULT_LANGUAGE, LANGUAGE_LABELS, SUPPORTED_LANGUAGES, normalize_lang, t
from usb_dashboard.ui.icons import load_widget_texture
from usb_dashboard.ui.widgets import TitlebarPinstripes, TopbarHeartbeat
from usb_dashboard.collectors.ai_usage import (
    test_antigravity_connection,
    test_claude_connection,
)
from usb_dashboard.collectors.hardware import DiscoveredSensor, discover_all_temperature_sensors
from usb_dashboard.collectors.linear import test_linear_connection
from usb_dashboard.collectors.sentry import test_sentry_connection
from usb_dashboard.collectors.wakatime import test_wakatime_connection
from usb_dashboard.config import config_path, expand_path, load_config, reset_config, save_config
from usb_dashboard.display import MonitorInfo, list_monitors, select_target_monitor
from usb_dashboard.ipc import send_command
from usb_dashboard.setup_assistant import (
    LINEAR_API_KEYS_URL,
    SENTRY_TOKENS_URL,
    WAKATIME_API_KEY_URL,
    WAKATIME_OAUTH_APPS_URL,
    WAKATIME_REDIRECT_URI,
    apply_auto_detect_to_config,
    discover_linear_params,
    discover_sentry_params,
    launch_cli_oauth,
    open_browser_url,
    run_full_auto_detect,
    run_wakatime_oauth_flow,
    write_wakatime_cfg_key,
)

LOG = logging.getLogger("usb-dashboard.settings")

SCALE_OPTIONS = [
    ("auto", "Automático (ajusta dinamicamente a qualquer resolução)"),
    ("normal", "Fixo 100% (960×640)"),
    ("compact", "Fixo 80% (compacto)"),
]

THEME_OPTIONS = [
    ("day", "Claro (Dia)"),
    ("night", "Escuro (Noite)"),
    ("auto", "Automático por horário"),
]

AI_PROVIDER_OPTIONS = [
    ("auto", "Automático (usa o que estiver conectado)"),
    ("antigravity", "Antigravity (Google / agy)"),
    ("claude", "Claude (Anthropic)"),
    ("both", "Ambos lado a lado (Claude + Antigravity)"),
]

AGY_GROUP_OPTIONS = [
    ("auto", "Automático (grupo mais usado / Gemini)"),
    ("gemini", "Gemini Models"),
    ("3p", "Claude & GPT (3P)"),
]

CLAUDE_SOURCE_OPTIONS = [
    ("auto", "Automático (OAuth → fallback cache local)"),
    ("oauth", "OAuth API (sessão `claude auth login`)"),
    ("cache", "Somente cache JSON local"),
]

WAKATIME_AUTH_OPTIONS = [
    ("auto", "Automático (OAuth2 → API Key → ~/.wakatime.cfg)"),
    ("oauth", "OAuth2 no navegador (recomendado)"),
    ("api_key", "API Key / ~/.wakatime.cfg"),
]

SENTRY_MODE_OPTIONS = [
    ("cli", "CLI oficial `sentry` (OAuth via `sentry auth login`)"),
    ("token", "Auth Token direto via API HTTPS"),
]

SERVICE_NAME = "usb-dashboard.service"


def _is_systemd_enabled() -> bool:
    try:
        proc = subprocess.run(
            ["systemctl", "--user", "is-enabled", SERVICE_NAME],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        return proc.returncode == 0 and proc.stdout.strip() == "enabled"
    except OSError:
        return False


def _is_systemd_unit_installed() -> bool:
    try:
        proc = subprocess.run(
            ["systemctl", "--user", "list-unit-files", SERVICE_NAME, "--no-legend"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        return SERVICE_NAME in proc.stdout
    except OSError:
        return False


class _RetroStatusPill(Gtk.Label):
    """Crisp flat retro status pill (READY / PENDING / CHECKING / ERROR)."""

    def __init__(self, label: str = "CHECKING...", lang: str = DEFAULT_LANGUAGE) -> None:
        super().__init__(label=label)
        self._state = "busy"
        self._lang = normalize_lang(lang)
        self.add_css_class("status-pill")
        self.add_css_class("is-busy")
        self.set_valign(Gtk.Align.CENTER)

    def set_language(self, lang: str) -> None:
        self._lang = normalize_lang(lang)
        self.set_state(self._state)

    def set_state(self, state: str) -> None:
        self._state = state
        for cls in ("is-ok", "is-warn", "is-busy", "is-err"):
            self.remove_css_class(cls)
        if state == "ok":
            self.set_text(t("pill.ok", self._lang))
            self.add_css_class("is-ok")
        elif state == "warn":
            self.set_text(t("pill.warn", self._lang))
            self.add_css_class("is-warn")
        elif state == "err":
            self.set_text(t("pill.err", self._lang))
            self.add_css_class("is-err")
        elif state == "busy":
            self.set_text(t("pill.busy", self._lang))
            self.add_css_class("is-busy")
        else:
            self.set_text(t("pill.pending", self._lang))


class _RetroServiceCard(Gtk.Box):
    """Tactile Macintosh-styled service card with optional animated Revealer drawer."""

    def __init__(
        self,
        icon_id: str,
        title: str,
        subtitle: str,
        *,
        expandable: bool = False,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add_css_class("svc-item")
        self.set_hexpand(True)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        head.add_css_class("svc-item-head")
        head.set_hexpand(True)

        tex = load_widget_texture(icon_id, px=44)
        icon_box = Gtk.Box()
        icon_box.add_css_class("svc-icon-box")
        icon_box.set_valign(Gtk.Align.CENTER)
        if tex is not None:
            img = Gtk.Image.new_from_paintable(tex)
            img.set_pixel_size(22)
            icon_box.append(img)
        head.append(icon_box)

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text_box.set_hexpand(True)
        text_box.set_valign(Gtk.Align.CENTER)
        self._title_lbl = Gtk.Label(label=title)
        self._title_lbl.add_css_class("svc-title")
        self._title_lbl.set_xalign(0.0)
        self._sub_lbl = Gtk.Label(label=subtitle)
        self._sub_lbl.add_css_class("svc-subtitle")
        self._sub_lbl.set_xalign(0.0)
        self._sub_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        text_box.append(self._title_lbl)
        text_box.append(self._sub_lbl)
        head.append(text_box)

        self.pill = _RetroStatusPill("LENDO...")
        head.append(self.pill)

        self.actions_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.actions_box.set_valign(Gtk.Align.CENTER)
        head.append(self.actions_box)

        self._lang = DEFAULT_LANGUAGE
        self._revealer: Gtk.Revealer | None = None
        self._toggle_btn: Gtk.ToggleButton | None = None
        self.drawer_box: Gtk.Box | None = None

        if expandable:
            self._toggle_btn = Gtk.ToggleButton(label=t("btn.configure", self._lang))
            self._toggle_btn.add_css_class("retro-btn")
            self._toggle_btn.connect("toggled", self._on_toggled)
            self.actions_box.append(self._toggle_btn)

            self._revealer = Gtk.Revealer()
            self._revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
            self._revealer.set_transition_duration(200)
            self._revealer.set_reveal_child(False)

            self.drawer_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            self.drawer_box.add_css_class("svc-drawer")
            self._revealer.set_child(self.drawer_box)

        self.append(head)
        if self._revealer is not None:
            self.append(self._revealer)

    def set_language(self, lang: str, title: str | None = None) -> None:
        self._lang = normalize_lang(lang)
        self.pill.set_language(self._lang)
        if title is not None:
            self._title_lbl.set_text(title)
        if self._toggle_btn is not None:
            expanded = self._toggle_btn.get_active()
            self._toggle_btn.set_label(t("btn.close" if expanded else "btn.configure", self._lang))

    def _on_toggled(self, btn: Gtk.ToggleButton) -> None:
        expanded = btn.get_active()
        btn.set_label(t("btn.close" if expanded else "btn.configure", self._lang))
        if self._revealer is not None:
            self._revealer.set_reveal_child(expanded)

    def set_subtitle(self, text: str) -> None:
        self._sub_lbl.set_text(text)

    def set_expanded(self, expanded: bool) -> None:
        if self._toggle_btn is not None:
            self._toggle_btn.set_active(expanded)
        elif self._revealer is not None:
            self._revealer.set_reveal_child(expanded)


class SettingsWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title="System HUD Config")
        self.set_icon_name(APP_ID_SETTINGS)
        self.add_css_class("settings-window")
        self.set_default_size(900, 760)
        self._load_settings_css()

        self._cfg = load_config()
        self._lang = normalize_lang(self._cfg.get("ui", {}).get("language"))
        self._monitors: list[MonitorInfo] = []
        self._monitor_connectors: list[str] = [""]
        self._sensors: list[DiscoveredSensor] = []
        self._sensor_switches: dict[str, Adw.SwitchRow] = {}
        self._updating_service_switch = False
        self._populating_combos = False

        # Live discovery & OAuth state
        self._last_detect: dict[str, Any] | None = None
        self._detecting = False
        self._linear_teams: list[dict[str, str]] = []
        self._sentry_orgs: list[dict[str, Any]] = []
        self._waka_oauth_access = ""
        self._waka_oauth_refresh = ""
        self._waka_oauth_expires = 0
        self._oauth_running = False
        self._oauth_cancel_event = threading.Event()

        self._toast_overlay = Adw.ToastOverlay()
        toolbar_view = Adw.ToolbarView()

        # Retro Macintosh-styled HeaderBar with segmented navigation
        header = Adw.HeaderBar()
        header.add_css_class("settings-header")

        brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        brand.set_valign(Gtk.Align.CENTER)
        led = TopbarHeartbeat()
        led.set_theme(False, 0.9)
        brand_lbl = Gtk.Label(label="SYSTEM HUD")
        brand_lbl.add_css_class("settings-brand-title")
        brand.append(led)
        brand.append(brand_lbl)
        header.pack_start(brand)

        self._stack = Adw.ViewStack()
        nav_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        nav_box.add_css_class("settings-nav-box")
        self._nav_buttons: dict[str, Gtk.ToggleButton] = {}
        first_nav: Gtk.ToggleButton | None = None
        for page_id, label in (
            ("setup", "Setup Rápido"),
            ("display", "Tela"),
            ("hardware", "Hardware"),
            ("integrations", "Integrações"),
            ("system", "Sistema"),
        ):
            btn = Gtk.ToggleButton(label=label)
            btn.add_css_class("settings-nav-btn")
            if first_nav is None:
                first_nav = btn
                btn.set_active(True)
            else:
                btn.set_group(first_nav)
            btn.connect("toggled", self._on_nav_toggled, page_id)
            nav_box.append(btn)
            self._nav_buttons[page_id] = btn
        header.set_title_widget(nav_box)

        self._save_btn = Gtk.Button(label=t("btn.save_apply", self._lang))
        self._save_btn.add_css_class("retro-btn-primary")
        self._save_btn.connect("clicked", self._on_save_clicked)
        header.pack_end(self._save_btn)

        toolbar_view.add_top_bar(header)

        # Build the 5 preference pages
        self._stack.add_titled(self._build_setup_page(), "setup", "Setup Rápido")
        self._stack.add_titled(self._build_display_page(), "display", "Tela")
        self._stack.add_titled(self._build_hardware_page(), "hardware", "Hardware")
        self._stack.add_titled(self._build_integrations_page(), "integrations", "Integrações")
        self._stack.add_titled(self._build_system_page(), "system", "Sistema")

        toolbar_view.set_content(self._stack)
        self._toast_overlay.set_child(toolbar_view)
        self.set_content(self._toast_overlay)

        self.connect("close-request", self._on_close_request)

        self._populate_from_config()
        self._refresh_hud_status()
        self._show_local_config_summary()

    def _load_settings_css(self) -> None:
        css_path = Path(__file__).with_name("settings_style.css")
        if not css_path.is_file():
            return
        provider = Gtk.CssProvider()
        provider.load_from_path(str(css_path))
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

    def _on_nav_toggled(self, btn: Gtk.ToggleButton, page_id: str) -> None:
        if btn.get_active():
            self._stack.set_visible_child_name(page_id)

    def _switch_to_page(self, page_id: str) -> None:
        if page_id in self._nav_buttons:
            self._nav_buttons[page_id].set_active(True)
        self._stack.set_visible_child_name(page_id)

    def _on_close_request(self, *_args: Any) -> bool:
        self._oauth_cancel_event.set()
        return False

    def _toast(self, message: str, timeout: int = 4) -> None:
        toast = Adw.Toast.new(message)
        toast.set_timeout(timeout)
        self._toast_overlay.add_toast(toast)

    def _copy_to_clipboard(self, text: str, label: str) -> None:
        display = Gdk.Display.get_default()
        if display is not None:
            display.get_clipboard().set(text)
            self._toast(f"{label} copiado para a área de transferência!")

    def _set_status_icon(self, pill: _RetroStatusPill, state: str) -> None:
        pill.set_state(state)

    @staticmethod
    def _make_cfg_card(title: str, head_class: str, note: str = "") -> tuple[Gtk.Box, Gtk.Box, Gtk.Label, Gtk.Label]:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        card.add_css_class("cfg-card")
        card.set_hexpand(True)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        head.add_css_class("cfg-card-head")
        head.add_css_class(head_class)

        title_lbl = Gtk.Label(label=title)
        title_lbl.add_css_class("cfg-card-title")
        head.append(title_lbl)

        head.append(TitlebarPinstripes())

        note_lbl = Gtk.Label(label=note)
        note_lbl.add_css_class("cfg-card-note")
        note_lbl.set_visible(bool(note))
        head.append(note_lbl)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.add_css_class("cfg-card-body")

        card.append(head)
        card.append(body)
        return card, body, note_lbl, title_lbl

    # ------------------------------------------------------------------ Page 1: Retro Macintosh Quick Setup
    def _build_setup_page(self) -> Gtk.ScrolledWindow:
        scroller = Gtk.ScrolledWindow()
        scroller.add_css_class("settings-canvas")
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_hexpand(True)
        scroller.set_vexpand(True)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(820)
        clamp.set_tightening_threshold(640)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        root.set_margin_top(18)
        root.set_margin_bottom(24)
        root.set_margin_start(18)
        root.set_margin_end(18)

        # ---- 1. Hero Card: 1-Click Auto-Setup ----
        hero_card, hero_body, self._hero_note_lbl, self._hero_title_lbl = self._make_cfg_card(
            t("setup.card.title", self._lang), "cfg-head-teal", ""
        )
        hero_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        hero_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        hero_text.set_hexpand(True)
        hero_text.set_valign(Gtk.Align.CENTER)
        self._hero_headline_lbl = Gtk.Label(label=t("setup.card.headline", self._lang))
        self._hero_headline_lbl.add_css_class("svc-title")
        self._hero_headline_lbl.set_xalign(0.0)
        self._setup_scan_lbl = Gtk.Label(label=t("setup.card.sub", self._lang))
        self._setup_scan_lbl.add_css_class("svc-subtitle")
        self._setup_scan_lbl.set_xalign(0.0)
        self._setup_scan_lbl.set_wrap(True)
        hero_text.append(self._hero_headline_lbl)
        hero_text.append(self._setup_scan_lbl)

        hero_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hero_btns.set_valign(Gtk.Align.CENTER)
        self._auto_detect_btn = Gtk.Button(label=t("setup.btn.auto", self._lang))
        self._auto_detect_btn.add_css_class("retro-btn-primary")
        self._auto_detect_btn.connect("clicked", self._on_auto_setup_one_click)

        self._apply_detected_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh status")
        self._apply_detected_btn.add_css_class("retro-btn")
        self._apply_detected_btn.connect("clicked", self._on_auto_detect_clicked)

        hero_btns.append(self._auto_detect_btn)
        hero_btns.append(self._apply_detected_btn)
        hero_row.append(hero_text)
        hero_row.append(hero_btns)
        hero_body.append(hero_row)
        root.append(hero_card)

        # ---- 2. Visual & Pages Quick Controls (Instant Apply!) ----
        vis_card, vis_body, self._vis_note_lbl, self._vis_title_lbl = self._make_cfg_card(
            t("setup.visual.title", self._lang), "cfg-head-blue", t("setup.visual.note", self._lang)
        )

        # Language chips (EN default, PT, ES)
        lang_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._lang_lbl = Gtk.Label(label=t("setup.visual.lang", self._lang))
        self._lang_lbl.add_css_class("quick-row-title")
        self._lang_lbl.set_hexpand(True)
        self._lang_lbl.set_xalign(0.0)
        lang_chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._quick_lang_chips: dict[str, Gtk.ToggleButton] = {}
        first_lang: Gtk.ToggleButton | None = None
        for code in SUPPORTED_LANGUAGES:
            btn = Gtk.ToggleButton(label=LANGUAGE_LABELS[code])
            btn.add_css_class("retro-chip")
            if first_lang is None:
                first_lang = btn
            else:
                btn.set_group(first_lang)
            btn.connect("toggled", self._on_quick_lang_chip_toggled, code)
            lang_chips.append(btn)
            self._quick_lang_chips[code] = btn
        lang_row.append(self._lang_lbl)
        lang_row.append(lang_chips)
        vis_body.append(lang_row)

        # Theme chips
        theme_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._theme_lbl = Gtk.Label(label=t("setup.visual.theme", self._lang))
        self._theme_lbl.add_css_class("quick-row-title")
        self._theme_lbl.set_hexpand(True)
        self._theme_lbl.set_xalign(0.0)
        theme_chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._quick_theme_chips: dict[str, Gtk.ToggleButton] = {}
        first_theme: Gtk.ToggleButton | None = None
        for key in ("day", "night", "auto"):
            btn = Gtk.ToggleButton(label=t(f"theme.{key}", self._lang))
            btn.add_css_class("retro-chip")
            if first_theme is None:
                first_theme = btn
            else:
                btn.set_group(first_theme)
            btn.connect("toggled", self._on_quick_theme_chip_toggled, key)
            theme_chips.append(btn)
            self._quick_theme_chips[key] = btn
        theme_row.append(self._theme_lbl)
        theme_row.append(theme_chips)
        vis_body.append(theme_row)

        # AI provider chips
        ai_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._ai_lbl = Gtk.Label(label=t("setup.visual.ai", self._lang))
        self._ai_lbl.add_css_class("quick-row-title")
        self._ai_lbl.set_hexpand(True)
        self._ai_lbl.set_xalign(0.0)
        ai_chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._quick_ai_chips: dict[str, Gtk.ToggleButton] = {}
        first_ai: Gtk.ToggleButton | None = None
        for key, lbl in (("auto", t("ai.auto", self._lang)), ("antigravity", "Antigravity"), ("claude", "Claude"), ("both", t("ai.both", self._lang))):
            btn = Gtk.ToggleButton(label=lbl)
            btn.add_css_class("retro-chip")
            if first_ai is None:
                first_ai = btn
            else:
                btn.set_group(first_ai)
            btn.connect("toggled", self._on_quick_ai_chip_toggled, key)
            ai_chips.append(btn)
            self._quick_ai_chips[key] = btn
        ai_row.append(self._ai_lbl)
        ai_row.append(ai_chips)
        vis_body.append(ai_row)

        # Pages toggle chips
        pages_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._pages_lbl = Gtk.Label(label=t("setup.visual.pages", self._lang))
        self._pages_lbl.add_css_class("quick-row-title")
        self._pages_lbl.set_hexpand(True)
        self._pages_lbl.set_xalign(0.0)
        pages_chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._quick_page_toggles: dict[str, Gtk.ToggleButton] = {}
        for pid in ("main", "tasks", "coding", "errors"):
            btn = Gtk.ToggleButton(label=t(f"page.{pid}", self._lang))
            btn.add_css_class("retro-chip")
            btn.connect("toggled", self._on_quick_page_toggled, pid)
            pages_chips.append(btn)
            self._quick_page_toggles[pid] = btn
        pages_row.append(self._pages_lbl)
        pages_row.append(pages_chips)
        vis_body.append(pages_row)

        root.append(vis_card)

        # ---- 3. Services & Integrations (Inline Cards with Animated Drawers) ----
        svc_card, svc_body, self._svc_note_lbl, self._svc_title_lbl = self._make_cfg_card(
            t("setup.services.title", self._lang),
            "cfg-head-purple",
            t("setup.services.note", self._lang),
        )

        # 3.1 Display & Sensors
        self._chk_hw_row = _RetroServiceCard("cpu", "Tela Secundária & Sensores", "Verificando monitores e hwmon...")
        self._chk_hw_icon = self._chk_hw_row.pill
        self._btn_go_disp = Gtk.Button(label=t("btn.adjust", self._lang))
        self._btn_go_disp.add_css_class("retro-btn")
        self._btn_go_disp.connect("clicked", lambda *_: self._switch_to_page("display"))
        self._chk_hw_row.actions_box.append(self._btn_go_disp)
        svc_body.append(self._chk_hw_row)

        # 3.2 Antigravity
        self._chk_agy_row = _RetroServiceCard("antigravity", "Antigravity (Google / agy)", "Verificando CLI e cota...")
        self._chk_agy_icon = self._chk_agy_row.pill
        btn_agy_oauth = Gtk.Button(label="Login OAuth")
        btn_agy_oauth.add_css_class("retro-btn")
        btn_agy_oauth.connect("clicked", lambda *_: self._launch_oauth_cli("antigravity"))
        btn_agy_test = Gtk.Button(label="Testar")
        btn_agy_test.add_css_class("retro-btn")
        btn_agy_test.connect("clicked", self._on_test_antigravity)
        self._chk_agy_row.actions_box.append(btn_agy_oauth)
        self._chk_agy_row.actions_box.append(btn_agy_test)
        svc_body.append(self._chk_agy_row)

        # 3.3 Claude
        self._chk_claude_row = _RetroServiceCard("claudeUsage", "Claude (Anthropic)", "Verificando OAuth e cache...")
        self._chk_claude_icon = self._chk_claude_row.pill
        btn_claude_oauth = Gtk.Button(label="Login OAuth")
        btn_claude_oauth.add_css_class("retro-btn")
        btn_claude_oauth.connect("clicked", lambda *_: self._launch_oauth_cli("claude"))
        btn_claude_test = Gtk.Button(label="Testar")
        btn_claude_test.add_css_class("retro-btn")
        btn_claude_test.connect("clicked", self._on_test_claude)
        self._chk_claude_row.actions_box.append(btn_claude_oauth)
        self._chk_claude_row.actions_box.append(btn_claude_test)
        svc_body.append(self._chk_claude_row)

        # 3.4 Sentry (Expandable Drawer)
        self._chk_sen_row = _RetroServiceCard("sentry", "Sentry (Issues & Crons)", "Verificando CLI e organizações...", expandable=True)
        self._chk_sen_icon = self._chk_sen_row.pill
        sen_grid = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._quick_sen_org = Gtk.Entry(placeholder_text="Organização (ex: bidchex)")
        self._quick_sen_org.add_css_class("retro-entry")
        self._quick_sen_org.set_hexpand(True)
        self._quick_sen_org.connect("activate", self._on_quick_save_sentry)
        self._quick_sen_proj = Gtk.Entry(placeholder_text="Projeto (ex: backend)")
        self._quick_sen_proj.add_css_class("retro-entry")
        self._quick_sen_proj.set_hexpand(True)
        self._quick_sen_proj.connect("activate", self._on_quick_save_sentry)
        sen_grid.append(self._quick_sen_org)
        sen_grid.append(self._quick_sen_proj)

        sen_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        sen_hint = Gtk.Label(label="Deixe em branco para auto-detectar via CLI `sentry`.")
        sen_hint.add_css_class("quick-row-sub")
        sen_hint.set_hexpand(True)
        sen_hint.set_xalign(0.0)
        btn_sen_login = Gtk.Button(label="Login CLI")
        btn_sen_login.add_css_class("retro-btn")
        btn_sen_login.connect("clicked", lambda *_: self._launch_oauth_cli("sentry"))
        self._quick_sen_save_btn = Gtk.Button(label="Salvar & Testar")
        self._quick_sen_save_btn.add_css_class("retro-btn-primary")
        self._quick_sen_save_btn.connect("clicked", self._on_quick_save_sentry)
        sen_btns.append(sen_hint)
        sen_btns.append(btn_sen_login)
        sen_btns.append(self._quick_sen_save_btn)

        assert self._chk_sen_row.drawer_box is not None
        self._chk_sen_row.drawer_box.append(sen_grid)
        self._chk_sen_row.drawer_box.append(sen_btns)
        svc_body.append(self._chk_sen_row)

        # 3.5 Linear (Expandable Drawer)
        self._chk_lin_row = _RetroServiceCard("linear", "Linear (Tarefas)", "Verificando API Key e times...", expandable=True)
        self._chk_lin_icon = self._chk_lin_row.pill
        self._quick_lin_key = Gtk.PasswordEntry()
        self._quick_lin_key.set_property("placeholder-text", "Cole sua Linear Personal API Key (lin_api_...)")
        self._quick_lin_key.set_show_peek_icon(True)
        self._quick_lin_key.add_css_class("retro-entry")
        self._quick_lin_key.connect("activate", self._on_quick_save_linear)

        lin_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lin_hint = Gtk.Label(label="Settings > Account > Security & Access > Personal API keys")
        lin_hint.add_css_class("quick-row-sub")
        lin_hint.set_hexpand(True)
        lin_hint.set_xalign(0.0)
        btn_lin_url = Gtk.Button(label="Pegar Chave")
        btn_lin_url.add_css_class("retro-btn")
        btn_lin_url.connect("clicked", lambda *_: open_browser_url(LINEAR_API_KEYS_URL))
        self._quick_lin_save_btn = Gtk.Button(label="Conectar & Salvar")
        self._quick_lin_save_btn.add_css_class("retro-btn-primary")
        self._quick_lin_save_btn.connect("clicked", self._on_quick_save_linear)
        lin_btns.append(lin_hint)
        lin_btns.append(btn_lin_url)
        lin_btns.append(self._quick_lin_save_btn)

        assert self._chk_lin_row.drawer_box is not None
        self._chk_lin_row.drawer_box.append(self._quick_lin_key)
        self._chk_lin_row.drawer_box.append(lin_btns)
        svc_body.append(self._chk_lin_row)

        # 3.6 WakaTime (Expandable OAuth2 Drawer — WakaTime API keys are write-only for plugins)
        self._chk_waka_row = _RetroServiceCard("wakatime", "WakaTime (Tempo de Código)", "Verificando OAuth2...", expandable=True)
        self._chk_waka_icon = self._chk_waka_row.pill

        waka_info = Gtk.Label(
            label="A API de leitura do WakaTime exige OAuth2 (API Keys são apenas escrita). Crie um App OAuth com a Redirect URI abaixo:"
        )
        waka_info.add_css_class("quick-row-sub")
        waka_info.set_xalign(0.0)
        waka_info.set_wrap(True)

        uri_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        uri_lbl = Gtk.Label(label=WAKATIME_REDIRECT_URI)
        uri_lbl.add_css_class("cli-code-box")
        uri_lbl.set_xalign(0.0)
        uri_lbl.set_hexpand(True)
        btn_copy_uri = Gtk.Button(label="Copiar URI")
        btn_copy_uri.add_css_class("retro-btn")
        btn_copy_uri.connect("clicked", lambda *_: self._copy_to_clipboard(WAKATIME_REDIRECT_URI, "Redirect URI"))
        btn_waka_apps = Gtk.Button(label="Criar App")
        btn_waka_apps.add_css_class("retro-btn")
        btn_waka_apps.connect("clicked", lambda *_: open_browser_url(WAKATIME_OAUTH_APPS_URL))
        uri_row.append(uri_lbl)
        uri_row.append(btn_copy_uri)
        uri_row.append(btn_waka_apps)

        waka_fields = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._quick_waka_cid = Gtk.Entry(placeholder_text="OAuth Client ID")
        self._quick_waka_cid.add_css_class("retro-entry")
        self._quick_waka_cid.set_hexpand(True)
        self._quick_waka_csec = Gtk.PasswordEntry()
        self._quick_waka_csec.set_property("placeholder-text", "OAuth Client Secret")
        self._quick_waka_csec.set_show_peek_icon(True)
        self._quick_waka_csec.add_css_class("retro-entry")
        self._quick_waka_csec.set_hexpand(True)
        self._quick_waka_csec.connect("activate", self._on_quick_waka_oauth)
        waka_fields.append(self._quick_waka_cid)
        waka_fields.append(self._quick_waka_csec)

        waka_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        waka_hint = Gtk.Label(label="Abre o navegador, autoriza e salva automaticamente.")
        waka_hint.add_css_class("quick-row-sub")
        waka_hint.set_hexpand(True)
        waka_hint.set_xalign(0.0)
        self._quick_waka_save_btn = Gtk.Button(label="Conectar via Navegador (OAuth2)")
        self._quick_waka_save_btn.add_css_class("retro-btn-primary")
        self._quick_waka_save_btn.connect("clicked", self._on_quick_waka_oauth)
        waka_btns.append(waka_hint)
        waka_btns.append(self._quick_waka_save_btn)

        assert self._chk_waka_row.drawer_box is not None
        self._chk_waka_row.drawer_box.append(waka_info)
        self._chk_waka_row.drawer_box.append(uri_row)
        self._chk_waka_row.drawer_box.append(waka_fields)
        self._chk_waka_row.drawer_box.append(waka_btns)
        svc_body.append(self._chk_waka_row)

        root.append(svc_card)

        # ---- 4. AI / CLI Control Card ----
        cli_card, cli_body, _, self._cli_title_lbl = self._make_cfg_card(
            t("cli.card.title", self._lang), "cfg-head-ink"
        )
        cli_snippet = (
            "usb-dashboard --auto-setup\n"
            "usb-dashboard --config-get\n"
            "usb-dashboard --config-set theme.mode=night ai.provider=both"
        )
        cli_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        code_lbl = Gtk.Label(label=cli_snippet)
        code_lbl.add_css_class("cli-code-box")
        code_lbl.set_xalign(0.0)
        code_lbl.set_hexpand(True)
        self._btn_copy_cli = Gtk.Button(label=t("btn.copy", self._lang))
        self._btn_copy_cli.add_css_class("retro-btn")
        self._btn_copy_cli.set_valign(Gtk.Align.CENTER)
        self._btn_copy_cli.connect("clicked", lambda *_: self._copy_to_clipboard(cli_snippet, "CLI"))
        cli_row.append(code_lbl)
        cli_row.append(self._btn_copy_cli)
        cli_body.append(cli_row)
        root.append(cli_card)

        clamp.set_child(root)
        scroller.set_child(clamp)
        return scroller

    # ------------------------------------------------------------------ Page 2: Display & Visual
    def _build_display_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage()

        grp_mon = Adw.PreferencesGroup(
            title="Monitor Secundário (Kiosk)",
            description="No GNOME Wayland, o HUD usa fullscreen nativo diretamente no monitor escolhido.",
        )

        self._monitor_row = Adw.ComboRow(title="Monitor alvo")
        refresh_mon_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Reescanear monitores")
        refresh_mon_btn.set_valign(Gtk.Align.CENTER)
        refresh_mon_btn.connect("clicked", lambda *_: self._refresh_monitors())
        self._monitor_row.add_suffix(refresh_mon_btn)
        grp_mon.add(self._monitor_row)

        self._scale_row = Adw.ComboRow(
            title="Escala do layout",
            subtitle="Automático adapta fontes, bordas e barras para qualquer resolução sem vazar.",
        )
        self._scale_row.set_model(Gtk.StringList.new([lbl for _, lbl in SCALE_OPTIONS]))
        grp_mon.add(self._scale_row)

        self._hide_cursor_row = Adw.SwitchRow(
            title="Ocultar cursor na telinha",
            subtitle="Esconde o ponteiro do mouse enquanto o HUD está em modo kiosk.",
        )
        grp_mon.add(self._hide_cursor_row)

        self._hide_taskbar_row = Adw.SwitchRow(
            title="Ocultar da barra de apps (Dock e Alt+Tab)",
            subtitle="Mantém o HUD invisível no Dock e fixo em todas as áreas de trabalho (aplica ao reiniciar o HUD).",
        )
        grp_mon.add(self._hide_taskbar_row)
        page.add(grp_mon)

        grp_theme = Adw.PreferencesGroup(title="Tema")
        self._theme_row = Adw.ComboRow(title="Modo de cor")
        self._theme_row.set_model(Gtk.StringList.new([lbl for _, lbl in THEME_OPTIONS]))
        self._theme_row.connect("notify::selected", self._on_theme_mode_changed)
        grp_theme.add(self._theme_row)

        self._night_start_row = Adw.SpinRow.new_with_range(0, 23, 1)
        self._night_start_row.set_title("Início do modo noturno (hora)")
        grp_theme.add(self._night_start_row)

        self._night_end_row = Adw.SpinRow.new_with_range(0, 23, 1)
        self._night_end_row.set_title("Fim do modo noturno (hora)")
        grp_theme.add(self._night_end_row)
        page.add(grp_theme)

        grp_pages = Adw.PreferencesGroup(
            title="Páginas &amp; Rotação",
            description="Escolha quais telas aparecem no carrossel e quanto tempo cada uma fica visível.",
        )
        self._auto_rotate_row = Adw.SwitchRow(title="Rotação automática de páginas")
        grp_pages.add(self._auto_rotate_row)

        self._page_enabled_rows: dict[str, Adw.SwitchRow] = {}
        self._page_duration_rows: dict[str, Adw.SpinRow] = {}
        page_meta = [
            ("main", "Principal (CPU, RAM, GPU, Temp e IA)"),
            ("tasks", "Linear (Tarefas atribuídas)"),
            ("coding", "WakaTime (Tempo codando)"),
            ("errors", "Sentry (Issues, Alertas e Crons)"),
        ]
        for pid, title in page_meta:
            sw = Adw.SwitchRow(title=title)
            grp_pages.add(sw)
            self._page_enabled_rows[pid] = sw

            spin = Adw.SpinRow.new_with_range(2, 120, 1)
            spin.set_title(f"  ↳ Duração: {title.split(' (')[0]} (segundos)")
            grp_pages.add(spin)
            self._page_duration_rows[pid] = spin

        page.add(grp_pages)
        return page

    # ------------------------------------------------------------------ Page 3: Hardware & Sensors
    def _build_hardware_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage()

        grp_poll = Adw.PreferencesGroup(
            title="Coleta Nativa Linux",
            description="Lê diretamente /proc/stat, /proc/meminfo, /sys/class/hwmon e nvidia-smi (zero bloat).",
        )
        self._hw_interval_row = Adw.SpinRow.new_with_range(1, 30, 1)
        self._hw_interval_row.set_title("Intervalo de atualização (segundos)")
        grp_poll.add(self._hw_interval_row)
        page.add(grp_poll)

        grp_thresh = Adw.PreferencesGroup(title="Limiares de Alerta (Âmbar / Vermelho)")
        self._cpu_warn_row = Adw.SpinRow.new_with_range(30, 95, 1)
        self._cpu_warn_row.set_title("CPU — Alerta (%)")
        self._cpu_crit_row = Adw.SpinRow.new_with_range(50, 100, 1)
        self._cpu_crit_row.set_title("CPU — Crítico (%)")

        self._ram_warn_row = Adw.SpinRow.new_with_range(30, 95, 1)
        self._ram_warn_row.set_title("RAM — Alerta (%)")
        self._ram_crit_row = Adw.SpinRow.new_with_range(50, 100, 1)
        self._ram_crit_row.set_title("RAM — Crítico (%)")

        self._gpu_warn_row = Adw.SpinRow.new_with_range(30, 95, 1)
        self._gpu_warn_row.set_title("GPU — Alerta (%)")
        self._gpu_crit_row = Adw.SpinRow.new_with_range(50, 100, 1)
        self._gpu_crit_row.set_title("GPU — Crítico (%)")

        self._temp_warn_row = Adw.SpinRow.new_with_range(40, 100, 1)
        self._temp_warn_row.set_title("Temperatura Pico — Alerta (°C)")
        self._temp_crit_row = Adw.SpinRow.new_with_range(50, 110, 1)
        self._temp_crit_row.set_title("Temperatura Pico — Crítico (°C)")

        for row in (
            self._cpu_warn_row,
            self._cpu_crit_row,
            self._ram_warn_row,
            self._ram_crit_row,
            self._gpu_warn_row,
            self._gpu_crit_row,
            self._temp_warn_row,
            self._temp_crit_row,
        ):
            grp_thresh.add(row)
        page.add(grp_thresh)

        self._sensors_group = Adw.PreferencesGroup(
            title="Sensores de Temperatura (hwmon + GPU)",
            description="Escolha quais sensores entram na média ATUAL e PICO do card de Temperatura.",
        )
        reset_sens_btn = Gtk.Button(label="Auto-detectar padrão")
        reset_sens_btn.set_valign(Gtk.Align.CENTER)
        reset_sens_btn.connect("clicked", self._on_reset_sensors_clicked)
        self._sensors_group.set_header_suffix(reset_sens_btn)
        page.add(self._sensors_group)

        self._rebuild_sensor_rows()
        return page

    def _rebuild_sensor_rows(self) -> None:
        for row in self._sensor_switches.values():
            self._sensors_group.remove(row)
        self._sensor_switches.clear()

        self._sensors = discover_all_temperature_sensors()
        selected_cfg = set(self._cfg.get("hardware", {}).get("temperature_sensors") or [])
        use_auto = len(selected_cfg) == 0

        for sensor in self._sensors:
            temp_txt = f"{round(sensor.temp_c)}°C" if sensor.temp_c is not None else "--"
            sw = Adw.SwitchRow(
                title=f"{sensor.friendly_name}  ({temp_txt})",
                subtitle=sensor.sensor_id,
            )
            sw.set_active(sensor.default_selected if use_auto else (sensor.sensor_id in selected_cfg))
            self._sensors_group.add(sw)
            self._sensor_switches[sensor.sensor_id] = sw

    def _on_reset_sensors_clicked(self, *_args: Any) -> None:
        self._rebuild_sensor_rows()
        for sensor in self._sensors:
            sw = self._sensor_switches.get(sensor.sensor_id)
            if sw is not None:
                sw.set_active(sensor.default_selected)
        self._toast("Sensores restaurados para o padrão automático (clique em Salvar e Aplicar).")

    # ------------------------------------------------------------------ Page 4: Integrations
    def _build_integrations_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage()

        # ---------------- 1. AI Usage (Claude & Antigravity) ----------------
        grp_ai = Adw.PreferencesGroup(
            title="Cota de IA (Claude &amp; Antigravity)",
            description="Escolha monitorar Claude, Antigravity ou ambos lado a lado na tela principal.",
        )

        self._ai_provider_row = Adw.ComboRow(title="Provedor exibido no HUD")
        self._ai_provider_row.set_model(Gtk.StringList.new([lbl for _, lbl in AI_PROVIDER_OPTIONS]))
        self._ai_provider_row.connect("notify::selected", self._on_ai_provider_changed)
        grp_ai.add(self._ai_provider_row)

        self._agy_group_row = Adw.ComboRow(
            title="Pool do Antigravity",
            subtitle="Grupo de modelos exibido quando o Antigravity está ativo.",
        )
        self._agy_group_row.set_model(Gtk.StringList.new([lbl for _, lbl in AGY_GROUP_OPTIONS]))
        grp_ai.add(self._agy_group_row)

        self._agy_account_row = Adw.ActionRow(
            title="Autenticação Antigravity (Google OAuth)",
            subtitle="Usa a sessão oficial do CLI `agy`.",
        )
        agy_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        agy_box.set_valign(Gtk.Align.CENTER)
        btn_agy_login = Gtk.Button(label="Login OAuth")
        btn_agy_login.connect("clicked", lambda *_: self._launch_oauth_cli("antigravity"))
        btn_agy_test = Gtk.Button(label="Testar")
        btn_agy_test.connect("clicked", self._on_test_antigravity)
        agy_box.append(btn_agy_login)
        agy_box.append(btn_agy_test)
        self._agy_account_row.add_suffix(agy_box)
        grp_ai.add(self._agy_account_row)

        self._claude_source_row = Adw.ComboRow(
            title="Fonte do Claude",
            subtitle="OAuth lê direto a sessão do Claude Code; cache lê arquivo JSON local.",
        )
        self._claude_source_row.set_model(Gtk.StringList.new([lbl for _, lbl in CLAUDE_SOURCE_OPTIONS]))
        self._claude_source_row.connect("notify::selected", self._on_claude_source_changed)
        grp_ai.add(self._claude_source_row)

        self._claude_account_row = Adw.ActionRow(
            title="Autenticação Claude (OAuth)",
            subtitle="Abre o login oficial `claude auth login` no navegador.",
        )
        cl_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        cl_box.set_valign(Gtk.Align.CENTER)
        btn_cl_login = Gtk.Button(label="Login OAuth")
        btn_cl_login.connect("clicked", lambda *_: self._launch_oauth_cli("claude"))
        btn_cl_test = Gtk.Button(label="Testar")
        btn_cl_test.connect("clicked", self._on_test_claude)
        cl_box.append(btn_cl_login)
        cl_box.append(btn_cl_test)
        self._claude_account_row.add_suffix(cl_box)
        grp_ai.add(self._claude_account_row)

        self._claude_path_row = Adw.EntryRow(title="Caminho do cache JSON do Claude")
        grp_ai.add(self._claude_path_row)

        self._ai_interval_row = Adw.SpinRow.new_with_range(15, 300, 5)
        self._ai_interval_row.set_title("Intervalo de atualização de IA (segundos)")
        grp_ai.add(self._ai_interval_row)

        page.add(grp_ai)

        # ---------------- 2. WakaTime (OAuth2 + API Key) ----------------
        grp_waka = Adw.PreferencesGroup(
            title="WakaTime",
            description="Conecte via OAuth2 no navegador (com renovação automática) ou via API Key / ~/.wakatime.cfg.",
        )
        test_waka_btn = Gtk.Button(label="Testar")
        test_waka_btn.set_valign(Gtk.Align.CENTER)
        test_waka_btn.connect("clicked", self._on_test_wakatime)
        grp_waka.set_header_suffix(test_waka_btn)

        self._waka_mode_row = Adw.ComboRow(title="Modo de autenticação")
        self._waka_mode_row.set_model(Gtk.StringList.new([lbl for _, lbl in WAKATIME_AUTH_OPTIONS]))
        self._waka_mode_row.connect("notify::selected", self._on_wakatime_mode_changed)
        grp_waka.add(self._waka_mode_row)

        # OAuth2 controls
        self._waka_oauth_status_row = Adw.ActionRow(
            title="Sessão OAuth2 WakaTime",
            subtitle="Não conectado",
        )
        waka_oauth_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        waka_oauth_btns.set_valign(Gtk.Align.CENTER)
        self._waka_oauth_connect_btn = Gtk.Button(label="Conectar OAuth2")
        self._waka_oauth_connect_btn.add_css_class("suggested-action")
        self._waka_oauth_connect_btn.connect("clicked", self._on_wakatime_oauth_connect)
        self._waka_oauth_disconnect_btn = Gtk.Button(label="Desconectar")
        self._waka_oauth_disconnect_btn.add_css_class("destructive-action")
        self._waka_oauth_disconnect_btn.connect("clicked", self._on_wakatime_oauth_disconnect)
        waka_oauth_btns.append(self._waka_oauth_connect_btn)
        waka_oauth_btns.append(self._waka_oauth_disconnect_btn)
        self._waka_oauth_status_row.add_suffix(waka_oauth_btns)
        grp_waka.add(self._waka_oauth_status_row)

        self._waka_redirect_row = Adw.ActionRow(
            title="Redirect URI (colar no App OAuth do WakaTime)",
            subtitle=WAKATIME_REDIRECT_URI,
        )
        redir_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        redir_btns.set_valign(Gtk.Align.CENTER)
        btn_copy_redir = Gtk.Button(icon_name="edit-copy-symbolic", tooltip_text="Copiar Redirect URI")
        btn_copy_redir.connect("clicked", lambda *_: self._copy_to_clipboard(WAKATIME_REDIRECT_URI, "Redirect URI"))
        btn_open_apps = Gtk.Button(label="Criar/Ver App")
        btn_open_apps.connect("clicked", lambda *_: open_browser_url(WAKATIME_OAUTH_APPS_URL))
        redir_btns.append(btn_copy_redir)
        redir_btns.append(btn_open_apps)
        self._waka_redirect_row.add_suffix(redir_btns)
        grp_waka.add(self._waka_redirect_row)

        self._waka_cid_row = Adw.EntryRow(title="OAuth Client ID")
        grp_waka.add(self._waka_cid_row)
        self._waka_csec_row = Adw.PasswordEntryRow(title="OAuth Client Secret")
        grp_waka.add(self._waka_csec_row)

        # API Key / .wakatime.cfg controls
        self._waka_cfg_row = Adw.EntryRow(title="Arquivo .wakatime.cfg")
        grp_waka.add(self._waka_cfg_row)
        self._waka_key_row = Adw.PasswordEntryRow(title="API Key manual (opcional)")
        waka_key_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        waka_key_btns.set_valign(Gtk.Align.CENTER)
        btn_open_wkey = Gtk.Button(icon_name="web-browser-symbolic", tooltip_text="Abrir API Key no WakaTime")
        btn_open_wkey.connect("clicked", lambda *_: open_browser_url(WAKATIME_API_KEY_URL))
        btn_save_wcfg = Gtk.Button(label="Gravar .wakatime.cfg")
        btn_save_wcfg.connect("clicked", self._on_save_wakatime_cfg)
        waka_key_btns.append(btn_open_wkey)
        waka_key_btns.append(btn_save_wcfg)
        self._waka_key_row.add_suffix(waka_key_btns)
        grp_waka.add(self._waka_key_row)

        page.add(grp_waka)

        # ---------------- 3. Linear ----------------
        grp_linear = Adw.PreferencesGroup(
            title="Linear",
            description="Personal API Key (salva com permissão 0600) + auto-detecção dos times do workspace.",
        )
        lin_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        lin_hdr.set_valign(Gtk.Align.CENTER)
        btn_lin_disc = Gtk.Button(label="Detectar times")
        btn_lin_disc.connect("clicked", self._on_discover_linear)
        btn_lin_test = Gtk.Button(label="Testar")
        btn_lin_test.connect("clicked", self._on_test_linear)
        lin_hdr.append(btn_lin_disc)
        lin_hdr.append(btn_lin_test)
        grp_linear.set_header_suffix(lin_hdr)

        self._linear_key_row = Adw.PasswordEntryRow(title="Linear API Key")
        btn_open_lin = Gtk.Button(icon_name="web-browser-symbolic", tooltip_text="Gerar API Key no Linear")
        btn_open_lin.set_valign(Gtk.Align.CENTER)
        btn_open_lin.connect("clicked", lambda *_: open_browser_url(LINEAR_API_KEYS_URL))
        self._linear_key_row.add_suffix(btn_open_lin)
        grp_linear.add(self._linear_key_row)

        self._linear_teams_combo = Adw.ComboRow(
            title="Times descobertos",
            subtitle="Selecione um time para preencher automaticamente abaixo.",
        )
        self._linear_teams_combo.connect("notify::selected", self._on_linear_team_picked)
        self._linear_teams_combo.set_visible(False)
        grp_linear.add(self._linear_teams_combo)

        self._linear_team_row = Adw.EntryRow(title="Nome do Time (opcional — vazio = todos)")
        grp_linear.add(self._linear_team_row)
        self._linear_sample_row = Adw.SwitchRow(
            title="Mostrar dados de exemplo sem chave",
            subtitle="Exibe issues fictícias para preview do layout enquanto nenhuma API key estiver salva.",
        )
        grp_linear.add(self._linear_sample_row)
        page.add(grp_linear)

        # ---------------- 4. Sentry ----------------
        grp_sentry = Adw.PreferencesGroup(
            title="Sentry",
            description="Login OAuth via CLI `sentry` ou Auth Token HTTPS + auto-detecção de organização e projeto.",
        )
        sen_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        sen_hdr.set_valign(Gtk.Align.CENTER)
        btn_sen_disc = Gtk.Button(label="Detectar org/projeto")
        btn_sen_disc.connect("clicked", self._on_discover_sentry)
        btn_sen_test = Gtk.Button(label="Testar")
        btn_sen_test.connect("clicked", self._on_test_sentry)
        sen_hdr.append(btn_sen_disc)
        sen_hdr.append(btn_sen_test)
        grp_sentry.set_header_suffix(sen_hdr)

        self._sentry_mode_row = Adw.ComboRow(title="Modo de autenticação")
        self._sentry_mode_row.set_model(Gtk.StringList.new([lbl for _, lbl in SENTRY_MODE_OPTIONS]))
        self._sentry_mode_row.connect("notify::selected", self._on_sentry_mode_changed)
        grp_sentry.add(self._sentry_mode_row)

        self._sentry_cli_login_row = Adw.ActionRow(
            title="Autenticação CLI Sentry",
            subtitle="Executa `sentry auth login` para autenticar via OAuth no navegador.",
        )
        btn_sen_oauth = Gtk.Button(label="Login OAuth CLI")
        btn_sen_oauth.set_valign(Gtk.Align.CENTER)
        btn_sen_oauth.connect("clicked", lambda *_: self._launch_oauth_cli("sentry"))
        self._sentry_cli_login_row.add_suffix(btn_sen_oauth)
        grp_sentry.add(self._sentry_cli_login_row)

        self._sentry_token_row = Adw.PasswordEntryRow(title="Auth Token (modo Token API)")
        btn_open_stok = Gtk.Button(icon_name="web-browser-symbolic", tooltip_text="Abrir tokens do Sentry")
        btn_open_stok.set_valign(Gtk.Align.CENTER)
        btn_open_stok.connect("clicked", lambda *_: open_browser_url(SENTRY_TOKENS_URL))
        self._sentry_token_row.add_suffix(btn_open_stok)
        grp_sentry.add(self._sentry_token_row)

        self._sentry_url_row = Adw.EntryRow(title="URL Base (padrão https://sentry.io)")
        grp_sentry.add(self._sentry_url_row)

        self._sentry_org_combo = Adw.ComboRow(title="Organizações descobertas")
        self._sentry_org_combo.connect("notify::selected", self._on_sentry_org_picked)
        self._sentry_org_combo.set_visible(False)
        grp_sentry.add(self._sentry_org_combo)

        self._sentry_proj_combo = Adw.ComboRow(title="Projetos descobertos")
        self._sentry_proj_combo.connect("notify::selected", self._on_sentry_proj_picked)
        self._sentry_proj_combo.set_visible(False)
        grp_sentry.add(self._sentry_proj_combo)

        self._sentry_org_row = Adw.EntryRow(title="Organization slug")
        grp_sentry.add(self._sentry_org_row)
        self._sentry_proj_row = Adw.EntryRow(title="Project slug")
        grp_sentry.add(self._sentry_proj_row)

        page.add(grp_sentry)
        return page

    # ------------------------------------------------------------------ Page 5: System
    def _build_system_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage()

        grp_live = Adw.PreferencesGroup(title="Controle do HUD em Execução")
        self._hud_status_row = Adw.ActionRow(title="Status do HUD", subtitle="Verificando...")
        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Atualizar status")
        refresh_btn.set_valign(Gtk.Align.CENTER)
        refresh_btn.connect("clicked", lambda *_: self._refresh_hud_status())
        self._hud_status_row.add_suffix(refresh_btn)
        grp_live.add(self._hud_status_row)

        actions_row = Adw.ActionRow(title="Ações rápidas")
        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_box.set_valign(Gtk.Align.CENTER)

        btn_open = Gtk.Button(label="Abrir HUD")
        btn_open.connect("clicked", self._on_open_hud)
        btn_reload = Gtk.Button(label="Recarregar")
        btn_reload.connect("clicked", self._on_reload_hud)
        btn_stop = Gtk.Button(label="Parar HUD")
        btn_stop.add_css_class("destructive-action")
        btn_stop.connect("clicked", self._on_stop_hud)

        btn_box.append(btn_open)
        btn_box.append(btn_reload)
        btn_box.append(btn_stop)
        actions_row.add_suffix(btn_box)
        grp_live.add(actions_row)
        page.add(grp_live)

        grp_svc = Adw.PreferencesGroup(
            title="Inicialização Automática (systemd --user)",
            description="Mantém o HUD sempre aberto na telinha ao fazer login, com reinício automático em caso de falha.",
        )
        self._autostart_row = Adw.SwitchRow(
            title="Iniciar automaticamente com a sessão",
            subtitle=f"Serviço: {SERVICE_NAME}",
        )
        self._autostart_row.connect("notify::active", self._on_autostart_toggled)
        grp_svc.add(self._autostart_row)
        page.add(grp_svc)

        grp_cfg = Adw.PreferencesGroup(
            title="Arquivo de Configuração",
            description=f"System HUD Linux v{__version__}",
        )
        cfg_file_row = Adw.ActionRow(title="Localização", subtitle=str(config_path()))
        grp_cfg.add(cfg_file_row)

        reset_row = Adw.ActionRow(
            title="Restaurar padrões de fábrica",
            subtitle="Zera todas as preferências e integrações para os valores padrão.",
        )
        reset_btn = Gtk.Button(label="Restaurar")
        reset_btn.add_css_class("destructive-action")
        reset_btn.set_valign(Gtk.Align.CENTER)
        reset_btn.connect("clicked", self._on_reset_all_clicked)
        reset_row.add_suffix(reset_btn)
        grp_cfg.add(reset_row)
        page.add(grp_cfg)

        return page

    # ------------------------------------------------------------------ Populate & Save
    def _refresh_monitors(self) -> None:
        self._monitors = list_monitors(Gdk.Display.get_default())
        labels = ["Automático (detectar telinha secundária)"]
        self._monitor_connectors = [""]
        for mon in self._monitors:
            labels.append(mon.display_label)
            self._monitor_connectors.append(mon.connector)
        current_conn = str(self._cfg.get("display", {}).get("connector") or "")
        if current_conn and current_conn not in self._monitor_connectors:
            labels.append(f"{current_conn} (desconectado)")
            self._monitor_connectors.append(current_conn)
        self._monitor_row.set_model(Gtk.StringList.new(labels))
        idx = self._monitor_connectors.index(current_conn) if current_conn in self._monitor_connectors else 0
        self._monitor_row.set_selected(idx)

    def _refresh_waka_oauth_status_ui(self) -> None:
        connected = bool(self._waka_oauth_access)
        if connected:
            if self._waka_oauth_expires > 0 and self._waka_oauth_expires < time.time():
                sub = "Token expirado (será renovado automaticamente via refresh_token)"
            elif self._waka_oauth_refresh:
                sub = "Conectado via OAuth2 (com renovação automática ativa)"
            else:
                sub = "Conectado via OAuth2"
            self._waka_oauth_status_row.set_subtitle(sub)
            self._waka_oauth_connect_btn.set_label("Reconectar OAuth2")
            self._waka_oauth_disconnect_btn.set_visible(True)
        else:
            self._waka_oauth_status_row.set_subtitle(
                "Informe Client ID + Secret abaixo e clique em Conectar OAuth2."
            )
            self._waka_oauth_connect_btn.set_label("Conectar OAuth2")
            self._waka_oauth_disconnect_btn.set_visible(False)

    def _populate_from_config(self) -> None:
        self._populating_combos = True
        try:
            cfg = self._cfg
            self._lang = normalize_lang(cfg.get("ui", {}).get("language"))
            if self._lang in self._quick_lang_chips:
                self._quick_lang_chips[self._lang].set_active(True)
            self._apply_language_ui()
            self._refresh_monitors()

            # Scale
            scale_val = str(cfg.get("display", {}).get("scale_mode") or "auto")
            scale_idx = next((i for i, (k, _) in enumerate(SCALE_OPTIONS) if k == scale_val), 0)
            self._scale_row.set_selected(scale_idx)
            self._hide_cursor_row.set_active(bool(cfg.get("display", {}).get("hide_cursor", True)))
            self._hide_taskbar_row.set_active(bool(cfg.get("display", {}).get("hide_from_taskbar", True)))

            # Theme
            theme_val = str(cfg.get("theme", {}).get("mode") or "day")
            theme_idx = next((i for i, (k, _) in enumerate(THEME_OPTIONS) if k == theme_val), 0)
            self._theme_row.set_selected(theme_idx)
            if theme_val in self._quick_theme_chips:
                self._quick_theme_chips[theme_val].set_active(True)
            self._night_start_row.set_value(int(cfg.get("theme", {}).get("night_start_hour", 21)))
            self._night_end_row.set_value(int(cfg.get("theme", {}).get("night_end_hour", 7)))
            self._on_theme_mode_changed()

            # Pages
            pages = cfg.get("pages", {})
            self._auto_rotate_row.set_active(bool(pages.get("auto_rotate", True)))
            for pid, sw in self._page_enabled_rows.items():
                active = bool(pages.get("enabled", {}).get(pid, True))
                sw.set_active(active)
                if pid in self._quick_page_toggles:
                    self._quick_page_toggles[pid].set_active(active)
            for pid, spin in self._page_duration_rows.items():
                spin.set_value(int(pages.get("durations_sec", {}).get(pid, 6)))

            # Hardware
            hw = cfg.get("hardware", {})
            self._hw_interval_row.set_value(int(hw.get("interval_sec", 2)))
            self._cpu_warn_row.set_value(int(hw.get("cpu_warn", 75)))
            self._cpu_crit_row.set_value(int(hw.get("cpu_critical", 90)))
            self._ram_warn_row.set_value(int(hw.get("ram_warn", 80)))
            self._ram_crit_row.set_value(int(hw.get("ram_critical", 92)))
            self._gpu_warn_row.set_value(int(hw.get("gpu_warn", 75)))
            self._gpu_crit_row.set_value(int(hw.get("gpu_critical", 90)))
            self._temp_warn_row.set_value(int(hw.get("temp_warn", 80)))
            self._temp_crit_row.set_value(int(hw.get("temp_critical", 95)))

            # AI (Claude + Antigravity)
            ai_cfg = cfg.get("ai", {})
            ai_prov = str(ai_cfg.get("provider") or "auto")
            ai_idx = next((i for i, (k, _) in enumerate(AI_PROVIDER_OPTIONS) if k == ai_prov), 0)
            self._ai_provider_row.set_selected(ai_idx)
            if ai_prov in self._quick_ai_chips:
                self._quick_ai_chips[ai_prov].set_active(True)

            agy_grp = str(ai_cfg.get("antigravity_group") or "auto")
            agy_idx = next((i for i, (k, _) in enumerate(AGY_GROUP_OPTIONS) if k == agy_grp), 0)
            self._agy_group_row.set_selected(agy_idx)

            cl_src = str(ai_cfg.get("claude_source") or "auto")
            cl_idx = next((i for i, (k, _) in enumerate(CLAUDE_SOURCE_OPTIONS) if k == cl_src), 0)
            self._claude_source_row.set_selected(cl_idx)

            c_path = str(
                ai_cfg.get("claude_cache_path")
                or cfg.get("claude", {}).get("cache_path")
                or "~/.claude/claude-usage-cpe.cache.json"
            )
            self._claude_path_row.set_text(c_path)
            self._ai_interval_row.set_value(int(ai_cfg.get("interval_sec", 45)))
            self._on_claude_source_changed()

            # WakaTime
            waka = cfg.get("wakatime", {})
            waka_mode = str(waka.get("auth_mode") or "auto")
            waka_idx = next((i for i, (k, _) in enumerate(WAKATIME_AUTH_OPTIONS) if k == waka_mode), 0)
            self._waka_mode_row.set_selected(waka_idx)
            self._waka_cid_row.set_text(str(waka.get("oauth_client_id") or ""))
            self._waka_csec_row.set_text(str(waka.get("oauth_client_secret") or ""))
            self._quick_waka_cid.set_text(str(waka.get("oauth_client_id") or ""))
            self._quick_waka_csec.set_text(str(waka.get("oauth_client_secret") or ""))
            self._waka_oauth_access = str(waka.get("oauth_access_token") or "")
            self._waka_oauth_refresh = str(waka.get("oauth_refresh_token") or "")
            self._waka_oauth_expires = int(waka.get("oauth_expires_at") or 0)
            self._waka_cfg_row.set_text(str(waka.get("config_path") or "~/.wakatime.cfg"))
            self._waka_key_row.set_text(str(waka.get("api_key") or ""))
            self._refresh_waka_oauth_status_ui()
            self._on_wakatime_mode_changed()

            # Linear
            lin = cfg.get("linear", {})
            self._linear_key_row.set_text(str(lin.get("api_key") or ""))
            self._quick_lin_key.set_text(str(lin.get("api_key") or ""))
            self._linear_team_row.set_text(str(lin.get("team_name") or ""))
            self._linear_sample_row.set_active(bool(lin.get("show_sample_when_unconfigured", True)))

            # Sentry
            sent = cfg.get("sentry", {})
            mode_val = str(sent.get("mode") or "cli")
            mode_idx = next((i for i, (k, _) in enumerate(SENTRY_MODE_OPTIONS) if k == mode_val), 0)
            self._sentry_mode_row.set_selected(mode_idx)
            self._sentry_org_row.set_text(str(sent.get("org") or ""))
            self._sentry_proj_row.set_text(str(sent.get("project") or ""))
            self._quick_sen_org.set_text(str(sent.get("org") or ""))
            self._quick_sen_proj.set_text(str(sent.get("project") or ""))
            self._sentry_token_row.set_text(str(sent.get("auth_token") or ""))
            self._sentry_url_row.set_text(str(sent.get("base_url") or "https://sentry.io"))
            self._on_sentry_mode_changed()

            # Systemd autostart switch
            self._updating_service_switch = True
            unit_ok = _is_systemd_unit_installed()
            self._autostart_row.set_sensitive(unit_ok)
            self._autostart_row.set_active(_is_systemd_enabled() if unit_ok else False)
            if not unit_ok:
                self._autostart_row.set_subtitle("Execute ./install.sh para instalar o serviço systemd --user")
            self._updating_service_switch = False
        finally:
            self._populating_combos = False

    def _collect_config_from_ui(self) -> dict[str, Any]:
        mon_idx = self._monitor_row.get_selected()
        connector = self._monitor_connectors[mon_idx] if mon_idx < len(self._monitor_connectors) else ""
        scale_key = SCALE_OPTIONS[self._scale_row.get_selected()][0]
        theme_key = THEME_OPTIONS[self._theme_row.get_selected()][0]
        ai_provider = AI_PROVIDER_OPTIONS[self._ai_provider_row.get_selected()][0]
        agy_group = AGY_GROUP_OPTIONS[self._agy_group_row.get_selected()][0]
        claude_source = CLAUDE_SOURCE_OPTIONS[self._claude_source_row.get_selected()][0]
        claude_cache = self._claude_path_row.get_text().strip() or "~/.claude/claude-usage-cpe.cache.json"
        waka_mode = WAKATIME_AUTH_OPTIONS[self._waka_mode_row.get_selected()][0]
        sentry_mode = SENTRY_MODE_OPTIONS[self._sentry_mode_row.get_selected()][0]

        checked_sensors = [sid for sid, sw in self._sensor_switches.items() if sw.get_active()]
        default_sensors = [s.sensor_id for s in self._sensors if s.default_selected]
        temp_sensors = [] if set(checked_sensors) == set(default_sensors) else checked_sensors

        return {
            "ui": {
                "language": self._lang,
            },
            "display": {
                "connector": connector,
                "target_width": 960,
                "target_height": 640,
                "windowed_fallback": True,
                "hide_cursor": self._hide_cursor_row.get_active(),
                "hide_from_taskbar": self._hide_taskbar_row.get_active(),
                "scale_mode": scale_key,
            },
            "theme": {
                "mode": theme_key,
                "night_start_hour": int(self._night_start_row.get_value()),
                "night_end_hour": int(self._night_end_row.get_value()),
            },
            "pages": {
                "auto_rotate": self._auto_rotate_row.get_active(),
                "enabled": {pid: sw.get_active() for pid, sw in self._page_enabled_rows.items()},
                "durations_sec": {pid: int(spin.get_value()) for pid, spin in self._page_duration_rows.items()},
            },
            "hardware": {
                "interval_sec": int(self._hw_interval_row.get_value()),
                "temperature_sensors": temp_sensors,
                "cpu_warn": int(self._cpu_warn_row.get_value()),
                "cpu_critical": int(self._cpu_crit_row.get_value()),
                "ram_warn": int(self._ram_warn_row.get_value()),
                "ram_critical": int(self._ram_crit_row.get_value()),
                "gpu_warn": int(self._gpu_warn_row.get_value()),
                "gpu_critical": int(self._gpu_crit_row.get_value()),
                "temp_warn": int(self._temp_warn_row.get_value()),
                "temp_critical": int(self._temp_crit_row.get_value()),
            },
            "ai": {
                "provider": ai_provider,
                "antigravity_group": agy_group,
                "claude_source": claude_source,
                "claude_cache_path": claude_cache,
                "interval_sec": int(self._ai_interval_row.get_value()),
            },
            "claude": {
                "cache_path": claude_cache,
                "interval_sec": int(self._ai_interval_row.get_value()),
            },
            "linear": {
                "api_key": self._linear_key_row.get_text().strip(),
                "team_name": self._linear_team_row.get_text().strip(),
                "interval_sec": 30,
                "show_sample_when_unconfigured": self._linear_sample_row.get_active(),
            },
            "wakatime": {
                "auth_mode": waka_mode,
                "api_key": self._waka_key_row.get_text().strip(),
                "config_path": self._waka_cfg_row.get_text().strip() or "~/.wakatime.cfg",
                "oauth_client_id": self._waka_cid_row.get_text().strip(),
                "oauth_client_secret": self._waka_csec_row.get_text().strip(),
                "oauth_access_token": self._waka_oauth_access,
                "oauth_refresh_token": self._waka_oauth_refresh,
                "oauth_expires_at": self._waka_oauth_expires,
                "interval_sec": 120,
            },
            "sentry": {
                "org": self._sentry_org_row.get_text().strip(),
                "project": self._sentry_proj_row.get_text().strip(),
                "mode": sentry_mode,
                "auth_token": self._sentry_token_row.get_text().strip(),
                "base_url": self._sentry_url_row.get_text().strip() or "https://sentry.io",
                "interval_sec": 120,
            },
        }

    # ------------------------------------------------------------------ Auto-Detect Flow (On-Demand Only)
    def _show_local_config_summary(self) -> None:
        """Populate instant local status without running any slow CLI/network probes on startup."""
        cfg = self._cfg
        target_mon, _ = select_target_monitor(self._monitors, cfg.get("display", {}))
        if target_mon:
            self._set_status_icon(self._chk_hw_icon, "ok")
            self._chk_hw_row.set_subtitle(target_mon.display_label)
        else:
            self._set_status_icon(self._chk_hw_icon, "info")
            self._chk_hw_row.set_subtitle(f"{len(self._monitors)} monitor(s)")

        ai_prov = str(cfg.get("ai", {}).get("provider") or "auto")
        self._set_status_icon(self._chk_agy_icon, "ok" if ai_prov in ("antigravity", "both") else "info")
        self._chk_agy_row.set_subtitle(t("setup.card.sub", self._lang).split(",")[0])
        self._set_status_icon(self._chk_claude_icon, "ok" if ai_prov in ("claude", "both") else "info")
        self._chk_claude_row.set_subtitle("OAuth / local cache")

        sen = cfg.get("sentry", {})
        if sen.get("org") and sen.get("project"):
            self._set_status_icon(self._chk_sen_icon, "ok")
            self._chk_sen_row.set_subtitle(f"{sen['org']}/{sen['project']} ({sen.get('mode', 'cli')})")
        else:
            self._set_status_icon(self._chk_sen_icon, "info")
            self._chk_sen_row.set_subtitle("CLI / Auth Token")

        lin = cfg.get("linear", {})
        if lin.get("api_key"):
            team = f" · {lin['team_name']}" if lin.get("team_name") else ""
            self._set_status_icon(self._chk_lin_icon, "ok")
            self._chk_lin_row.set_subtitle(f"API Key{team}")
        else:
            self._set_status_icon(self._chk_lin_icon, "info")
            self._chk_lin_row.set_subtitle("Personal API Key")

        waka = cfg.get("wakatime", {})
        if waka.get("oauth_access_token"):
            self._set_status_icon(self._chk_waka_icon, "ok")
            self._chk_waka_row.set_subtitle("OAuth2")
        else:
            self._set_status_icon(self._chk_waka_icon, "info")
            self._chk_waka_row.set_subtitle("OAuth2")

        self._hero_note_lbl.set_text("")
        self._hero_note_lbl.set_visible(False)
        self._setup_scan_lbl.set_text(t("setup.card.sub", self._lang))

    def _on_auto_detect_clicked(self, *_args: Any) -> None:
        self._start_auto_detect(silent=False, auto_apply=False)

    def _on_auto_setup_one_click(self, *_args: Any) -> None:
        self._start_auto_detect(silent=False, auto_apply=True)

    def _start_auto_detect(self, *, silent: bool, auto_apply: bool = False) -> None:
        if self._detecting:
            return
        self._detecting = True
        self._auto_detect_btn.set_sensitive(False)
        self._auto_detect_btn.set_label("Configurando..." if auto_apply else "Escaneando...")
        self._hero_note_lbl.set_text(t("pill.busy", self._lang))
        self._hero_note_lbl.set_visible(True)
        self._setup_scan_lbl.set_text("Consultando sensores, CLIs OAuth e parâmetros disponíveis...")
        if not silent:
            self._toast(
                "Auto-configurando tudo que estiver conectado..." if auto_apply else "Reescaneando status...",
                timeout=2,
            )

        snapshot_cfg = self._collect_config_from_ui()
        # Refresh monitor list on main thread (GDK is main-thread only)
        self._refresh_monitors()
        target_mon, mon_reason = select_target_monitor(self._monitors, snapshot_cfg.get("display", {}))

        def worker() -> None:
            try:
                result = run_full_auto_detect(snapshot_cfg)
            except Exception as exc:  # noqa: BLE001
                LOG.exception("Auto-detect failed")
                GLib.idle_add(self._on_auto_detect_failed, str(exc))
                return
            GLib.idle_add(self._on_auto_detect_done, result, target_mon, mon_reason, silent, auto_apply)

        threading.Thread(target=worker, daemon=True).start()

    def _on_auto_detect_failed(self, err: str) -> bool:
        self._detecting = False
        self._auto_detect_btn.set_sensitive(True)
        self._auto_detect_btn.set_label(t("setup.btn.auto", self._lang))
        self._apply_detected_btn.set_sensitive(True)
        self._hero_note_lbl.set_text("ERRO")
        self._setup_scan_lbl.set_text(f"Falha ao escanear: {err}")
        self._toast(f"✖ Falha ao escanear: {err}", timeout=5)
        return False

    def _on_auto_detect_done(
        self,
        res: dict[str, Any],
        target_mon: MonitorInfo | None,
        mon_reason: str,
        silent: bool,
        auto_apply: bool = False,
    ) -> bool:
        self._detecting = False
        self._last_detect = res
        self._auto_detect_btn.set_sensitive(True)
        self._auto_detect_btn.set_label(t("setup.btn.auto", self._lang))
        self._apply_detected_btn.set_sensitive(True)

        # 1. Display + Sensors
        sens_cnt = res.get("sensors_count", 0)
        sens_def = res.get("sensors_default_count", 0)
        if target_mon:
            self._set_status_icon(self._chk_hw_icon, "ok")
            self._chk_hw_row.set_subtitle(
                f"Telinha: {target_mon.display_label} ({mon_reason}) · {sens_cnt} sensores ({sens_def} ativos)"
            )
        else:
            self._set_status_icon(self._chk_hw_icon, "warn")
            self._chk_hw_row.set_subtitle(
                f"Nenhuma telinha secundária detectada ({len(self._monitors)} monitor(es)) · {sens_cnt} sensores"
            )

        # 2. Antigravity
        agy = res.get("antigravity", {})
        if agy.get("ready"):
            self._set_status_icon(self._chk_agy_icon, "ok")
            summary = str(agy.get("summary") or "Conectado")
            self._chk_agy_row.set_subtitle(summary)
            self._agy_account_row.set_subtitle(summary)
        else:
            self._set_status_icon(self._chk_agy_icon, "warn")
            summary = str(agy.get("summary") or "Não autenticado")
            self._chk_agy_row.set_subtitle(summary)
            self._agy_account_row.set_subtitle(summary)

        # 3. Claude
        cl = res.get("claude", {})
        if cl.get("ready"):
            self._set_status_icon(self._chk_claude_icon, "ok")
            parts = []
            if cl.get("logged_in"):
                parts.append(f"OAuth ativo ({cl.get('email') or cl.get('plan') or 'sessão local'})")
            if cl.get("cache_exists"):
                parts.append("cache JSON pronto")
            msg = " · ".join(parts)
            self._chk_claude_row.set_subtitle(msg)
            self._claude_account_row.set_subtitle(msg)
        else:
            self._set_status_icon(self._chk_claude_icon, "info")
            msg = "Sessão OAuth não encontrada — clique em Login OAuth para autenticar"
            if not cl.get("cli_found"):
                msg = "CLI `claude` não instalado (ou configure um cache JSON local)"
            self._chk_claude_row.set_subtitle(msg)
            self._claude_account_row.set_subtitle(msg)

        # 4. WakaTime
        waka = res.get("wakatime", {})
        if waka.get("ready"):
            self._set_status_icon(self._chk_waka_icon, "ok")
            src_labels = {
                "oauth": "Conectado via OAuth2",
                "config_key": "API Key salva nas configurações",
                "wakatime_cfg": "Chave detectada em ~/.wakatime.cfg",
                "env": "Chave detectada na variável WAKATIME_API_KEY",
            }
            self._chk_waka_row.set_subtitle(src_labels.get(waka.get("source"), "Configurado"))
        else:
            self._set_status_icon(self._chk_waka_icon, "info")
            self._chk_waka_row.set_subtitle(
                "Não configurado — conecte via OAuth2 ou informe API Key na aba Integrações"
            )

        # 5. Linear
        lin = res.get("linear", {})
        lin_disc = lin.get("discovery")
        if lin_disc and lin_disc[0]:
            info = lin_disc[1]
            teams = info.get("teams") or []
            self._populate_linear_teams(teams)
            viewer = info.get("viewer_name") or info.get("viewer_email") or "autenticado"
            self._set_status_icon(self._chk_lin_icon, "ok")
            self._chk_lin_row.set_subtitle(f"Conectado ({viewer}) · {len(teams)} time(s) descoberto(s)")
        elif lin.get("key_found"):
            self._set_status_icon(self._chk_lin_icon, "warn")
            err = lin_disc[1] if lin_disc else "falha ao consultar API"
            self._chk_lin_row.set_subtitle(f"Chave encontrada ({lin.get('key_source')}), erro: {err}")
        else:
            self._set_status_icon(self._chk_lin_icon, "info")
            self._chk_lin_row.set_subtitle("Sem API Key (exibindo preview de exemplo se habilitado)")

        # 6. Sentry
        sen = res.get("sentry", {})
        sen_disc = sen.get("discovery")
        sen_local = sen.get("local", {})
        if sen_disc and sen_disc[0]:
            orgs = sen_disc[1].get("orgs") or []
            self._populate_sentry_orgs(orgs)
            total_projs = sum(len(o.get("projects") or []) for o in orgs)
            self._set_status_icon(self._chk_sen_icon, "ok")
            self._chk_sen_row.set_subtitle(
                f"Conectado ({sen.get('recommended_mode')}) · {len(orgs)} org(s), {total_projs} projeto(s)"
            )
        elif sen_local.get("cli_found"):
            self._set_status_icon(self._chk_sen_icon, "info")
            self._chk_sen_row.set_subtitle("CLI `sentry` encontrado — faça Login OAuth CLI ou use Auth Token")
        else:
            self._set_status_icon(self._chk_sen_icon, "info")
            self._chk_sen_row.set_subtitle("Não configurado — informe Auth Token ou instale CLI `sentry`")

        ready_cnt = sum(
            1
            for ok in (
                bool(target_mon),
                bool(agy.get("ready")),
                bool(cl.get("ready")),
                bool(waka.get("ready")),
                bool(lin_disc and lin_disc[0]),
                bool(sen_disc and sen_disc[0]),
            )
            if ok
        )
        rec_ai = res.get("recommended_ai_provider", "auto")
        self._hero_note_lbl.set_text(t("setup.ready_badge", self._lang, n=ready_cnt))
        self._hero_note_lbl.set_visible(True)
        self._setup_scan_lbl.set_text(t("setup.ready_summary", self._lang, n=ready_cnt, ai=rec_ai))
        if auto_apply:
            self._on_apply_detected_clicked()
            return False
        if not silent:
            self._toast(f"✔ Auto-detecção concluída ({ready_cnt}/6 itens prontos)!")
        return False

    def _on_apply_detected_clicked(self, *_args: Any) -> None:
        if not self._last_detect:
            self._start_auto_detect(silent=False)
            return

        res = self._last_detect
        applied: list[str] = []

        # 1. Recommended AI provider
        rec_ai = str(res.get("recommended_ai_provider") or "auto")
        ai_idx = next((i for i, (k, _) in enumerate(AI_PROVIDER_OPTIONS) if k == rec_ai), 0)
        self._populating_combos = True
        self._ai_provider_row.set_selected(ai_idx)
        if rec_ai in self._quick_ai_chips:
            self._quick_ai_chips[rec_ai].set_active(True)
        self._populating_combos = False
        applied.append(f"IA={rec_ai}")

        # 2. WakaTime env key if not configured yet
        waka = res.get("wakatime", {})
        if waka.get("detected_env_key") and not self._waka_key_row.get_text().strip() and not self._waka_oauth_access:
            self._waka_key_row.set_text(str(waka["detected_env_key"]))
            applied.append("WakaTime key")

        # 3. Linear env key & first discovered team (only if empty)
        lin = res.get("linear", {})
        if lin.get("detected_key") and not self._linear_key_row.get_text().strip():
            self._linear_key_row.set_text(str(lin["detected_key"]))
            applied.append("Linear key")
        if self._linear_teams and not self._linear_team_row.get_text().strip() and len(self._linear_teams) == 1:
            self._linear_team_row.set_text(self._linear_teams[0]["name"])
            applied.append(f"Linear team={self._linear_teams[0]['name']}")

        # 4. Sentry local credentials & discovered org/project
        sen = res.get("sentry", {})
        sen_local = sen.get("local", {})
        if sen_local.get("token") and not self._sentry_token_row.get_text().strip():
            self._sentry_token_row.set_text(str(sen_local["token"]))
            applied.append("Sentry token")
        if sen_local.get("url") and self._sentry_url_row.get_text().strip() in ("", "https://sentry.io"):
            self._sentry_url_row.set_text(str(sen_local["url"]))
        rec_mode = str(sen.get("recommended_mode") or "")
        if rec_mode in ("cli", "token"):
            m_idx = next((i for i, (k, _) in enumerate(SENTRY_MODE_OPTIONS) if k == rec_mode), 0)
            self._sentry_mode_row.set_selected(m_idx)
        if not self._sentry_org_row.get_text().strip():
            if sen_local.get("org"):
                self._sentry_org_row.set_text(str(sen_local["org"]))
                applied.append(f"Sentry org={sen_local['org']}")
            elif self._sentry_orgs:
                first_org = self._sentry_orgs[0]
                self._sentry_org_row.set_text(first_org["slug"])
                applied.append(f"Sentry org={first_org['slug']}")
                if not self._sentry_proj_row.get_text().strip() and first_org.get("projects"):
                    first_proj = first_org["projects"][0]["slug"]
                    self._sentry_proj_row.set_text(first_proj)
                    applied.append(f"Sentry proj={first_proj}")
        if not self._sentry_proj_row.get_text().strip() and sen_local.get("project"):
            self._sentry_proj_row.set_text(str(sen_local["project"]))

        # Sync quick setup fields after applying detected values
        self._quick_sen_org.set_text(self._sentry_org_row.get_text().strip())
        self._quick_sen_proj.set_text(self._sentry_proj_row.get_text().strip())
        self._quick_lin_key.set_text(self._linear_key_row.get_text().strip())
        self._quick_waka_cid.set_text(self._waka_cid_row.get_text().strip())
        self._quick_waka_csec.set_text(self._waka_csec_row.get_text().strip())

        # Save & hot-reload HUD immediately
        self._cfg = self._collect_config_from_ui()
        save_config(self._cfg)
        send_command("reload")
        summary = ", ".join(applied) if applied else "parâmetros atuais"
        self._toast(f"✔ Aplicado e salvo ({summary})!", timeout=5)
        self._refresh_hud_status()

    # ------------------------------------------------------------------ OAuth & Discovery Actions
    def _launch_oauth_cli(self, provider: str) -> None:
        ok, msg = launch_cli_oauth(provider)
        prefix = "✔ " if ok else "✖ "
        self._toast(f"{prefix}{msg}", timeout=6)

    def _on_wakatime_oauth_connect(self, *_args: Any) -> None:
        if self._oauth_running:
            self._oauth_cancel_event.set()
            return

        cid = self._waka_cid_row.get_text().strip()
        csec = self._waka_csec_row.get_text().strip()
        if not cid or not csec:
            self._toast(
                "Informe o OAuth Client ID e Client Secret (clique em 'Criar/Ver App' e cole a Redirect URI).",
                timeout=6,
            )
            return

        self._oauth_running = True
        self._oauth_cancel_event.clear()
        self._waka_oauth_connect_btn.set_label("Cancelar espera...")
        self._waka_oauth_status_row.set_subtitle(
            "Aguardando autorização no navegador (http://127.0.0.1:48921/callback)..."
        )
        self._toast("Abrindo navegador para autorizar o WakaTime via OAuth2...", timeout=4)

        def worker() -> None:
            ok, result = run_wakatime_oauth_flow(
                cid,
                csec,
                timeout_sec=180,
                cancel_event=self._oauth_cancel_event,
            )
            GLib.idle_add(self._on_wakatime_oauth_done, ok, result)

        threading.Thread(target=worker, daemon=True).start()

    def _on_wakatime_oauth_done(self, ok: bool, result: Any) -> bool:
        self._oauth_running = False
        if ok and isinstance(result, dict):
            self._waka_oauth_access = str(result.get("access_token") or "")
            self._waka_oauth_refresh = str(result.get("refresh_token") or "")
            self._waka_oauth_expires = int(result.get("expires_at") or 0)
            self._refresh_waka_oauth_status_ui()
            # Persist tokens immediately & live-reload HUD
            self._cfg = self._collect_config_from_ui()
            save_config(self._cfg)
            send_command("reload")
            self._set_status_icon(self._chk_waka_icon, "ok")
            self._chk_waka_row.set_subtitle("Conectado via OAuth2 (salvo automaticamente)")
            self._quick_waka_save_btn.set_sensitive(True)
            self._quick_waka_save_btn.set_label("Reconectar via Navegador (OAuth2)")
            GLib.timeout_add(220, lambda: (self._chk_waka_row.set_expanded(False), False)[1])
            self._toast("✔ WakaTime conectado via OAuth2 e aplicado ao HUD!", timeout=5)
        else:
            self._refresh_waka_oauth_status_ui()
            self._quick_waka_save_btn.set_sensitive(True)
            self._quick_waka_save_btn.set_label("Conectar via Navegador (OAuth2)")
            self._set_status_icon(self._chk_waka_icon, "warn")
            self._chk_waka_row.set_subtitle(str(result))
            self._toast(f"✖ {result}", timeout=6)
        return False

    def _on_wakatime_oauth_disconnect(self, *_args: Any) -> None:
        self._waka_oauth_access = ""
        self._waka_oauth_refresh = ""
        self._waka_oauth_expires = 0
        self._refresh_waka_oauth_status_ui()
        self._cfg = self._collect_config_from_ui()
        save_config(self._cfg)
        send_command("reload")
        self._toast("Sessão OAuth2 do WakaTime desconectada.")

    def _on_save_wakatime_cfg(self, *_args: Any) -> None:
        key = self._waka_key_row.get_text().strip()
        if not key:
            self._toast("Informe uma API Key do WakaTime primeiro.", timeout=4)
            return
        try:
            target = write_wakatime_cfg_key(key, expand_path(self._waka_cfg_row.get_text().strip() or "~/.wakatime.cfg"))
            self._toast(f"✔ API Key salva com segurança (0600) em {target}!", timeout=5)
        except Exception as exc:  # noqa: BLE001
            self._toast(f"✖ Erro ao salvar .wakatime.cfg: {exc}", timeout=5)

    def _populate_linear_teams(self, teams: list[dict[str, str]]) -> None:
        self._linear_teams = teams
        if not teams:
            self._linear_teams_combo.set_visible(False)
            return
        self._populating_combos = True
        try:
            labels = ["Todos os times (sem filtro)"] + [
                f"{t['name']} ({t['key']})" if t.get("key") else t["name"] for t in teams
            ]
            self._linear_teams_combo.set_model(Gtk.StringList.new(labels))
            cur = self._linear_team_row.get_text().strip().lower()
            sel = 0
            for idx, t in enumerate(teams, start=1):
                if t["name"].lower() == cur:
                    sel = idx
                    break
            self._linear_teams_combo.set_selected(sel)
            self._linear_teams_combo.set_visible(True)
        finally:
            self._populating_combos = False

    def _on_linear_team_picked(self, *_args: Any) -> None:
        if self._populating_combos:
            return
        idx = self._linear_teams_combo.get_selected()
        if idx == 0:
            self._linear_team_row.set_text("")
        elif 1 <= idx <= len(self._linear_teams):
            self._linear_team_row.set_text(self._linear_teams[idx - 1]["name"])

    def _on_discover_linear(self, *_args: Any) -> None:
        key = self._linear_key_row.get_text().strip()
        self._toast("Consultando times do Linear...", timeout=2)

        def worker() -> None:
            ok, result = discover_linear_params(key)
            GLib.idle_add(self._on_discover_linear_done, ok, result)

        threading.Thread(target=worker, daemon=True).start()

    def _on_discover_linear_done(self, ok: bool, result: Any) -> bool:
        if ok and isinstance(result, dict):
            teams = result.get("teams") or []
            self._populate_linear_teams(teams)
            viewer = result.get("viewer_name") or result.get("viewer_email") or ""
            self._toast(f"✔ Linear ({viewer}): {len(teams)} time(s) descoberto(s)!", timeout=5)
        else:
            self._toast(f"✖ {result}", timeout=5)
        return False

    def _populate_sentry_orgs(self, orgs: list[dict[str, Any]]) -> None:
        self._sentry_orgs = orgs
        if not orgs:
            self._sentry_org_combo.set_visible(False)
            self._sentry_proj_combo.set_visible(False)
            return
        self._populating_combos = True
        try:
            org_labels = [f"{o['name']} ({o['slug']})" for o in orgs]
            self._sentry_org_combo.set_model(Gtk.StringList.new(org_labels))
            cur_org = self._sentry_org_row.get_text().strip().lower()
            sel = next((i for i, o in enumerate(orgs) if o["slug"].lower() == cur_org), 0)
            self._sentry_org_combo.set_selected(sel)
            self._sentry_org_combo.set_visible(True)
            self._populate_sentry_projects_for_org(orgs[sel])
        finally:
            self._populating_combos = False

    def _populate_sentry_projects_for_org(self, org: dict[str, Any]) -> None:
        projs = org.get("projects") or []
        if not projs:
            self._sentry_proj_combo.set_visible(False)
            return
        proj_labels = [f"{p['name']} ({p['slug']})" for p in projs]
        self._sentry_proj_combo.set_model(Gtk.StringList.new(proj_labels))
        cur_proj = self._sentry_proj_row.get_text().strip().lower()
        sel = next((i for i, p in enumerate(projs) if p["slug"].lower() == cur_proj), 0)
        self._sentry_proj_combo.set_selected(sel)
        self._sentry_proj_combo.set_visible(True)

    def _on_sentry_org_picked(self, *_args: Any) -> None:
        if self._populating_combos:
            return
        idx = self._sentry_org_combo.get_selected()
        if 0 <= idx < len(self._sentry_orgs):
            org = self._sentry_orgs[idx]
            self._sentry_org_row.set_text(org["slug"])
            self._populating_combos = True
            self._populate_sentry_projects_for_org(org)
            self._populating_combos = False
            projs = org.get("projects") or []
            if projs:
                self._sentry_proj_row.set_text(projs[0]["slug"])

    def _on_sentry_proj_picked(self, *_args: Any) -> None:
        if self._populating_combos:
            return
        org_idx = self._sentry_org_combo.get_selected()
        proj_idx = self._sentry_proj_combo.get_selected()
        if 0 <= org_idx < len(self._sentry_orgs):
            projs = self._sentry_orgs[org_idx].get("projects") or []
            if 0 <= proj_idx < len(projs):
                self._sentry_proj_row.set_text(projs[proj_idx]["slug"])

    def _on_discover_sentry(self, *_args: Any) -> None:
        mode = SENTRY_MODE_OPTIONS[self._sentry_mode_row.get_selected()][0]
        token = self._sentry_token_row.get_text().strip()
        url = self._sentry_url_row.get_text().strip() or "https://sentry.io"
        self._toast("Consultando organizações e projetos no Sentry...", timeout=2)

        def worker() -> None:
            ok, result = discover_sentry_params(mode, token, url)
            GLib.idle_add(self._on_discover_sentry_done, ok, result)

        threading.Thread(target=worker, daemon=True).start()

    def _on_discover_sentry_done(self, ok: bool, result: Any) -> bool:
        if ok and isinstance(result, dict):
            orgs = result.get("orgs") or []
            self._populate_sentry_orgs(orgs)
            if orgs and not self._sentry_org_row.get_text().strip():
                self._sentry_org_row.set_text(orgs[0]["slug"])
                projs = orgs[0].get("projects") or []
                if projs and not self._sentry_proj_row.get_text().strip():
                    self._sentry_proj_row.set_text(projs[0]["slug"])
            total_p = sum(len(o.get("projects") or []) for o in orgs)
            self._toast(f"✔ Sentry: {len(orgs)} org(s) e {total_p} projeto(s) descobertos!", timeout=5)
        else:
            self._toast(f"✖ {result}", timeout=5)
        return False

    # ------------------------------------------------------------------ Signal Handlers
    def _save_and_reload_quick(self, toast_msg: str | None = None) -> None:
        self._cfg = self._collect_config_from_ui()
        save_config(self._cfg)
        send_command("reload")
        if toast_msg:
            self._toast(toast_msg, timeout=3)

    def _apply_language_ui(self) -> None:
        lang = self._lang
        for page_id, key in (
            ("setup", "nav.setup"),
            ("display", "nav.display"),
            ("hardware", "nav.hardware"),
            ("integrations", "nav.integrations"),
            ("system", "nav.system"),
        ):
            if page_id in self._nav_buttons:
                self._nav_buttons[page_id].set_label(t(key, lang))
        self._save_btn.set_label(t("btn.save_apply", lang))
        self._hero_title_lbl.set_text(t("setup.card.title", lang))
        self._hero_headline_lbl.set_text(t("setup.card.headline", lang))
        if not self._detecting:
            self._auto_detect_btn.set_label(t("setup.btn.auto", lang))
        self._vis_title_lbl.set_text(t("setup.visual.title", lang))
        self._vis_note_lbl.set_text(t("setup.visual.note", lang))
        self._lang_lbl.set_text(t("setup.visual.lang", lang))
        self._theme_lbl.set_text(t("setup.visual.theme", lang))
        self._ai_lbl.set_text(t("setup.visual.ai", lang))
        self._pages_lbl.set_text(t("setup.visual.pages", lang))
        for k in ("day", "night", "auto"):
            self._quick_theme_chips[k].set_label(t(f"theme.{k}", lang))
        self._quick_ai_chips["auto"].set_label(t("ai.auto", lang))
        self._quick_ai_chips["both"].set_label(t("ai.both", lang))
        for pid in ("main", "tasks", "coding", "errors"):
            self._quick_page_toggles[pid].set_label(t(f"page.{pid}", lang))
        self._svc_title_lbl.set_text(t("setup.services.title", lang))
        self._svc_note_lbl.set_text(t("setup.services.note", lang))
        self._chk_hw_row.set_language(lang, t("svc.hw.title", lang))
        self._chk_agy_row.set_language(lang, t("svc.agy.title", lang))
        self._chk_claude_row.set_language(lang, t("svc.claude.title", lang))
        self._chk_sen_row.set_language(lang, t("svc.sentry.title", lang))
        self._chk_lin_row.set_language(lang, t("svc.linear.title", lang))
        self._chk_waka_row.set_language(lang, t("svc.wakatime.title", lang))
        self._btn_go_disp.set_label(t("btn.adjust", lang))
        self._quick_sen_save_btn.set_label(t("btn.save_test", lang))
        self._quick_lin_save_btn.set_label(t("btn.connect_save", lang))
        self._quick_waka_save_btn.set_label(t("btn.waka_oauth", lang))
        self._cli_title_lbl.set_text(t("cli.card.title", lang))
        self._btn_copy_cli.set_label(t("btn.copy", lang))

    def _on_quick_lang_chip_toggled(self, btn: Gtk.ToggleButton, code: str) -> None:
        if self._populating_combos or not btn.get_active():
            return
        self._lang = normalize_lang(code)
        self._apply_language_ui()
        self._save_and_reload_quick(f"✔ {LANGUAGE_LABELS[self._lang]}")

    def _on_quick_theme_chip_toggled(self, btn: Gtk.ToggleButton, key: str) -> None:
        if self._populating_combos or not btn.get_active():
            return
        idx = next((i for i, (k, _) in enumerate(THEME_OPTIONS) if k == key), 0)
        self._populating_combos = True
        self._theme_row.set_selected(idx)
        self._on_theme_mode_changed()
        self._populating_combos = False
        self._save_and_reload_quick(f"✔ Tema alterado para {THEME_OPTIONS[idx][1]}")

    def _on_quick_ai_chip_toggled(self, btn: Gtk.ToggleButton, key: str) -> None:
        if self._populating_combos or not btn.get_active():
            return
        idx = next((i for i, (k, _) in enumerate(AI_PROVIDER_OPTIONS) if k == key), 0)
        self._populating_combos = True
        self._ai_provider_row.set_selected(idx)
        self._populating_combos = False
        self._save_and_reload_quick(f"✔ Provedor de IA: {AI_PROVIDER_OPTIONS[idx][1]}")

    def _on_quick_page_toggled(self, btn: Gtk.ToggleButton, pid: str) -> None:
        if self._populating_combos:
            return
        if pid in self._page_enabled_rows:
            self._page_enabled_rows[pid].set_active(btn.get_active())
        self._save_and_reload_quick("✔ Páginas do HUD atualizadas")

    def _on_quick_save_sentry(self, *_args: Any) -> None:
        org = self._quick_sen_org.get_text().strip()
        proj = self._quick_sen_proj.get_text().strip()
        if org:
            self._sentry_org_row.set_text(org)
        if proj:
            self._sentry_proj_row.set_text(proj)

        self._quick_sen_save_btn.set_sensitive(False)
        self._quick_sen_save_btn.set_label("Conectando...")
        self._set_status_icon(self._chk_sen_icon, "busy")
        self._chk_sen_row.set_subtitle("Validando conexão com Sentry...")

        mode = SENTRY_MODE_OPTIONS[self._sentry_mode_row.get_selected()][0]
        token = self._sentry_token_row.get_text().strip()
        url = self._sentry_url_row.get_text().strip() or "https://sentry.io"
        snapshot = self._collect_config_from_ui()

        def worker() -> None:
            if not org or not proj:
                ok_d, res_d = discover_sentry_params(mode, token, url)
                GLib.idle_add(self._on_quick_sentry_discover_done, ok_d, res_d)
            else:
                ok_t, msg_t = test_sentry_connection(snapshot["sentry"])
                GLib.idle_add(self._on_quick_sentry_test_done, ok_t, msg_t, org, proj)

        threading.Thread(target=worker, daemon=True).start()

    def _on_quick_sentry_discover_done(self, ok: bool, result: Any) -> bool:
        self._quick_sen_save_btn.set_sensitive(True)
        self._quick_sen_save_btn.set_label("Salvar & Testar")
        if ok and isinstance(result, dict):
            orgs = result.get("orgs") or []
            self._populate_sentry_orgs(orgs)
            if orgs:
                chosen_org = self._sentry_org_row.get_text().strip() or orgs[0]["slug"]
                self._sentry_org_row.set_text(chosen_org)
                self._quick_sen_org.set_text(chosen_org)
                projs = orgs[0].get("projects") or []
                chosen_proj = self._sentry_proj_row.get_text().strip() or (projs[0]["slug"] if projs else "")
                if chosen_proj:
                    self._sentry_proj_row.set_text(chosen_proj)
                    self._quick_sen_proj.set_text(chosen_proj)
                self._save_and_reload_quick(f"✔ Sentry conectado ({chosen_org}/{chosen_proj})!")
                self._set_status_icon(self._chk_sen_icon, "ok")
                self._chk_sen_row.set_subtitle(f"Conectado · {chosen_org}/{chosen_proj}")
                GLib.timeout_add(220, lambda: (self._chk_sen_row.set_expanded(False), False)[1])
                return False
        self._set_status_icon(self._chk_sen_icon, "warn")
        self._chk_sen_row.set_subtitle(str(result))
        self._toast(f"✖ Sentry: {result}", timeout=5)
        return False

    def _on_quick_sentry_test_done(self, ok: bool, msg: str, org: str, proj: str) -> bool:
        self._quick_sen_save_btn.set_sensitive(True)
        self._quick_sen_save_btn.set_label("Salvar & Testar")
        if ok:
            self._save_and_reload_quick(f"✔ Sentry conectado ({org}/{proj})!")
            self._set_status_icon(self._chk_sen_icon, "ok")
            self._chk_sen_row.set_subtitle(f"Conectado · {org}/{proj}")
            GLib.timeout_add(220, lambda: (self._chk_sen_row.set_expanded(False), False)[1])
        else:
            self._set_status_icon(self._chk_sen_icon, "warn")
            self._chk_sen_row.set_subtitle(msg)
            self._toast(f"✖ Sentry: {msg}", timeout=5)
        return False

    def _on_quick_save_linear(self, *_args: Any) -> None:
        key = self._quick_lin_key.get_text().strip()
        if not key:
            self._toast("Cole sua Linear API Key (lin_api_...) primeiro.", timeout=4)
            return
        self._linear_key_row.set_text(key)
        self._quick_lin_save_btn.set_sensitive(False)
        self._quick_lin_save_btn.set_label("Conectando...")
        self._set_status_icon(self._chk_lin_icon, "busy")
        self._chk_lin_row.set_subtitle("Validando chave e descobrindo times no Linear...")

        def worker() -> None:
            ok, result = discover_linear_params(key)
            GLib.idle_add(self._on_quick_linear_done, ok, result)

        threading.Thread(target=worker, daemon=True).start()

    def _on_quick_linear_done(self, ok: bool, result: Any) -> bool:
        self._quick_lin_save_btn.set_sensitive(True)
        self._quick_lin_save_btn.set_label("Conectar & Salvar")
        if ok and isinstance(result, dict):
            teams = result.get("teams") or []
            self._populate_linear_teams(teams)
            if len(teams) == 1 and not self._linear_team_row.get_text().strip():
                self._linear_team_row.set_text(teams[0]["name"])
            viewer = result.get("viewer_name") or result.get("viewer_email") or "autenticado"
            team_note = f" · {self._linear_team_row.get_text().strip()}" if self._linear_team_row.get_text().strip() else f" · {len(teams)} time(s)"
            self._save_and_reload_quick(f"✔ Linear conectado ({viewer})!")
            self._set_status_icon(self._chk_lin_icon, "ok")
            self._chk_lin_row.set_subtitle(f"Conectado ({viewer}){team_note}")
            GLib.timeout_add(220, lambda: (self._chk_lin_row.set_expanded(False), False)[1])
        else:
            self._set_status_icon(self._chk_lin_icon, "warn")
            self._chk_lin_row.set_subtitle(str(result))
            self._toast(f"✖ Linear: {result}", timeout=5)
        return False

    def _on_quick_waka_oauth(self, *_args: Any) -> None:
        if self._oauth_running:
            self._oauth_cancel_event.set()
            return
        cid = self._quick_waka_cid.get_text().strip()
        csec = self._quick_waka_csec.get_text().strip()
        if not cid or not csec:
            self._toast("Informe o OAuth Client ID e Client Secret (clique em 'Criar App' e cole a Redirect URI).", timeout=5)
            return
        self._waka_cid_row.set_text(cid)
        self._waka_csec_row.set_text(csec)
        self._quick_waka_save_btn.set_label("Aguardando navegador... (Cancelar)")
        self._set_status_icon(self._chk_waka_icon, "busy")
        self._chk_waka_row.set_subtitle("Autorize o WakaTime na aba do navegador...")
        self._on_wakatime_oauth_connect()

    def _on_ai_provider_changed(self, *_args: Any) -> None:
        if self._populating_combos:
            return
        self._populating_combos = True
        key = AI_PROVIDER_OPTIONS[self._ai_provider_row.get_selected()][0]
        if key in self._quick_ai_chips:
            self._quick_ai_chips[key].set_active(True)
        self._populating_combos = False

    def _on_claude_source_changed(self, *_args: Any) -> None:
        src = CLAUDE_SOURCE_OPTIONS[self._claude_source_row.get_selected()][0]
        self._claude_path_row.set_visible(src in ("auto", "cache"))
        self._claude_account_row.set_visible(src in ("auto", "oauth"))

    def _on_wakatime_mode_changed(self, *_args: Any) -> None:
        mode = WAKATIME_AUTH_OPTIONS[self._waka_mode_row.get_selected()][0]
        show_oauth = mode in ("auto", "oauth")
        show_key = mode in ("auto", "api_key")
        self._waka_oauth_status_row.set_visible(show_oauth)
        self._waka_redirect_row.set_visible(show_oauth)
        self._waka_cid_row.set_visible(show_oauth)
        self._waka_csec_row.set_visible(show_oauth)
        self._waka_cfg_row.set_visible(show_key)
        self._waka_key_row.set_visible(show_key)

    def _on_theme_mode_changed(self, *_args: Any) -> None:
        is_auto = THEME_OPTIONS[self._theme_row.get_selected()][0] == "auto"
        self._night_start_row.set_visible(is_auto)
        self._night_end_row.set_visible(is_auto)

    def _on_sentry_mode_changed(self, *_args: Any) -> None:
        is_token = SENTRY_MODE_OPTIONS[self._sentry_mode_row.get_selected()][0] == "token"
        self._sentry_cli_login_row.set_visible(not is_token)
        self._sentry_token_row.set_visible(is_token)
        self._sentry_url_row.set_visible(is_token)

    def _on_save_clicked(self, *_args: Any) -> None:
        self._cfg = self._collect_config_from_ui()
        save_config(self._cfg)
        reply = send_command("reload")
        if reply and reply.get("ok"):
            self._toast("✔ Configurações salvas e aplicadas ao HUD ao vivo!")
        else:
            self._toast("✔ Configurações salvas! (HUD não está rodando no momento)")
        self._refresh_hud_status()

    def _run_async_test(self, fn: Any, *args: Any) -> None:
        self._toast("Testando conexão...", timeout=2)

        def worker() -> None:
            ok, msg = fn(*args)
            prefix = "✔ " if ok else "✖ "
            GLib.idle_add(self._toast, f"{prefix}{msg}", 6)

        threading.Thread(target=worker, daemon=True).start()

    def _on_test_antigravity(self, *_args: Any) -> None:
        cfg = self._collect_config_from_ui()
        self._run_async_test(test_antigravity_connection, cfg)

    def _on_test_claude(self, *_args: Any) -> None:
        cfg = self._collect_config_from_ui()
        self._run_async_test(test_claude_connection, cfg)

    def _on_test_linear(self, *_args: Any) -> None:
        self._run_async_test(
            test_linear_connection,
            self._linear_key_row.get_text(),
            self._linear_team_row.get_text(),
        )

    def _on_test_wakatime(self, *_args: Any) -> None:
        waka_cfg = self._collect_config_from_ui()["wakatime"]
        self._run_async_test(test_wakatime_connection, waka_cfg)

    def _on_test_sentry(self, *_args: Any) -> None:
        cfg = self._collect_config_from_ui()["sentry"]
        self._run_async_test(test_sentry_connection, cfg)

    def _refresh_hud_status(self) -> None:
        status = send_command("status")
        if status and status.get("ok"):
            mode = "Kiosk" if status.get("kiosk") else "Janela"
            mon = status.get("monitor", "?")
            page = status.get("page", "?")
            theme = status.get("theme", "day")
            ai_mode = status.get("ai_active_mode", "?")
            up = int(float(status.get("uptime_sec") or 0))
            self._hud_status_row.set_subtitle(
                f"Ativo ({mode}) · {mon} · pág: {page} · IA: {ai_mode} · tema: {theme} · {up}s"
            )
        else:
            self._hud_status_row.set_subtitle("Parado (não está rodando)")

    def _on_open_hud(self, *_args: Any) -> None:
        if send_command("status"):
            self._toast("O HUD já está em execução.")
            self._refresh_hud_status()
            return
        if _is_systemd_unit_installed():
            subprocess.Popen(["systemctl", "--user", "start", SERVICE_NAME])
        else:
            subprocess.Popen([sys.executable, "-m", "usb_dashboard.cli"], start_new_session=True)
        self._toast("Iniciando HUD na telinha secundária...")
        GLib.timeout_add(1200, self._delayed_status_refresh)

    def _delayed_status_refresh(self) -> bool:
        self._refresh_hud_status()
        return False

    def _on_reload_hud(self, *_args: Any) -> None:
        reply = send_command("reload")
        if reply and reply.get("ok"):
            self._toast("HUD recarregado!")
        else:
            self._toast("HUD não está em execução.")
        self._refresh_hud_status()

    def _on_stop_hud(self, *_args: Any) -> None:
        if _is_systemd_unit_installed():
            subprocess.run(["systemctl", "--user", "stop", SERVICE_NAME], check=False)
        send_command("quit")
        self._toast("HUD encerrado.")
        GLib.timeout_add(600, self._delayed_status_refresh)

    def _on_autostart_toggled(self, switch: Adw.SwitchRow, _param: Any) -> None:
        if self._updating_service_switch:
            return
        action = "enable" if switch.get_active() else "disable"
        proc = subprocess.run(
            ["systemctl", "--user", action, SERVICE_NAME],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            self._toast(
                "Autostart habilitado no systemd --user!"
                if switch.get_active()
                else "Autostart desabilitado."
            )
        else:
            self._toast(f"Erro ao alterar autostart: {proc.stderr.strip() or proc.returncode}", 5)

    def _on_reset_all_clicked(self, *_args: Any) -> None:
        self._cfg = reset_config()
        self._populate_from_config()
        self._rebuild_sensor_rows()
        send_command("reload")
        self._toast("Configurações restauradas para os padrões.")


def run_settings() -> int:
    app = Adw.Application(application_id=APP_ID_SETTINGS, flags=Gio.ApplicationFlags.FLAGS_NONE)
    win_ref: list[SettingsWindow] = []

    def on_activate(application: Gtk.Application) -> None:
        if win_ref:
            win_ref[0].present()
            return
        win = SettingsWindow(application)
        win_ref.append(win)
        win.present()

    app.connect("activate", on_activate)
    return app.run(None)
