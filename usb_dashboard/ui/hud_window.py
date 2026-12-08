"""Main kiosk GTK 4 HUD window with native Wayland fullscreen_on_monitor, dynamic scaling & IPC."""

from __future__ import annotations

import logging
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk

from usb_dashboard import APP_ID_HUD
from usb_dashboard.collectors import MetricsHub
from usb_dashboard.config import load_config
from usb_dashboard.display import MonitorInfo, list_monitors, select_target_monitor
from usb_dashboard.i18n import DEFAULT_LANGUAGE, format_hud_date, normalize_lang, t
from usb_dashboard.ipc import ControlServer
from usb_dashboard.x11_hints import apply_skip_taskbar_hints, get_gtk_window_xid
from usb_dashboard.ui.widgets import (
    AiUsageWidget,
    CpuWidget,
    GpuWidget,
    LinearWidget,
    MemoryWidget,
    PageIndicatorBar,
    SentryWidget,
    TemperaturesWidget,
    TopbarHeartbeat,
    WakaTimeWidget,
)

LOG = logging.getLogger("usb-dashboard.hud")

WEEKDAYS_PT = ("SEG.", "TER.", "QUA.", "QUI.", "SEX.", "SAB.", "DOM.")
MONTHS_PT = ("JAN.", "FEV.", "MAR.", "ABR.", "MAI.", "JUN.", "JUL.", "AGO.", "SET.", "OUT.", "NOV.", "DEZ.")
PAGE_ORDER = ("main", "tasks", "coding", "errors")


def build_scaled_css(scale: float, night: bool) -> str:
    """
    Generate exact proportional typography, padding, and shadow CSS for ANY
    target resolution (e.g. 960x640 -> 1.0, 768x512 -> 0.8, 800x480 -> 0.75,
    1280x800 -> 1.25). Guarantees min-height stays strictly inside the monitor
    so Mutter NEVER overflows the kiosk window onto adjacent displays.
    """
    s = max(0.55, min(2.0, scale))

    def px(base: float, floor: int = 1) -> int:
        return max(floor, round(base * s))

    border = max(2, round(3 * s))
    border_sm = max(2, round(2 * s))
    shadow = max(2, round(4 * s))
    shadow_color = "#090806" if night else "#1c1a17"
    radius = px(12, 8)
    radius_head = max(4, radius - border)
    radius_inner = px(8, 5)

    return f"""
.hud-topbar {{
  min-height: {px(42, 28)}px;
  padding: 0 {px(14, 8)}px;
  border-bottom-width: {border}px;
}}
.hud-brand-title {{ font-size: {px(16, 11)}px; letter-spacing: {max(1, round(1.8 * s))}px; }}
.hud-clock-time  {{ font-size: {px(21, 13)}px; }}
.hud-clock-date  {{ font-size: {px(15, 10)}px; }}
.hud-pause-badge {{
  font-size: {px(12, 9)}px;
  letter-spacing: {max(0, round(0.8 * s))}px;
  padding: {px(2, 1)}px {px(6, 4)}px;
}}

.hud-page-grid {{
  padding: {px(10, 6)}px {px(13, 8)}px {px(13, 8)}px {px(10, 6)}px;
}}

.retro-card {{
  border-width: {border}px;
  border-radius: {radius}px;
  box-shadow: {shadow}px {shadow}px 0px 0px {shadow_color};
}}
.retro-card-head {{
  min-height: {px(32, 22)}px;
  padding: 0 {px(10, 6)}px;
  border-bottom-width: {border}px;
  border-radius: {radius_head}px {radius_head}px 0px 0px;
}}
.retro-card-title {{ font-size: {px(17, 11)}px; letter-spacing: {max(0, round(1.0 * s))}px; }}
.retro-card-note  {{ font-size: {px(15, 10)}px; }}
.retro-card-body  {{ padding: {px(8, 5)}px {px(14, 8)}px {px(9, 5)}px {px(14, 8)}px; }}

.bigvalue-number  {{ font-size: {px(60, 32)}px; }}
.bigvalue-unit    {{ font-size: {px(22, 14)}px; margin-bottom: {px(6, 3)}px; }}
.widget-footer    {{ font-size: {px(20, 12)}px; }}

.stat-box          {{ padding: {px(10, 5)}px {px(12, 6)}px; border-width: {border_sm}px; border-radius: {radius_inner}px; }}
.temp-stat-value   {{ font-size: {px(46, 26)}px; }}
.stat-label        {{ font-size: {px(15, 10)}px; letter-spacing: {max(0, round(0.6 * s))}px; }}

.usage-label       {{ font-size: {px(17, 11)}px; }}
.usage-value       {{ font-size: {px(38, 22)}px; }}
.usage-reset       {{ font-size: {px(17, 11)}px; }}

.ai-dual-head      {{ font-size: {px(15, 10)}px; letter-spacing: {max(0, round(0.8 * s))}px; }}
.ai-dual-sub       {{ font-size: {px(14, 10)}px; }}
.ai-dual-label     {{ font-size: {px(15, 10)}px; }}
.ai-dual-value     {{ font-size: {px(24, 15)}px; }}
.ai-dual-reset     {{ font-size: {px(14, 10)}px; }}

.linear-stat-value {{ font-size: {px(54, 30)}px; }}
.linear-item       {{ padding: {px(10, 5)}px {px(14, 7)}px; border-width: {border_sm}px; border-radius: {radius_inner}px; }}
.linear-item-title {{ font-size: {px(21, 13)}px; }}
.linear-item-id    {{ font-size: {px(16, 11)}px; }}
.linear-item-state {{ font-size: {px(15, 11)}px; padding: {px(4, 2)}px {px(9, 5)}px; border-width: {border_sm}px; }}

.priority-urgent   {{ min-width: {px(20, 14)}px; min-height: {px(20, 14)}px; font-size: {px(14, 10)}px; }}
.priority-bar      {{ min-width: {px(4, 3)}px; }}
.priority-bar-1    {{ min-height: {px(6, 4)}px; }}
.priority-bar-2    {{ min-height: {px(10, 7)}px; }}
.priority-bar-3    {{ min-height: {px(14, 10)}px; }}
.priority-bar-4    {{ min-height: {px(18, 13)}px; }}

.wakatime-stat-value    {{ font-size: {px(52, 28)}px; }}
.wakatime-section-title {{ font-size: {px(16, 10)}px; letter-spacing: {max(0, round(0.5 * s))}px; }}
.wakatime-project       {{ border-width: {border_sm}px; border-radius: {radius_inner}px; }}
.wakatime-project-inner {{ padding: {px(6, 4)}px {px(12, 6)}px; }}
.wakatime-project-name  {{ font-size: {px(19, 12)}px; }}
.wakatime-project-pct   {{ font-size: {px(19, 12)}px; }}

.sentry-stat-value {{ font-size: {px(48, 26)}px; }}
.sentry-item       {{ padding: {px(8, 4)}px {px(14, 7)}px; border-width: {border_sm}px; border-radius: {radius_inner}px; }}
.sentry-item-title {{ font-size: {px(20, 12)}px; }}
.sentry-item-id    {{ font-size: {px(16, 10)}px; }}
.sentry-level      {{ font-size: {px(15, 11)}px; padding: {px(4, 2)}px {px(10, 5)}px; border-width: {border_sm}px; }}
.empty-state       {{ font-size: {px(18, 12)}px; }}
"""


class HudWindow(Gtk.ApplicationWindow):
    def __init__(
        self,
        app: Gtk.Application,
        *,
        force_windowed: bool = False,
        monitor_override: str | None = None,
    ) -> None:
        super().__init__(application=app, title="System HUD")
        self.set_icon_name(APP_ID_HUD)
        self.add_css_class("hud-window")
        self.set_size_request(320, 240)
        self._force_windowed = force_windowed
        self._monitor_override = monitor_override
        self._cfg = load_config()
        self._start_ts = time.time()
        self._active_monitor: MonitorInfo | None = None
        self._is_kiosk = False
        self._night = False
        self._lang = DEFAULT_LANGUAGE
        self._scale = 1.0
        self._last_scale_css_key: tuple[int, bool] | None = None
        self._monitored_gdk_ids: set[int] = set()
        self._reposition_timer_id: int | None = None
        self._cached_window_size: tuple[int, int] = (0, 0)
        self._cached_min_size: tuple[int, int] = (0, 0)

        self._page_ids: list[str] = list(PAGE_ORDER)
        self._page_index = 0
        self._paused = False
        self._rotation_timer_id: int | None = None
        self._progress_timer_id: int | None = None
        self._rotation_started_at: float = 0.0
        self._rotation_duration_sec: float = 8.0
        self._last_ts_by_widget: dict[int, float] = {}

        self._scale_provider = Gtk.CssProvider()
        self._load_css()
        self._build_layout()
        self._setup_shortcuts()

        # Start collectors and IPC control server
        self._hub = MetricsHub(self._cfg)
        self._ipc = ControlServer(self._handle_ipc_command)
        self._ipc.start()

        self._apply_config(initial=True)
        self._watch_monitors()

        # Track live window resize in windowed mode & post-map fullscreen/skip-taskbar binding
        self.connect("realize", self._on_realized)
        self.connect("map", self._on_mapped)
        self.connect("notify::default-width", self._on_window_resized)
        self.connect("notify::default-height", self._on_window_resized)
        self.connect("close-request", self._on_close_request)

        self._hub.start(self._on_collector_update)
        GLib.timeout_add_seconds(1, self._on_second_tick)
        GLib.timeout_add_seconds(30, self._on_theme_tick)

    def _load_css(self) -> None:
        css_path = Path(__file__).with_name("style.css")
        base_provider = Gtk.CssProvider()
        base_provider.load_from_path(str(css_path))
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display,
                base_provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )
            Gtk.StyleContext.add_provider_for_display(
                display,
                self._scale_provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1,
            )

    def _build_layout(self) -> None:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        root.set_hexpand(True)
        root.set_vexpand(True)
        root.set_overflow(Gtk.Overflow.HIDDEN)

        # ---- Topbar ----
        topbar = Gtk.CenterBox()
        topbar.add_css_class("hud-topbar")
        topbar.set_hexpand(True)

        brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        brand.set_valign(Gtk.Align.CENTER)
        self._heartbeat = TopbarHeartbeat()
        title = Gtk.Label(label="SYSTEM HUD")
        title.add_css_class("hud-brand-title")
        brand.append(self._heartbeat)
        brand.append(title)

        click = Gtk.GestureClick.new()
        click.connect("pressed", self._on_brand_clicked)
        brand.add_controller(click)

        center_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        center_box.set_valign(Gtk.Align.CENTER)
        self._pause_badge = Gtk.Label(label=t("hud.paused", self._lang))
        self._pause_badge.add_css_class("hud-pause-badge")
        self._pause_badge.set_valign(Gtk.Align.CENTER)
        self._pause_badge.set_visible(False)

        self._page_indicator = PageIndicatorBar(self._go_to_page)
        center_box.append(self._pause_badge)
        center_box.append(self._page_indicator)

        clock_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        clock_box.set_valign(Gtk.Align.CENTER)
        self._clock_time = Gtk.Label(label="--:--:--")
        self._clock_time.add_css_class("hud-clock-time")
        self._clock_date = Gtk.Label(label="--")
        self._clock_date.add_css_class("hud-clock-date")
        clock_box.append(self._clock_time)
        clock_box.append(self._clock_date)

        topbar.set_start_widget(brand)
        topbar.set_center_widget(center_box)
        topbar.set_end_widget(clock_box)
        root.append(topbar)

        # ---- Pages Stack (non-homogeneous so no hidden page inflates window min-size!) ----
        self._stack = Gtk.Stack()
        self._stack.set_hexpand(True)
        self._stack.set_vexpand(True)
        self._stack.set_hhomogeneous(False)
        self._stack.set_vhomogeneous(False)
        self._stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self._stack.set_transition_duration(260)

        # Instantiate all 8 widgets
        self._cpu = CpuWidget()
        self._mem = MemoryWidget()
        self._gpu = GpuWidget()
        self._temp = TemperaturesWidget()
        self._ai = AiUsageWidget()
        self._linear = LinearWidget()
        self._wakatime = WakaTimeWidget()
        self._sentry = SentryWidget()

        self._widgets = [
            self._cpu,
            self._mem,
            self._gpu,
            self._temp,
            self._ai,
            self._linear,
            self._wakatime,
            self._sentry,
        ]

        # Page 1: main (2x3 grid, AI usage spans 2 columns on bottom row)
        self._main_grid = Gtk.Grid(column_spacing=10, row_spacing=10)
        self._main_grid.add_css_class("hud-page-grid")
        self._main_grid.set_column_homogeneous(True)
        self._main_grid.set_row_homogeneous(True)
        self._main_grid.attach(self._cpu.card, 0, 0, 1, 1)
        self._main_grid.attach(self._mem.card, 1, 0, 1, 1)
        self._main_grid.attach(self._gpu.card, 0, 1, 1, 1)
        self._main_grid.attach(self._temp.card, 1, 1, 1, 1)
        self._main_grid.attach(self._ai.card, 0, 2, 2, 1)
        self._stack.add_named(self._main_grid, "main")

        # Page 2-4: dedicated pages
        self._stack.add_named(self._wrap_single_card(self._linear.card), "tasks")
        self._stack.add_named(self._wrap_single_card(self._wakatime.card), "coding")
        self._stack.add_named(self._wrap_single_card(self._sentry.card), "errors")

        root.append(self._stack)
        self.set_child(root)
        self._update_clock()

    @staticmethod
    def _wrap_single_card(card: Gtk.Widget) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.add_css_class("hud-page-grid")
        box.set_hexpand(True)
        box.set_vexpand(True)
        box.append(card)
        return box

    def _setup_shortcuts(self) -> None:
        key_ctrl = Gtk.EventControllerKey.new()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

    def _on_brand_clicked(self, _gesture: Gtk.GestureClick, n_press: int, _x: float, _y: float) -> None:
        if n_press >= 2:
            self._open_settings_app()

    def _on_key_pressed(
        self,
        _controller: Gtk.EventControllerKey,
        keyval: int,
        _keycode: int,
        state: Gdk.ModifierType,
    ) -> bool:
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)

        if keyval == Gdk.KEY_Escape or (ctrl and keyval in (Gdk.KEY_q, Gdk.KEY_Q)):
            self.close()
            return True

        if keyval == Gdk.KEY_space:
            self._toggle_pause()
            return True

        if keyval == Gdk.KEY_Right:
            self._go_to_page(self._page_index + 1)
            return True

        if keyval == Gdk.KEY_Left:
            self._go_to_page(self._page_index - 1)
            return True

        if keyval == Gdk.KEY_Down:
            self._linear.scroll_by(80.0)
            return True

        if keyval == Gdk.KEY_Up:
            self._linear.scroll_by(-80.0)
            return True

        if keyval == Gdk.KEY_F5 or (ctrl and keyval in (Gdk.KEY_r, Gdk.KEY_R)):
            self._reload_from_disk()
            return True

        if (ctrl and keyval == Gdk.KEY_comma) or keyval in (Gdk.KEY_s, Gdk.KEY_S):
            self._open_settings_app()
            return True

        return False

    def _open_settings_app(self) -> None:
        LOG.info("Launching USB Dashboard Settings window")
        subprocess.Popen(
            [sys.executable, "-m", "usb_dashboard.cli", "--settings"],
            start_new_session=True,
        )

    def _watch_monitors(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        monitors_model = display.get_monitors()
        monitors_model.connect("items-changed", self._on_monitors_changed)
        self._bind_monitor_property_watchers(monitors_model)

    def _bind_monitor_property_watchers(self, monitors_model: Any) -> None:
        """Watch geometry & scale-factor changes on every monitor (GNOME Display Settings edits)."""
        for i in range(monitors_model.get_n_items()):
            mon = monitors_model.get_item(i)
            key = id(mon)
            if key in self._monitored_gdk_ids:
                continue
            self._monitored_gdk_ids.add(key)
            mon.connect("notify::geometry", self._on_monitors_changed)
            mon.connect("notify::scale-factor", self._on_monitors_changed)

    def _on_monitors_changed(self, *_args: Any) -> None:
        display = Gdk.Display.get_default()
        if display is not None:
            self._bind_monitor_property_watchers(display.get_monitors())
        if self._reposition_timer_id is not None:
            GLib.source_remove(self._reposition_timer_id)
        self._reposition_timer_id = GLib.timeout_add(250, self._reposition_window_cb)

    def _reposition_window_cb(self) -> bool:
        self._reposition_timer_id = None
        LOG.info("Monitor topology/geometry changed — re-fitting HUD")
        self._apply_display_placement()
        return False

    def _should_hide_from_taskbar(self) -> bool:
        if self._force_windowed:
            return False
        return bool(self._cfg.get("display", {}).get("hide_from_taskbar", True))

    def _apply_taskbar_hints(self, *, mapped: bool) -> None:
        if not self._should_hide_from_taskbar():
            return
        xid = get_gtk_window_xid(self)
        if xid:
            apply_skip_taskbar_hints(xid, mapped=mapped, sticky=True)

    def _on_realized(self, *_args: Any) -> None:
        self._apply_taskbar_hints(mapped=False)

    def _on_mapped(self, *_args: Any) -> None:
        self._apply_taskbar_hints(mapped=True)
        # Ensure compositor binds fullscreen strictly onto target monitor after surface realization
        GLib.idle_add(self._ensure_kiosk_fit)
        GLib.timeout_add(300, self._reapply_mapped_hints_cb)

    def _reapply_mapped_hints_cb(self) -> bool:
        self._apply_taskbar_hints(mapped=True)
        return False

    def _refresh_cached_metrics(self) -> None:
        self._cached_window_size = (self.get_width(), self.get_height())
        min_sz, _ = self.get_preferred_size()
        self._cached_min_size = (min_sz.width, min_sz.height)

    def _ensure_kiosk_fit(self) -> bool:
        if self._is_kiosk and self._active_monitor and self._active_monitor.gdk_monitor:
            self.fullscreen_on_monitor(self._active_monitor.gdk_monitor)
        self._apply_taskbar_hints(mapped=True)
        self._update_dynamic_scale_from_allocation()
        self._refresh_cached_metrics()
        return False

    def _on_window_resized(self, *_args: Any) -> None:
        if not self._is_kiosk:
            self._update_dynamic_scale_from_allocation()

    def _compute_scale(self, width: int, height: int) -> float:
        mode = str(self._cfg.get("display", {}).get("scale_mode") or "auto")
        if mode == "normal":
            return 1.0
        if mode == "compact":
            return 0.8
        if width <= 0 or height <= 0:
            return 1.0
        return max(0.55, min(2.0, min(width / 960.0, height / 640.0)))

    def _update_dynamic_scale_from_allocation(self) -> None:
        alloc_w = self.get_width()
        alloc_h = self.get_height()
        if alloc_w > 100 and alloc_h > 100:
            new_scale = self._compute_scale(alloc_w, alloc_h)
            if abs(new_scale - self._scale) >= 0.02:
                self._scale = new_scale
                self._sync_theme_and_scale()

    def _apply_display_placement(self) -> None:
        display_cfg = dict(self._cfg.get("display", {}))
        if self._monitor_override:
            display_cfg["connector"] = self._monitor_override

        target: MonitorInfo | None = None
        reason = "forced-windowed"
        if not self._force_windowed:
            monitors = list_monitors(Gdk.Display.get_default())
            target, reason = select_target_monitor(monitors, display_cfg)
            if target:
                LOG.info("Target monitor matched (%s): %s", reason, target.display_label)
            else:
                LOG.warning(
                    "Target monitor not found (%s). Detected: %s",
                    reason,
                    [m.display_label for m in monitors],
                )

        self._active_monitor = target
        self._is_kiosk = target is not None

        if target is not None:
            self._scale = self._compute_scale(target.width, target.height)
        else:
            w = self.get_width() or int(display_cfg.get("target_width") or 960)
            h = self.get_height() or int(display_cfg.get("target_height") or 640)
            self._scale = self._compute_scale(w, h)

        self._sync_theme_and_scale()

        if target is not None and target.gdk_monitor is not None:
            self.set_decorated(False)
            self.set_resizable(True)
            self.set_default_size(target.width, target.height)
            self.fullscreen_on_monitor(target.gdk_monitor)
            if display_cfg.get("hide_cursor", True):
                self.set_cursor_from_name("none")
            else:
                self.set_cursor(None)
        else:
            self.unfullscreen()
            self.set_decorated(True)
            self.set_resizable(True)
            self.set_default_size(
                int(display_cfg.get("target_width") or 960),
                int(display_cfg.get("target_height") or 640),
            )
            self.set_cursor(None)

    def _compute_is_night(self) -> bool:
        theme_cfg = self._cfg.get("theme", {})
        mode = str(theme_cfg.get("mode") or "day").lower()
        if mode == "night":
            return True
        if mode == "day":
            return False
        start_h = int(theme_cfg.get("night_start_hour", 21))
        end_h = int(theme_cfg.get("night_end_hour", 7))
        hour = datetime.now().hour
        if start_h > end_h:
            return hour >= start_h or hour < end_h
        return start_h <= hour < end_h

    def _sync_theme_and_scale(self) -> None:
        self._night = self._compute_is_night()
        if self._night:
            self.add_css_class("theme-night")
        else:
            self.remove_css_class("theme-night")

        scale_bucket = round(self._scale * 100)
        css_key = (scale_bucket, self._night)
        if css_key != self._last_scale_css_key:
            self._last_scale_css_key = css_key
            css = build_scaled_css(self._scale, self._night)
            self._scale_provider.load_from_data(css.encode("utf-8"))

        gap = max(6, round(10 * self._scale))
        self._main_grid.set_column_spacing(gap)
        self._main_grid.set_row_spacing(gap)

        self._heartbeat.set_theme(self._night, self._scale)
        self._page_indicator.set_theme(self._night, self._scale)
        for widget in self._widgets:
            widget.set_theme(self._night, self._scale)

    def _apply_config(self, initial: bool = False) -> None:
        self._lang = normalize_lang(self._cfg.get("ui", {}).get("language"))
        self._pause_badge.set_text(t("hud.paused", self._lang))
        for widget in self._widgets:
            if hasattr(widget, "set_language"):
                widget.set_language(self._lang)
        self._update_clock()

        pages_cfg = self._cfg.get("pages", {})
        enabled_map = pages_cfg.get("enabled", {})
        enabled_pages = [pid for pid in PAGE_ORDER if enabled_map.get(pid, True)]
        if not enabled_pages:
            enabled_pages = ["main"]
        self._page_ids = enabled_pages
        if self._page_index >= len(self._page_ids):
            self._page_index = 0

        self._paused = not bool(pages_cfg.get("auto_rotate", True))
        self._pause_badge.set_visible(self._paused and len(self._page_ids) > 1)
        self._show_page(self._page_index)
        self._schedule_next_rotation()

        self._apply_display_placement()

        if not initial:
            self._hub.reload_config(self._cfg)
            for update in self._hub.get_snapshot().values():
                self._apply_update(update)

    def _show_page(self, index: int) -> None:
        self._page_index = index % len(self._page_ids)
        page_id = self._page_ids[self._page_index]
        self._stack.set_visible_child_name(page_id)
        self._page_indicator.set_state(len(self._page_ids), self._page_index, paused=self._paused)
        self._page_indicator.set_progress(0.0)

    def _go_to_page(self, index: int) -> None:
        if len(self._page_ids) <= 1:
            return
        self._show_page(index)
        self._schedule_next_rotation()

    def _toggle_pause(self) -> None:
        if len(self._page_ids) <= 1:
            return
        self._paused = not self._paused
        self._pause_badge.set_visible(self._paused)
        self._page_indicator.set_paused(self._paused)
        if self._paused:
            self._cancel_rotation()
        else:
            self._schedule_next_rotation()

    def _cancel_rotation(self) -> None:
        if self._rotation_timer_id is not None:
            GLib.source_remove(self._rotation_timer_id)
            self._rotation_timer_id = None
        if self._progress_timer_id is not None:
            GLib.source_remove(self._progress_timer_id)
            self._progress_timer_id = None

    def _schedule_next_rotation(self) -> None:
        self._cancel_rotation()
        if self._paused or len(self._page_ids) <= 1:
            self._page_indicator.set_progress(1.0 if self._paused else 0.0)
            return
        page_id = self._page_ids[self._page_index]
        durations = self._cfg.get("pages", {}).get("durations_sec", {})
        sec = max(2, int(durations.get(page_id, 8)))
        self._rotation_duration_sec = float(sec)
        self._rotation_started_at = time.monotonic()
        self._page_indicator.set_progress(0.0)
        self._rotation_timer_id = GLib.timeout_add_seconds(sec, self._on_rotate_tick)
        self._progress_timer_id = GLib.timeout_add(60, self._on_progress_tick)

    def _on_progress_tick(self) -> bool:
        if self._paused or self._rotation_timer_id is None:
            self._progress_timer_id = None
            return False
        elapsed = time.monotonic() - self._rotation_started_at
        self._page_indicator.set_progress(elapsed / self._rotation_duration_sec)
        return True

    def _on_rotate_tick(self) -> bool:
        self._rotation_timer_id = None
        if not self._paused and len(self._page_ids) > 1:
            self._show_page(self._page_index + 1)
            self._schedule_next_rotation()
        return False

    def _on_collector_update(self, update: dict[str, Any]) -> None:
        GLib.idle_add(self._apply_update, update)

    def _apply_update(self, update: dict[str, Any]) -> bool:
        source = update.get("source")
        ts = float(update.get("ts") or time.time())
        data = update.get("data") or {}
        if source == "hardware":
            self._heartbeat.pulse()
        for widget in self._widgets:
            if widget.source != source:
                continue
            self._last_ts_by_widget[id(widget)] = ts
            widget.card.set_stale(False)
            try:
                widget.update(data, self._cfg)
            except Exception:  # noqa: BLE001
                LOG.exception("Widget %s failed to render", widget.card.widget_id)
        return False

    def _update_clock(self) -> None:
        now = datetime.now()
        self._clock_time.set_text(now.strftime("%H:%M:%S"))
        self._clock_date.set_text(format_hud_date(now, self._lang))

    def _on_second_tick(self) -> bool:
        self._update_clock()
        self._ai.refresh_countdowns()
        if not self._is_kiosk:
            self._update_dynamic_scale_from_allocation()
        self._refresh_cached_metrics()
        now = time.time()
        for widget in self._widgets:
            last_ts = self._last_ts_by_widget.get(id(widget), 0.0)
            is_stale = last_ts > 0.0 and (now - last_ts) > widget.stale_after_sec
            widget.card.set_stale(is_stale)
        return True

    def _on_theme_tick(self) -> bool:
        if self._compute_is_night() != self._night:
            self._sync_theme_and_scale()
        return True

    def _reload_from_disk(self) -> None:
        LOG.info("Reloading config from disk")
        self._cfg = load_config()
        self._apply_config(initial=False)

    def _handle_ipc_command(self, cmd: str) -> dict[str, Any]:
        if cmd == "reload":
            GLib.idle_add(self._reload_from_disk)
            return {"ok": True, "action": "reloaded"}
        if cmd == "page:next":
            GLib.idle_add(self._go_to_page, self._page_index + 1)
            return {"ok": True}
        if cmd == "page:prev":
            GLib.idle_add(self._go_to_page, self._page_index - 1)
            return {"ok": True}
        if cmd == "pause:toggle":
            GLib.idle_add(self._toggle_pause)
            return {"ok": True}
        if cmd == "quit":
            GLib.idle_add(self.close)
            return {"ok": True}
        if cmd == "status":
            w, h = self._cached_window_size
            mw, mh = self._cached_min_size
            return {
                "ok": True,
                "kiosk": self._is_kiosk,
                "monitor": self._active_monitor.display_label if self._active_monitor else "windowed",
                "monitor_size": (
                    f"{self._active_monitor.width}x{self._active_monitor.height}"
                    if self._active_monitor
                    else None
                ),
                "window_size": f"{w}x{h}",
                "min_size": f"{mw}x{mh}",
                "fits_monitor": (
                    bool(self._active_monitor)
                    and w <= self._active_monitor.width
                    and h <= self._active_monitor.height
                    and mw <= self._active_monitor.width
                    and mh <= self._active_monitor.height
                ),
                "scale": round(self._scale, 2),
                "page": self._page_ids[self._page_index],
                "paused": self._paused,
                "theme": "night" if self._night else "day",
                "ai_provider": str(self._cfg.get("ai", {}).get("provider") or "auto"),
                "ai_active_mode": self._ai._active_mode,
                "hidden_from_taskbar": bool(self._should_hide_from_taskbar() and get_gtk_window_xid(self)),
                "uptime_sec": round(time.time() - self._start_ts, 1),
            }
        return {"ok": False, "error": f"unknown command: {cmd}"}

    def _on_close_request(self, *_args: Any) -> bool:
        self._cancel_rotation()
        self._heartbeat.cancel()
        self._page_indicator.cancel()
        for widget in self._widgets:
            widget.cleanup()
        if self._reposition_timer_id is not None:
            GLib.source_remove(self._reposition_timer_id)
            self._reposition_timer_id = None
        self._hub.stop()
        self._ipc.stop()
        return False


def run_hud(*, force_windowed: bool = False, monitor_override: str | None = None) -> int:
    app = Gtk.Application(application_id=APP_ID_HUD, flags=Gio.ApplicationFlags.FLAGS_NONE)
    win_ref: list[HudWindow] = []

    def on_activate(application: Gtk.Application) -> None:
        if win_ref:
            win_ref[0].present()
            return
        win = HudWindow(
            application,
            force_windowed=force_windowed,
            monitor_override=monitor_override,
        )
        win_ref.append(win)
        win.present()

    app.connect("activate", on_activate)
    return app.run(None)
