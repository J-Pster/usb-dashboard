"""Retro-modern GTK 4 widgets faithful to DESIGN.md, calibrated for a 70x50mm desk display."""

from __future__ import annotations

import math
import time
from datetime import datetime
from typing import Any, Callable

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import GLib, Gtk, Pango

from usb_dashboard.i18n import DEFAULT_LANGUAGE, normalize_lang, t
from usb_dashboard.ui.icons import load_widget_texture
from usb_dashboard.ui.motion import AnimatedValue, ease_out_cubic

NA = "--"

ACCENT_HEX: dict[str, str] = {
    "cpu": "#e8a33d",
    "memory": "#2f74ad",
    "gpu": "#e8593f",
    "temp": "#c45a8a",
    "claude": "#6f5b9e",
    "antigravity": "#2b7cd3",
    "ai": "#4665b8",
    "linear": "#2f9e8f",
    "wakatime": "#3f7f5f",
    "sentry": "#8a4a9e",
    "warn": "#e8a33d",
    "critical": "#d64545",
}


def hex_to_rgb(hex_color: str) -> tuple[float, float, float]:
    h = hex_color.lstrip("#")
    return tuple(int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]


def format_percent(value: Any) -> str:
    if isinstance(value, (int, float)) and math.isfinite(value):
        return str(round(value))
    return NA


def format_gb(num_bytes: Any, decimals: int = 1) -> str:
    if isinstance(num_bytes, (int, float)) and math.isfinite(num_bytes):
        return f"{num_bytes / (1024 ** 3):.{decimals}f}"
    return NA


def format_count(value: Any) -> str:
    if isinstance(value, (int, float)) and math.isfinite(value):
        return f"{int(round(value)):,}".replace(",", ".")
    return NA


def level_for(percent: Any, warn_at: float = 75.0, critical_at: float = 90.0) -> str:
    if not isinstance(percent, (int, float)) or not math.isfinite(percent):
        return "ok"
    if percent >= critical_at:
        return "critical"
    if percent >= warn_at:
        return "warn"
    return "ok"


def parse_iso_datetime(iso: Any) -> datetime | None:
    if not isinstance(iso, str) or not iso.strip():
        return None
    try:
        cleaned = iso.strip()
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        return datetime.fromisoformat(cleaned).astimezone()
    except ValueError:
        return None


def format_clock_time(iso: Any) -> str:
    dt = parse_iso_datetime(iso)
    return dt.strftime("%H:%M") if dt else NA


def format_countdown(iso: Any, lang: str = DEFAULT_LANGUAGE) -> str:
    dt = parse_iso_datetime(iso)
    if dt is None:
        return NA
    secs = int((dt.timestamp() - time.time()))
    if secs <= 0:
        return t("hud.ai.now", lang)
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days > 0:
        return f"{days}d {hours}h"
    if hours > 0:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def format_hours(hours: Any) -> str:
    if not isinstance(hours, (int, float)) or not math.isfinite(hours):
        return NA
    total_minutes = round(hours * 60)
    h, m = divmod(total_minutes, 60)
    return f"{h}h {m}m" if h > 0 else f"{m}m"


def _rounded_rect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class TopbarHeartbeat(Gtk.DrawingArea):
    """Crisp retro hardware LED indicator that pulses cleanly when live telemetry arrives."""

    def __init__(self) -> None:
        super().__init__()
        self._night = False
        self._scale = 1.0
        self._pulse_progress = 1.0
        self._pulse_start = 0.0
        self._timer_id: int | None = None
        self.set_content_width(18)
        self.set_content_height(18)
        self.set_valign(Gtk.Align.CENTER)
        self.set_draw_func(self._on_draw)

    def set_theme(self, night: bool, scale: float) -> None:
        self._night = night
        self._scale = scale
        sz = max(14, round(18 * scale))
        self.set_content_width(sz)
        self.set_content_height(sz)
        self.queue_draw()

    def pulse(self) -> None:
        self._pulse_start = time.monotonic()
        self._pulse_progress = 0.0
        if self._timer_id is None:
            self._timer_id = GLib.timeout_add(16, self._tick)
        self.queue_draw()

    def _tick(self) -> bool:
        elapsed = time.monotonic() - self._pulse_start
        p = elapsed / 0.34
        if p >= 1.0:
            self._pulse_progress = 1.0
            self._timer_id = None
            self.queue_draw()
            return False
        self._pulse_progress = p
        self.queue_draw()
        return True

    def cancel(self) -> None:
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, width: int, height: int) -> None:
        cx = width / 2.0
        cy = height / 2.0
        base_r = max(4.0, min(width, height) * 0.34)
        ink_rgb = hex_to_rgb("#dfd6c0") if self._night else hex_to_rgb("#1c1a17")
        red_rgb = hex_to_rgb("#d64545")

        # Subtle crisp outer ring during live data pulse
        if self._pulse_progress < 1.0:
            eased = ease_out_cubic(self._pulse_progress)
            ring_r = base_r + (min(width, height) * 0.16) * eased
            alpha = (1.0 - eased) * 0.55
            cr.set_source_rgba(red_rgb[0], red_rgb[1], red_rgb[2], alpha)
            cr.set_line_width(max(1.2, 1.8 * self._scale))
            cr.arc(cx, cy, ring_r, 0, 2 * math.pi)
            cr.stroke()

        # Solid retro LED body
        cr.arc(cx, cy, base_r, 0, 2 * math.pi)
        cr.set_source_rgb(*red_rgb)
        cr.fill_preserve()
        cr.set_source_rgb(*ink_rgb)
        cr.set_line_width(max(1.5, 2.0 * self._scale))
        cr.stroke()

        # Crisp 1-bit style specular highlight square (top-left)
        spec = max(1.6, base_r * 0.38)
        cr.set_source_rgba(1.0, 0.98, 0.94, 0.85)
        cr.rectangle(cx - base_r * 0.45, cy - base_r * 0.45, spec, spec)
        cr.fill()


class PageIndicatorBar(Gtk.DrawingArea):
    """
    Animated Macintosh-style page indicator with an expanding active pill that
    shows live page-rotation progress and supports direct click navigation.
    """

    def __init__(self, on_select: Callable[[int], None]) -> None:
        super().__init__()
        self._on_select = on_select
        self._count = 0
        self._active = 0
        self._paused = False
        self._night = False
        self._scale = 1.0
        self._progress = 0.0
        self._pill_pos = 0.0
        self._pill_anim = AnimatedValue(0.0, duration_ms=220.0, easing=ease_out_cubic, on_update=self._on_anim_step)
        self._item_rects: list[tuple[float, float, float, float]] = []

        self.set_valign(Gtk.Align.CENTER)
        self.set_draw_func(self._on_draw)

        click = Gtk.GestureClick.new()
        click.connect("pressed", self._on_clicked)
        self.add_controller(click)

    def _on_anim_step(self, val: float) -> None:
        self._pill_pos = val
        self.queue_draw()

    def set_theme(self, night: bool, scale: float) -> None:
        self._night = night
        self._scale = scale
        self._update_size()
        self.queue_draw()

    def set_state(self, count: int, active: int, *, paused: bool = False) -> None:
        self._count = max(0, count)
        self._active = max(0, min(active, max(0, count - 1)))
        self._paused = paused
        self._pill_anim.animate_to(float(self._active))
        self._update_size()
        self.set_visible(self._count > 1)
        self.queue_draw()

    def set_progress(self, progress: float) -> None:
        clamped = max(0.0, min(1.0, progress))
        if abs(clamped - self._progress) >= 0.008:
            self._progress = clamped
            self.queue_draw()

    def set_paused(self, paused: bool) -> None:
        if self._paused != paused:
            self._paused = paused
            self.queue_draw()

    def cancel(self) -> None:
        self._pill_anim.cancel()

    def _metrics(self) -> tuple[float, float, float, float]:
        s = self._scale
        dot_d = max(7.0, round(10.0 * s))
        pill_w = max(24.0, round(38.0 * s))
        gap = max(5.0, round(8.0 * s))
        border = max(1.5, round(2.0 * s))
        return dot_d, pill_w, gap, border

    def _update_size(self) -> None:
        if self._count <= 1:
            self.set_content_width(1)
            self.set_content_height(1)
            return
        dot_d, pill_w, gap, _ = self._metrics()
        total_w = int(math.ceil(pill_w + (self._count - 1) * dot_d + (self._count - 1) * gap + 8))
        total_h = int(math.ceil(dot_d + 8))
        self.set_content_width(total_w)
        self.set_content_height(total_h)

    def _on_clicked(self, _gesture: Gtk.GestureClick, _n_press: int, x: float, _y: float) -> None:
        for idx, (rx, _ry, rw, _rh) in enumerate(self._item_rects):
            if rx - 4 <= x <= rx + rw + 4:
                self._on_select(idx)
                return

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, width: int, height: int) -> None:
        if self._count <= 1:
            return
        dot_d, pill_w, gap, border = self._metrics()
        ink_rgb = hex_to_rgb("#f0e8d5") if self._night else hex_to_rgb("#1c1a17")
        paper_rgb = hex_to_rgb("#211f19") if self._night else hex_to_rgb("#fffaf0")
        track_rgb = hex_to_rgb("#363228") if self._night else hex_to_rgb("#e8dec6")

        # Smoothly distribute width between active pill and inactive dots
        widths: list[float] = []
        for idx in range(self._count):
            dist = abs(idx - self._pill_pos)
            weight = max(0.0, 1.0 - dist)
            widths.append(dot_d + (pill_w - dot_d) * weight)

        total_w = sum(widths) + gap * (self._count - 1)
        x = (width - total_w) / 2.0
        y = (height - dot_d) / 2.0
        r = dot_d / 2.0

        self._item_rects = []
        for idx, w in enumerate(widths):
            self._item_rects.append((x, y, w, dot_d))
            is_active = idx == self._active

            _rounded_rect(cr, x, y, w, dot_d, r)
            if is_active:
                cr.set_source_rgb(*track_rgb)
                cr.fill_preserve()

                # Fill progress inside the active pill
                cr.save()
                cr.clip()
                fill_frac = 1.0 if self._paused else max(0.08, self._progress)
                cr.set_source_rgb(*ink_rgb)
                cr.rectangle(x, y, w * fill_frac, dot_d)
                cr.fill()
                cr.restore()

                _rounded_rect(cr, x, y, w, dot_d, r)
                cr.set_source_rgb(*ink_rgb)
                cr.set_line_width(border)
                cr.stroke()
            else:
                cr.set_source_rgb(*paper_rgb)
                cr.fill_preserve()
                cr.set_source_rgb(*ink_rgb)
                cr.set_line_width(border)
                cr.stroke()

            x += w + gap


class TitlebarPinstripes(Gtk.DrawingArea):
    """Authentic Macintosh System 6/7 horizontal pinstripes inside each card's titlebar."""

    def __init__(self, *, dark_ink: bool = False) -> None:
        super().__init__()
        self._scale = 1.0
        self._dark_ink = dark_ink
        self.set_hexpand(True)
        self.set_valign(Gtk.Align.FILL)
        self.set_content_width(12)
        self.set_draw_func(self._on_draw)

    def set_scale(self, scale: float) -> None:
        self._scale = scale
        self.queue_draw()

    def set_dark_ink(self, dark_ink: bool) -> None:
        if self._dark_ink != dark_ink:
            self._dark_ink = dark_ink
            self.queue_draw()

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, width: int, height: int) -> None:
        if width < 22 or height < 14:
            return
        pad_x = max(4.0, 6.0 * self._scale)
        line_w = width - pad_x * 2.0
        if line_w <= 6.0:
            return
        line_h = max(1.2, 1.5 * self._scale)
        spacing = max(3.0, 4.2 * self._scale)
        count = 3
        total_h = count * line_h + (count - 1) * (spacing - line_h)
        y0 = (height - total_h) / 2.0

        if self._dark_ink:
            cr.set_source_rgba(0.11, 0.10, 0.09, 0.24)
        else:
            cr.set_source_rgba(1.0, 0.98, 0.94, 0.30)
        for i in range(count):
            y = round(y0 + i * spacing) + 0.5
            cr.rectangle(pad_x, y, line_w, line_h)
        cr.fill()


class SegmentedBar(Gtk.DrawingArea):
    """
    Retro VU-meter progress bar rendered via Cairo with:
    - Discrete LED cells + recessed empty slots (full 0-100% scale always readable)
    - Smooth ease-out interpolation via AnimatedValue
    - Optional hi-fi VU peak-hold indicator that holds and gently decays
    """

    def __init__(self, accent_key: str, *, peak_hold: bool = False) -> None:
        super().__init__()
        self._accent_key = accent_key
        self._peak_hold_enabled = peak_hold
        self._level = "ok"
        self._night = False
        self._scale = 1.0
        self._display_pct = 0.0
        self._peak_pct = 0.0
        self._peak_ts = 0.0
        self._peak_timer_id: int | None = None

        self._anim = AnimatedValue(
            0.0,
            duration_ms=260.0,
            easing=ease_out_cubic,
            on_update=self._on_anim_update,
            epsilon=0.1,
        )

        self.set_hexpand(True)
        self.set_content_height(20)
        self.set_draw_func(self._on_draw)

    def _on_anim_update(self, value: float) -> None:
        self._display_pct = value
        if self._peak_hold_enabled and value >= self._peak_pct:
            self._peak_pct = value
            self._peak_ts = time.monotonic()
        self.queue_draw()

    def set_scale(self, scale: float) -> None:
        self._scale = scale
        self.set_content_height(max(12, round(20 * scale)))
        self.queue_draw()

    def set_accent(self, accent_key: str) -> None:
        if self._accent_key != accent_key:
            self._accent_key = accent_key
            self.queue_draw()

    def set_night(self, night: bool) -> None:
        if self._night != night:
            self._night = night
            self.queue_draw()

    def set_level(self, level: str) -> None:
        norm = level if level in ("warn", "critical") else "ok"
        if self._level != norm:
            self._level = norm
            self.queue_draw()

    def set_percent(self, percent: Any) -> None:
        if isinstance(percent, (int, float)) and math.isfinite(percent):
            target = max(0.0, min(100.0, float(percent)))
        else:
            target = 0.0

        now = time.monotonic()
        if self._peak_hold_enabled:
            if target >= self._peak_pct:
                self._peak_pct = target
                self._peak_ts = now
            elif self._peak_pct > target + 1.5 and self._peak_timer_id is None:
                self._peak_timer_id = GLib.timeout_add(33, self._step_peak_decay)

        self._anim.animate_to(target)

    def _step_peak_decay(self) -> bool:
        now = time.monotonic()
        if self._peak_pct <= self._display_pct + 0.8:
            self._peak_pct = self._display_pct
            self._peak_timer_id = None
            self.queue_draw()
            return False
        if now - self._peak_ts > 1.35:
            self._peak_pct = max(self._display_pct, self._peak_pct - 0.9)
            self.queue_draw()
        return True

    def cancel(self) -> None:
        self._anim.cancel()
        if self._peak_timer_id is not None:
            GLib.source_remove(self._peak_timer_id)
            self._peak_timer_id = None

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, width: int, height: int) -> None:
        if width <= 6 or height <= 6:
            return
        border = max(1.8, round(2.2 * self._scale, 1))
        radius = max(4.0, round(6.0 * self._scale, 1))
        track_rgb = hex_to_rgb("#161511") if self._night else hex_to_rgb("#f6efdd")
        ink_rgb = hex_to_rgb("#dfd6c0") if self._night else hex_to_rgb("#1c1a17")

        # Track fill
        _rounded_rect(cr, border / 2, border / 2, width - border, height - border, radius)
        cr.set_source_rgb(*track_rgb)
        cr.fill_preserve()

        # Inner cell geometry
        cr.save()
        cr.clip()

        inner_pad = border + max(1.5, 2.0 * self._scale)
        inner_x = inner_pad
        inner_y = inner_pad
        inner_w = max(1.0, width - inner_pad * 2.0)
        inner_h = max(2.0, height - inner_pad * 2.0)

        gap = max(1.5, round(2.2 * self._scale, 1))
        target_pitch = max(7.0, round(11.0 * self._scale))
        n_cells = max(6, int(round((inner_w + gap) / target_pitch)))
        cell_w = (inner_w - gap * (n_cells - 1)) / n_cells
        cell_r = max(1.0, min(2.0, cell_w * 0.2))

        color_key = self._level if self._level in ("warn", "critical") else self._accent_key
        ar, ag, ab = hex_to_rgb(ACCENT_HEX.get(color_key, "#6f5b9e"))
        slot_rgba = (0.94, 0.91, 0.84, 0.11) if self._night else (0.11, 0.10, 0.09, 0.09)

        exact_filled = (self._display_pct / 100.0) * n_cells
        peak_cell = int(min(n_cells - 1, math.floor((self._peak_pct / 100.0) * n_cells)))

        for i in range(n_cells):
            cx = inner_x + i * (cell_w + gap)
            fill_amt = max(0.0, min(1.0, exact_filled - i))

            # Draw recessed empty cell slot
            _rounded_rect(cr, cx, inner_y, cell_w, inner_h, cell_r)
            cr.set_source_rgba(*slot_rgba)
            cr.fill()

            if fill_amt > 0.04:
                fw = cell_w * fill_amt
                _rounded_rect(cr, cx, inner_y, fw, inner_h, cell_r)
                cr.set_source_rgb(ar, ag, ab)
                cr.fill()

                # Crisp 1.5px flat retro top bevel highlight (zero blur)
                bevel_h = max(1.0, min(2.0, inner_h * 0.22))
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.26)
                cr.rectangle(cx, inner_y, fw, bevel_h)
                cr.fill()

        # Peak-hold marker tick (only when meaningfully ahead of current fill)
        if (
            self._peak_hold_enabled
            and self._peak_pct > self._display_pct + 2.5
            and self._peak_pct > 2.0
            and 0 <= peak_cell < n_cells
        ):
            px = inner_x + peak_cell * (cell_w + gap)
            _rounded_rect(cr, px, inner_y, cell_w, inner_h, cell_r)
            cr.set_source_rgba(ar, ag, ab, 0.42)
            cr.fill()
            cr.set_source_rgb(*ink_rgb)
            cr.rectangle(px + cell_w - max(1.8, 2.0 * self._scale), inner_y, max(1.8, 2.0 * self._scale), inner_h)
            cr.fill()

        cr.restore()

        # Crisp ink border on top
        _rounded_rect(cr, border / 2, border / 2, width - border, height - border, radius)
        cr.set_source_rgb(*ink_rgb)
        cr.set_line_width(border)
        cr.stroke()


class ThermalGaugeBar(Gtk.DrawingArea):
    """Compact horizontal segmented thermal bar (25C -> 100C) inside temperature tiles."""

    def __init__(self) -> None:
        super().__init__()
        self._night = False
        self._scale = 1.0
        self._temp_c: float | None = None
        self._display_frac = 0.0
        self._level = "ok"
        self._anim = AnimatedValue(0.0, duration_ms=260.0, easing=ease_out_cubic, on_update=self._on_anim_step)
        self.set_hexpand(True)
        self.set_content_height(10)
        self.set_draw_func(self._on_draw)

    def _on_anim_step(self, val: float) -> None:
        self._display_frac = val
        self.queue_draw()

    def set_theme(self, night: bool, scale: float) -> None:
        self._night = night
        self._scale = scale
        self.set_content_height(max(7, round(10 * scale)))
        self.queue_draw()

    def set_temp(self, temp_c: float | None, warn_at: float = 80.0, critical_at: float = 95.0) -> None:
        self._temp_c = temp_c
        if temp_c is None or not math.isfinite(temp_c):
            self._level = "ok"
            self._anim.animate_to(0.0)
            return
        self._level = level_for(temp_c, warn_at, critical_at)
        frac = max(0.0, min(1.0, (temp_c - 25.0) / 75.0))
        self._anim.animate_to(frac)

    def cancel(self) -> None:
        self._anim.cancel()

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, width: int, height: int) -> None:
        if width <= 8 or height <= 4:
            return
        n_cells = 10
        gap = max(2.0, round(2.5 * self._scale, 1))
        cell_w = (width - gap * (n_cells - 1)) / n_cells
        r = max(1.5, 2.0 * self._scale)

        color_key = self._level if self._level in ("warn", "critical") else "temp"
        ar, ag, ab = hex_to_rgb(ACCENT_HEX[color_key])
        slot_rgba = (0.94, 0.91, 0.84, 0.14) if self._night else (0.11, 0.10, 0.09, 0.12)
        filled_exact = self._display_frac * n_cells

        for i in range(n_cells):
            cx = i * (cell_w + gap)
            _rounded_rect(cr, cx, 0.0, cell_w, float(height), r)
            if i + 0.35 < filled_exact:
                cr.set_source_rgb(ar, ag, ab)
            else:
                cr.set_source_rgba(*slot_rgba)
            cr.fill()


class ProportionalFillBg(Gtk.DrawingArea):
    """Subtle flat proportional bar rendered behind WakaTime project rows."""

    def __init__(self, percent: float, night: bool = False) -> None:
        super().__init__()
        self._pct = max(0.0, min(100.0, percent))
        self._night = night
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_draw_func(self._on_draw)

    def set_night(self, night: bool) -> None:
        if self._night != night:
            self._night = night
            self.queue_draw()

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, width: int, height: int) -> None:
        if width <= 4 or height <= 4 or self._pct <= 0.5:
            return
        fill_w = max(8.0, width * (self._pct / 100.0))
        if self._night:
            cr.set_source_rgba(0.49, 0.80, 0.64, 0.24)
        else:
            cr.set_source_rgba(0.25, 0.50, 0.37, 0.22)
        _rounded_rect(cr, 0.0, 0.0, fill_w, float(height), 6.0)
        cr.fill()

        # Crisp 3px bottom accent strip so even 3-9% projects read unmistakably at 60cm
        strip_h = 3.5
        if self._night:
            cr.set_source_rgb(0.49, 0.80, 0.64)
        else:
            cr.set_source_rgb(0.25, 0.50, 0.37)
        cr.rectangle(0.0, height - strip_h, fill_w, strip_h)
        cr.fill()


class RetroCard(Gtk.Box):
    """Mini retro Macintosh System 6/7 window frame shared by every HUD widget."""

    def __init__(self, widget_id: str, title: str, accent_class: str) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.widget_id = widget_id
        self._accent_class = accent_class
        self._last_level = "ok"
        self.add_css_class("retro-card")
        self.add_css_class(f"accent-{accent_class}")
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_overflow(Gtk.Overflow.HIDDEN)

        self.head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.head.add_css_class("retro-card-head")
        self.head.set_hexpand(True)

        texture = load_widget_texture(widget_id, px=48)
        self._icon_pic = Gtk.Image.new_from_paintable(texture) if texture else None
        if self._icon_pic is not None:
            self._icon_pic.set_pixel_size(19)
            self._icon_pic.set_halign(Gtk.Align.CENTER)
            self._icon_pic.set_valign(Gtk.Align.CENTER)
            icon_badge = Gtk.Box()
            icon_badge.add_css_class("retro-card-icon-badge")
            icon_badge.set_valign(Gtk.Align.CENTER)
            icon_badge.append(self._icon_pic)
            self.head.append(icon_badge)

        self._title_lbl = Gtk.Label(label=title)
        self._title_lbl.add_css_class("retro-card-title")
        self._title_lbl.set_xalign(0.0)
        self.head.append(self._title_lbl)

        self._pinstripes = TitlebarPinstripes(dark_ink=(accent_class == "cpu"))
        self.head.append(self._pinstripes)

        self._note_lbl = Gtk.Label(label="")
        self._note_lbl.add_css_class("retro-card-note")
        self._note_lbl.set_halign(Gtk.Align.END)
        self._note_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self._note_lbl.set_visible(False)
        self.head.append(self._note_lbl)

        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.body.add_css_class("retro-card-body")
        self.body.set_hexpand(True)
        self.body.set_vexpand(True)

        self.append(self.head)
        self.append(self.body)

    def set_scale(self, scale: float) -> None:
        if self._icon_pic is not None:
            sz = max(14, round(19 * scale))
            self._icon_pic.set_pixel_size(sz)
        self._pinstripes.set_scale(scale)

    def set_identity(self, widget_id: str, title: str, accent_class: str) -> None:
        if self.widget_id != widget_id:
            self.widget_id = widget_id
            if self._icon_pic is not None:
                texture = load_widget_texture(widget_id, px=48)
                if texture is not None:
                    self._icon_pic.set_from_paintable(texture)
        if self._title_lbl.get_text() != title:
            self._title_lbl.set_text(title)
        if self._accent_class != accent_class:
            self.remove_css_class(f"accent-{self._accent_class}")
            self._accent_class = accent_class
            self.add_css_class(f"accent-{accent_class}")

    def set_note(self, text: str) -> None:
        cleaned = (text or "").strip()
        self._note_lbl.set_text(cleaned)
        self._note_lbl.set_visible(bool(cleaned))

    def set_stale(self, stale: bool) -> None:
        if stale:
            self.add_css_class("is-stale")
        else:
            self.remove_css_class("is-stale")

    def set_level(self, level: str) -> None:
        norm = level if level in ("warn", "critical") else "ok"
        if norm == "critical" and self._last_level != "critical":
            self._pulse_critical()
        self._last_level = norm
        self.remove_css_class("is-warn")
        self.remove_css_class("is-critical")
        if norm != "ok":
            self.add_css_class(f"is-{norm}")
        use_dark = (norm == "warn") or (norm == "ok" and self._accent_class == "cpu")
        self._pinstripes.set_dark_ink(use_dark)

    def _pulse_critical(self) -> None:
        steps = [True, False, True, False]

        def run_step(idx: int) -> bool:
            if idx >= len(steps):
                return False
            if steps[idx]:
                self.head.add_css_class("is-pulse")
            else:
                self.head.remove_css_class("is-pulse")
            GLib.timeout_add(190, run_step, idx + 1)
            return False

        run_step(0)


class _SplitMetricWidget:
    """Shared split layout (animated big value left, SegmentedBar + footer right) for CPU/RAM/GPU."""

    def __init__(self, widget_id: str, title: str, accent_key: str, unit: str = "%") -> None:
        self.card = RetroCard(widget_id, title, accent_key)
        self.card.body.set_valign(Gtk.Align.FILL)

        self._row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        self._row.set_hexpand(True)
        self._row.set_vexpand(True)
        self._row.set_valign(Gtk.Align.CENTER)

        self._left = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=3)
        self._left.set_valign(Gtk.Align.CENTER)
        self.num_lbl = Gtk.Label(label=NA)
        self.num_lbl.add_css_class("bigvalue-number")
        self.num_lbl.set_valign(Gtk.Align.END)
        self.num_lbl.set_xalign(1.0)
        self._left.append(self.num_lbl)

        unit_lbl = Gtk.Label(label=unit)
        unit_lbl.add_css_class("bigvalue-unit")
        unit_lbl.set_valign(Gtk.Align.END)
        self._left.append(unit_lbl)

        self._right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._right.set_hexpand(True)
        self._right.set_valign(Gtk.Align.CENTER)

        self.bar = SegmentedBar(accent_key, peak_hold=True)
        self.footer = Gtk.Label(label=NA)
        self.footer.add_css_class("widget-footer")
        self.footer.set_xalign(0.0)
        self.footer.set_ellipsize(Pango.EllipsizeMode.END)
        self.footer.set_max_width_chars(24)
        self.footer.set_width_chars(1)

        self._right.append(self.bar)
        self._right.append(self.footer)

        self._row.append(self._left)
        self._row.append(self._right)
        self.card.body.append(self._row)

        self._num_anim = AnimatedValue(
            0.0,
            duration_ms=220.0,
            easing=ease_out_cubic,
            on_update=lambda v: self.num_lbl.set_text(str(round(v))),
            epsilon=0.25,
        )

    def _set_animated_percent(self, pct: Any) -> None:
        if isinstance(pct, (int, float)) and math.isfinite(pct):
            self._num_anim.animate_to(float(pct))
        else:
            self._num_anim.cancel()
            self.num_lbl.set_text(NA)

    def set_theme(self, night: bool, scale: float) -> None:
        self.card.set_scale(scale)
        self.bar.set_night(night)
        self.bar.set_scale(scale)
        self._row.set_spacing(max(8, round(14 * scale)))
        self._right.set_spacing(max(5, round(8 * scale)))
        # Reserve stable width for 2-3 digits so bar never shifts horizontally
        self.num_lbl.set_size_request(max(54, round(88 * scale)), -1)

    def set_language(self, lang: str) -> None:
        self._lang = normalize_lang(lang)

    def cleanup(self) -> None:
        self._num_anim.cancel()
        self.bar.cancel()


class CpuWidget(_SplitMetricWidget):
    source = "hardware"
    stale_after_sec = 15.0

    def __init__(self) -> None:
        super().__init__("cpu", "CPU", "cpu", "%")

    def update(self, data: dict[str, Any], cfg: dict[str, Any]) -> None:
        cpu = data.get("cpu") or {}
        hw = cfg.get("hardware", {})
        pct = cpu.get("percent")
        self._set_animated_percent(pct)
        self.bar.set_percent(pct)
        lvl = level_for(pct, hw.get("cpu_warn", 75), hw.get("cpu_critical", 90))
        self.card.set_level(lvl)
        self.bar.set_level(lvl)

        cores = cpu.get("cores")
        parts = [f"{cores} threads" if isinstance(cores, int) else NA]
        temp = cpu.get("temperature")
        if isinstance(temp, (int, float)) and math.isfinite(temp):
            parts.append(f"{round(temp)}°C")
        self.footer.set_text(" · ".join(parts))


class MemoryWidget(_SplitMetricWidget):
    source = "hardware"
    stale_after_sec = 15.0

    def __init__(self) -> None:
        super().__init__("memory", "RAM", "memory", "%")

    def update(self, data: dict[str, Any], cfg: dict[str, Any]) -> None:
        mem = data.get("memory") or {}
        hw = cfg.get("hardware", {})
        pct = mem.get("percent")
        self._set_animated_percent(pct)
        self.bar.set_percent(pct)
        lvl = level_for(pct, hw.get("ram_warn", 80), hw.get("ram_critical", 92))
        self.card.set_level(lvl)
        self.bar.set_level(lvl)
        self.footer.set_text(f"{format_gb(mem.get('usedBytes'))} / {format_gb(mem.get('totalBytes'))} GB")


class GpuWidget(_SplitMetricWidget):
    source = "hardware"
    stale_after_sec = 15.0

    def __init__(self) -> None:
        super().__init__("gpu", "GPU", "gpu", "%")

    def update(self, data: dict[str, Any], cfg: dict[str, Any]) -> None:
        lang = normalize_lang(cfg.get("ui", {}).get("language"))
        gpu = data.get("gpu") or {}
        if not gpu.get("available"):
            self._set_animated_percent(None)
            self.bar.set_percent(0)
            self.footer.set_text(t("hud.unavailable", lang))
            self.card.set_note(str(gpu.get("reason") or ""))
            self.card.set_level("ok")
            self.bar.set_level("ok")
            return

        hw = cfg.get("hardware", {})
        pct = gpu.get("percent")
        self.card.set_note("")
        self._set_animated_percent(pct)
        self.bar.set_percent(pct)
        lvl = level_for(pct, hw.get("gpu_warn", 75), hw.get("gpu_critical", 90))
        self.card.set_level(lvl)
        self.bar.set_level(lvl)

        # Compact single-line formatting so 70x50mm never wraps "°C" onto a second line
        parts = [f"VRAM {format_gb(gpu.get('memUsedBytes'))}/{format_gb(gpu.get('memTotalBytes'))} GB"]
        temp = gpu.get("temperature")
        if isinstance(temp, (int, float)) and math.isfinite(temp):
            parts.append(f"{round(temp)}°C")
        self.footer.set_text(" · ".join(parts))


class TemperaturesWidget:
    source = "hardware"
    stale_after_sec = 20.0

    def __init__(self) -> None:
        self._lang = DEFAULT_LANGUAGE
        self.card = RetroCard("temperatures", t("hud.temp.title", self._lang), "temp")

        self._row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._row.set_homogeneous(True)
        self._row.set_hexpand(True)
        self._row.set_vexpand(True)
        self._row.set_valign(Gtk.Align.FILL)

        self._avg_val, self._avg_lbl, self._avg_bar, avg_box = self._make_stat(t("hud.temp.current", self._lang))
        self._max_val, self._max_lbl, self._max_bar, max_box = self._make_stat(t("hud.temp.peak", self._lang))
        self._row.append(avg_box)
        self._row.append(max_box)
        self.card.body.append(self._row)

        self._avg_anim = AnimatedValue(
            0.0,
            duration_ms=240.0,
            easing=ease_out_cubic,
            on_update=lambda v: self._avg_val.set_text(f"{round(v)}°C"),
            epsilon=0.25,
        )
        self._max_anim = AnimatedValue(
            0.0,
            duration_ms=240.0,
            easing=ease_out_cubic,
            on_update=lambda v: self._max_val.set_text(f"{round(v)}°C"),
            epsilon=0.25,
        )

    @staticmethod
    def _make_stat(label: str) -> tuple[Gtk.Label, Gtk.Label, ThermalGaugeBar, Gtk.Box]:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.add_css_class("stat-box")
        box.set_valign(Gtk.Align.CENTER)
        val = Gtk.Label(label=NA)
        val.add_css_class("temp-stat-value")
        lbl = Gtk.Label(label=label)
        lbl.add_css_class("stat-label")
        bar = ThermalGaugeBar()
        box.append(val)
        box.append(lbl)
        box.append(bar)
        return val, lbl, bar, box

    def set_language(self, lang: str) -> None:
        self._lang = normalize_lang(lang)
        self.card.set_identity("temperatures", t("hud.temp.title", self._lang), "temp")
        self._avg_lbl.set_text(t("hud.temp.current", self._lang))
        self._max_lbl.set_text(t("hud.temp.peak", self._lang))

    def set_theme(self, night: bool, scale: float) -> None:
        self.card.set_scale(scale)
        self._row.set_spacing(max(8, round(12 * scale)))
        self._avg_bar.set_theme(night, scale)
        self._max_bar.set_theme(night, scale)

    def cleanup(self) -> None:
        self._avg_anim.cancel()
        self._max_anim.cancel()
        self._avg_bar.cancel()
        self._max_bar.cancel()

    def update(self, data: dict[str, Any], cfg: dict[str, Any]) -> None:
        temp = data.get("temperature") or {}
        if not temp.get("available"):
            self._avg_anim.cancel()
            self._max_anim.cancel()
            self._avg_val.set_text(NA)
            self._max_val.set_text(NA)
            self._avg_bar.set_temp(None)
            self._max_bar.set_temp(None)
            self.card.set_note(str(temp.get("reason") or ""))
            self.card.set_level("ok")
            return

        hw = cfg.get("hardware", {})
        warn_at = float(hw.get("temp_warn", 80))
        crit_at = float(hw.get("temp_critical", 95))
        avg = temp.get("average")
        peak = temp.get("max")
        count = temp.get("sensorCount")
        lang = normalize_lang(cfg.get("ui", {}).get("language", self._lang))
        self.card.set_note(t("hud.temp.sensors", lang, n=count) if isinstance(count, int) and count > 0 else "")

        if isinstance(avg, (int, float)) and math.isfinite(avg):
            self._avg_anim.animate_to(float(avg))
            self._avg_bar.set_temp(float(avg), warn_at, crit_at)
        else:
            self._avg_val.set_text(NA)
            self._avg_bar.set_temp(None)

        if isinstance(peak, (int, float)) and math.isfinite(peak):
            self._max_anim.animate_to(float(peak))
            self._max_bar.set_temp(float(peak), warn_at, crit_at)
        else:
            self._max_val.set_text(NA)
            self._max_bar.set_temp(None)

        self.card.set_level(level_for(peak, warn_at, crit_at))


class AiUsageWidget:
    """Unified AI quota widget supporting Claude, Antigravity, or side-by-side Dual mode."""

    source = "aiUsage"
    stale_after_sec = 240.0

    def __init__(self) -> None:
        self._lang = DEFAULT_LANGUAGE
        self.card = RetroCard("antigravity", "AI USAGE", "ai")
        self._last_data: dict[str, Any] | None = None
        self._active_mode: str = "antigravity"
        self._scale: float = 1.0
        self._night: bool = False

        self._view_stack = Gtk.Stack()
        self._view_stack.set_hexpand(True)
        self._view_stack.set_vexpand(True)
        self._view_stack.set_hhomogeneous(False)
        self._view_stack.set_vhomogeneous(False)
        self._view_stack.set_transition_type(Gtk.StackTransitionType.NONE)

        # ---- Single-provider view (Claude OR Antigravity) ----
        self._single_grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        self._single_grid.set_hexpand(True)
        self._single_grid.set_vexpand(True)
        self._single_grid.set_valign(Gtk.Align.CENTER)

        self._single_five = self._build_single_row(self._single_grid, 0, t("hud.ai.five_hours", self._lang))
        self._single_week = self._build_single_row(self._single_grid, 1, t("hud.ai.weekly", self._lang))
        self._view_stack.add_named(self._single_grid, "single")

        # ---- Dual side-by-side view (Claude + Antigravity) ----
        self._dual_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._dual_box.set_hexpand(True)
        self._dual_box.set_vexpand(True)
        self._dual_box.set_valign(Gtk.Align.CENTER)

        self._dual_claude = self._build_dual_column("CLAUDE", "claude")
        self._dual_divider = Gtk.Box()
        self._dual_divider.add_css_class("ai-dual-divider")
        self._dual_divider.set_vexpand(True)
        self._dual_agy = self._build_dual_column("ANTIGRAVITY", "antigravity")

        self._dual_box.append(self._dual_claude["box"])
        self._dual_box.append(self._dual_divider)
        self._dual_box.append(self._dual_agy["box"])
        self._view_stack.add_named(self._dual_box, "dual")

        self._view_stack.set_visible_child_name("single")
        self.card.body.append(self._view_stack)

    @staticmethod
    def _build_single_row(grid: Gtk.Grid, row_idx: int, label_text: str) -> dict[str, Any]:
        lbl = Gtk.Label(label=label_text)
        lbl.add_css_class("usage-label")
        lbl.set_xalign(0.0)

        val = Gtk.Label(label=f"{NA}%")
        val.add_css_class("usage-value")
        val.set_xalign(1.0)

        bar = SegmentedBar("claude")
        bar.set_hexpand(True)
        bar.set_valign(Gtk.Align.CENTER)

        reset = Gtk.Label(label=NA)
        reset.add_css_class("usage-reset")
        reset.set_xalign(1.0)
        reset.set_ellipsize(Pango.EllipsizeMode.END)
        reset.set_width_chars(1)

        anim = AnimatedValue(
            0.0,
            duration_ms=220.0,
            easing=ease_out_cubic,
            on_update=lambda v, w=val: w.set_text(f"{round(v)}%"),
            epsilon=0.25,
        )

        grid.attach(lbl, 0, row_idx, 1, 1)
        grid.attach(val, 1, row_idx, 1, 1)
        grid.attach(bar, 2, row_idx, 1, 1)
        grid.attach(reset, 3, row_idx, 1, 1)

        return {"lbl": lbl, "val": val, "bar": bar, "reset": reset, "resetsAt": None, "anim": anim}

    @staticmethod
    def _build_dual_column(title: str, accent_key: str) -> dict[str, Any]:
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        col.set_hexpand(True)
        col.set_vexpand(True)
        col.set_valign(Gtk.Align.CENTER)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        head.set_hexpand(True)
        head_lbl = Gtk.Label(label=title)
        head_lbl.add_css_class("ai-dual-head")
        head_lbl.set_xalign(0.0)

        sub_lbl = Gtk.Label(label="")
        sub_lbl.add_css_class("ai-dual-sub")
        sub_lbl.set_hexpand(True)
        sub_lbl.set_halign(Gtk.Align.END)
        sub_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        sub_lbl.set_width_chars(1)

        head.append(head_lbl)
        head.append(sub_lbl)
        col.append(head)

        grid = Gtk.Grid(column_spacing=6, row_spacing=4)
        grid.set_hexpand(True)

        rows: dict[str, dict[str, Any]] = {}
        for row_idx, (key, text) in enumerate((("five", "5H"), ("week", "SEM"))):
            lbl = Gtk.Label(label=text)
            lbl.add_css_class("ai-dual-label")
            lbl.set_xalign(0.0)

            val = Gtk.Label(label=f"{NA}%")
            val.add_css_class("ai-dual-value")
            val.set_xalign(1.0)

            bar = SegmentedBar(accent_key)
            bar.set_hexpand(True)
            bar.set_valign(Gtk.Align.CENTER)

            reset = Gtk.Label(label=NA)
            reset.add_css_class("ai-dual-reset")
            reset.set_xalign(1.0)
            reset.set_ellipsize(Pango.EllipsizeMode.END)
            reset.set_width_chars(1)

            anim = AnimatedValue(
                0.0,
                duration_ms=220.0,
                easing=ease_out_cubic,
                on_update=lambda v, w=val: w.set_text(f"{round(v)}%"),
                epsilon=0.25,
            )

            grid.attach(lbl, 0, row_idx, 1, 1)
            grid.attach(val, 1, row_idx, 1, 1)
            grid.attach(bar, 2, row_idx, 1, 1)
            grid.attach(reset, 3, row_idx, 1, 1)
            rows[key] = {"lbl": lbl, "val": val, "bar": bar, "reset": reset, "resetsAt": None, "anim": anim}

        col.append(grid)
        return {"box": col, "grid": grid, "sub": sub_lbl, "five": rows["five"], "week": rows["week"]}

    def set_theme(self, night: bool, scale: float) -> None:
        self._night = night
        self._scale = scale
        self.card.set_scale(scale)

        self._single_grid.set_column_spacing(max(8, round(12 * scale)))
        self._single_grid.set_row_spacing(max(5, round(8 * scale)))
        for row in (self._single_five, self._single_week):
            row["bar"].set_night(night)
            row["bar"].set_scale(scale)
            row["lbl"].set_size_request(max(68, round(98 * scale)), -1)
            row["val"].set_size_request(max(62, round(94 * scale)), -1)
            row["reset"].set_size_request(max(130, round(215 * scale)), -1)

        self._dual_box.set_spacing(max(8, round(12 * scale)))
        dual_bar_scale = max(0.65, scale * 0.8)
        for col in (self._dual_claude, self._dual_agy):
            col["box"].set_spacing(max(3, round(4 * scale)))
            col["grid"].set_column_spacing(max(4, round(6 * scale)))
            col["grid"].set_row_spacing(max(3, round(4 * scale)))
            for row in (col["five"], col["week"]):
                row["bar"].set_night(night)
                row["bar"].set_scale(dual_bar_scale)
                row["lbl"].set_size_request(max(30, round(42 * scale)), -1)
                row["val"].set_size_request(max(40, round(58 * scale)), -1)
                row["reset"].set_size_request(max(60, round(86 * scale)), -1)

    def cleanup(self) -> None:
        for row in (self._single_five, self._single_week):
            row["anim"].cancel()
            row["bar"].cancel()
        for col in (self._dual_claude, self._dual_agy):
            for row in (col["five"], col["week"]):
                row["anim"].cancel()
                row["bar"].cancel()

    def set_language(self, lang: str) -> None:
        self._lang = normalize_lang(lang)
        self._single_five["lbl"].set_text(t("hud.ai.five_hours", self._lang))
        self._single_week["lbl"].set_text(t("hud.ai.weekly", self._lang))
        for col in (self._dual_claude, self._dual_agy):
            col["five"]["lbl"].set_text(t("hud.ai.five_short", self._lang))
            col["week"]["lbl"].set_text(t("hud.ai.week_short", self._lang))
        if self._active_mode == "both":
            self.card.set_identity("aiDual", t("hud.ai.dual_title", self._lang), "ai")
        self.refresh_countdowns()

    def _format_reset(self, iso: Any) -> str:
        clock = format_clock_time(iso)
        if clock == NA:
            return NA
        return t("hud.ai.reset_full", self._lang, clock=clock, cd=format_countdown(iso, self._lang))

    def _format_reset_short(self, iso: Any) -> str:
        cd = format_countdown(iso, self._lang)
        if cd == NA:
            return NA
        now_word = t("hud.ai.now", self._lang)
        return now_word if cd == now_word else t("hud.ai.reset_short", self._lang, cd=cd)

    def _fetched_note(self, iso: Any) -> str:
        dt = parse_iso_datetime(iso)
        if dt is None:
            return ""
        mins = max(0, int((time.time() - dt.timestamp()) // 60))
        if mins < 1:
            return t("hud.ai.now", self._lang)
        if mins < 60:
            return t("hud.ai.ago_min", self._lang, n=mins)
        return t("hud.ai.ago_hr", self._lang, n=mins // 60)

    def _apply_row(
        self,
        row: dict[str, Any],
        win: dict[str, Any] | None,
        level: str,
        *,
        short_reset: bool = False,
        accent_key: str | None = None,
    ) -> None:
        if accent_key is not None:
            row["bar"].set_accent(accent_key)
        if not win:
            row["resetsAt"] = None
            row["anim"].cancel()
            row["val"].set_text(f"{NA}%")
            row["bar"].set_percent(0)
            row["bar"].set_level("ok")
            row["reset"].set_text(NA)
            return
        pct = win.get("percent")
        row["resetsAt"] = win.get("resetsAt")
        if isinstance(pct, (int, float)) and math.isfinite(pct):
            row["anim"].animate_to(float(pct))
        else:
            row["anim"].cancel()
            row["val"].set_text(f"{NA}%")
        row["bar"].set_percent(pct)
        row["bar"].set_level(level)
        fmt = self._format_reset_short if short_reset else self._format_reset
        row["reset"].set_text(fmt(row["resetsAt"]))

    @staticmethod
    def _worst_percent(provider_data: dict[str, Any] | None) -> float:
        if not provider_data or not provider_data.get("available"):
            return 0.0
        five = provider_data.get("fiveHour")
        week = provider_data.get("weekly")
        return max(
            float(five.get("percent") or 0) if isinstance(five, dict) else 0.0,
            float(week.get("percent") or 0) if isinstance(week, dict) else 0.0,
        )

    @staticmethod
    def _provider_subtitle(provider_data: dict[str, Any] | None) -> str:
        if not provider_data:
            return "desativado"
        if not provider_data.get("available"):
            return str(provider_data.get("reason") or "indisponível")
        if provider_data.get("provider") == "antigravity":
            return str(provider_data.get("shortGroup") or provider_data.get("groupName") or "agy")
        plan = provider_data.get("plan")
        src = "OAuth" if provider_data.get("source") == "oauth" else "Cache"
        return f"{plan} · {src}" if plan else src

    def _refresh_note(self) -> None:
        if not self._last_data:
            return
        mode = self._active_mode
        if mode == "both":
            fetched = self._fetched_note(self._last_data.get("fetchedAt"))
            self.card.set_note(fetched)
            return
        pdata = self._last_data.get(mode)
        if not isinstance(pdata, dict) or not pdata.get("available"):
            return
        parts: list[str] = []
        if mode == "antigravity":
            grp = pdata.get("shortGroup") or pdata.get("groupName")
            if grp:
                parts.append(str(grp))
        else:
            if pdata.get("plan"):
                parts.append(str(pdata["plan"]))
        age = self._fetched_note(pdata.get("fetchedAt"))
        if age:
            parts.append(age)
        self.card.set_note(" · ".join(parts))

    def refresh_countdowns(self) -> None:
        if not self._last_data:
            return
        self._refresh_note()
        if self._active_mode == "both":
            for col in (self._dual_claude, self._dual_agy):
                for row in (col["five"], col["week"]):
                    if row["resetsAt"]:
                        row["reset"].set_text(self._format_reset_short(row["resetsAt"]))
        else:
            for row in (self._single_five, self._single_week):
                if row["resetsAt"]:
                    row["reset"].set_text(self._format_reset(row["resetsAt"]))

    def update(self, data: dict[str, Any], _cfg: dict[str, Any]) -> None:
        self._last_data = data
        if not isinstance(data, dict):
            return

        if "activeMode" not in data:
            data = {
                "activeMode": "claude",
                "claude": data,
                "antigravity": None,
                "fetchedAt": data.get("fetchedAt"),
            }
            self._last_data = data

        mode = str(data.get("activeMode") or "antigravity")
        if mode not in ("claude", "antigravity", "both"):
            mode = "antigravity"
        self._active_mode = mode

        if mode == "both":
            self.card.set_identity("aiDual", t("hud.ai.dual_title", self._lang), "ai")
            self._view_stack.set_visible_child_name("dual")
            claude_data = data.get("claude") if isinstance(data.get("claude"), dict) else None
            agy_data = data.get("antigravity") if isinstance(data.get("antigravity"), dict) else None

            c_lvl = level_for(self._worst_percent(claude_data), 70, 90)
            a_lvl = level_for(self._worst_percent(agy_data), 70, 90)

            self._dual_claude["sub"].set_text(self._provider_subtitle(claude_data))
            self._apply_row(
                self._dual_claude["five"],
                claude_data.get("fiveHour") if claude_data and claude_data.get("available") else None,
                c_lvl,
                short_reset=True,
                accent_key="claude",
            )
            self._apply_row(
                self._dual_claude["week"],
                claude_data.get("weekly") if claude_data and claude_data.get("available") else None,
                c_lvl,
                short_reset=True,
                accent_key="claude",
            )

            self._dual_agy["sub"].set_text(self._provider_subtitle(agy_data))
            self._apply_row(
                self._dual_agy["five"],
                agy_data.get("fiveHour") if agy_data and agy_data.get("available") else None,
                a_lvl,
                short_reset=True,
                accent_key="antigravity",
            )
            self._apply_row(
                self._dual_agy["week"],
                agy_data.get("weekly") if agy_data and agy_data.get("available") else None,
                a_lvl,
                short_reset=True,
                accent_key="antigravity",
            )

            overall_worst = max(self._worst_percent(claude_data), self._worst_percent(agy_data))
            self.card.set_level(level_for(overall_worst, 70, 90))
            self._refresh_note()
            return

        self._view_stack.set_visible_child_name("single")
        if mode == "antigravity":
            self.card.set_identity("antigravity", "ANTIGRAVITY", "antigravity")
            accent = "antigravity"
        else:
            self.card.set_identity("claudeUsage", "CLAUDE", "claude")
            accent = "claude"

        pdata = data.get(mode) if isinstance(data.get(mode), dict) else None
        if not pdata or not pdata.get("available"):
            self._apply_row(self._single_five, None, "ok", accent_key=accent)
            self._apply_row(self._single_week, None, "ok", accent_key=accent)
            self.card.set_note(str((pdata or {}).get("reason") or "indisponível"))
            self.card.set_level("ok")
            return

        five = pdata.get("fiveHour")
        week = pdata.get("weekly")
        lvl = level_for(self._worst_percent(pdata), 70, 90)
        self.card.set_level(lvl)
        self._apply_row(self._single_five, five, lvl, accent_key=accent)
        self._apply_row(self._single_week, week, lvl, accent_key=accent)
        self._refresh_note()


# Backwards-compatible alias
ClaudeUsageWidget = AiUsageWidget


class LinearWidget:
    source = "linear"
    stale_after_sec = 240.0

    def __init__(self) -> None:
        self._lang = DEFAULT_LANGUAGE
        self.card = RetroCard("linear", "LINEAR", "linear")
        self.card.body.set_spacing(10)

        stats_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        stats_row.set_homogeneous(True)
        self._total_val, self._total_lbl, b1 = self._make_stat(t("hud.linear.open", self._lang))
        self._prog_val, self._prog_lbl, b2 = self._make_stat(t("hud.linear.in_progress", self._lang))
        self._pend_val, self._pend_lbl, b3 = self._make_stat(t("hud.linear.pending", self._lang))
        stats_row.append(b1)
        stats_row.append(b2)
        stats_row.append(b3)
        self.card.body.append(stats_row)

        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_vexpand(True)
        self.scroller.set_hexpand(True)
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.scroller.set_child(self._list_box)

        self._empty_lbl = Gtk.Label(label=t("hud.linear.empty", self._lang))
        self._empty_lbl.add_css_class("empty-state")
        self._empty_lbl.set_vexpand(True)
        self._empty_lbl.set_visible(False)

        self.card.body.append(self.scroller)
        self.card.body.append(self._empty_lbl)

        self._scroll_anim = AnimatedValue(
            0.0,
            duration_ms=200.0,
            easing=ease_out_cubic,
            on_update=self._apply_scroll_val,
            epsilon=0.5,
        )

    @staticmethod
    def _make_stat(label: str) -> tuple[Gtk.Label, Gtk.Label, Gtk.Box]:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.add_css_class("stat-box")
        val = Gtk.Label(label=NA)
        val.add_css_class("linear-stat-value")
        lbl = Gtk.Label(label=label)
        lbl.add_css_class("stat-label")
        box.append(val)
        box.append(lbl)
        return val, lbl, box

    def set_language(self, lang: str) -> None:
        self._lang = normalize_lang(lang)
        self._total_lbl.set_text(t("hud.linear.open", self._lang))
        self._prog_lbl.set_text(t("hud.linear.in_progress", self._lang))
        self._pend_lbl.set_text(t("hud.linear.pending", self._lang))
        self._empty_lbl.set_text(t("hud.linear.empty", self._lang))

    def _apply_scroll_val(self, val: float) -> None:
        vadj = self.scroller.get_vadjustment()
        vadj.set_value(val)

    def set_theme(self, _night: bool, scale: float) -> None:
        self.card.set_scale(scale)

    def cleanup(self) -> None:
        self._scroll_anim.cancel()

    def scroll_by(self, delta: float) -> None:
        vadj = self.scroller.get_vadjustment()
        current = vadj.get_value()
        max_val = max(0.0, vadj.get_upper() - vadj.get_page_size())
        target = max(0.0, min(max_val, current + delta))
        self._scroll_anim.set_immediate(current)
        self._scroll_anim.animate_to(target)

    def _clear_list(self) -> None:
        child = self._list_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._list_box.remove(child)
            child = nxt

    def _build_priority(self, priority: int) -> Gtk.Widget:
        if priority == 1:
            badge = Gtk.Label(label="!")
            badge.add_css_class("priority-urgent")
            badge.set_valign(Gtk.Align.CENTER)
            return badge

        filled = (5 - priority) if priority > 0 else 0
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        box.set_valign(Gtk.Align.CENTER)
        for i in range(4):
            bar = Gtk.Box()
            bar.add_css_class("priority-bar")
            bar.add_css_class(f"priority-bar-{i + 1}")
            bar.set_valign(Gtk.Align.END)
            if i < filled:
                bar.add_css_class("is-filled")
            box.append(bar)
        return box

    def update(self, data: dict[str, Any], _cfg: dict[str, Any]) -> None:
        if not data or not data.get("available"):
            self._total_val.set_text(NA)
            self._prog_val.set_text(NA)
            self._pend_val.set_text(NA)
            self._clear_list()
            self.scroller.set_visible(False)
            self._empty_lbl.set_text(str((data or {}).get("reason") or "integração indisponível"))
            self._empty_lbl.set_visible(True)
            self.card.set_note(str((data or {}).get("reason") or "indisponível"))
            self.card.set_level("ok")
            return

        self.card.set_note("dado de exemplo" if data.get("mock") else "")
        self._total_val.set_text(format_count(data.get("total")))
        self._prog_val.set_text(format_count(data.get("inProgress")))
        self._pend_val.set_text(format_count(data.get("pending")))

        issues = data.get("issues") or []
        self._clear_list()
        for issue in issues:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            row.add_css_class("linear-item")
            row.append(self._build_priority(int(issue.get("priority") or 0)))

            main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            main.set_hexpand(True)
            main.set_valign(Gtk.Align.CENTER)

            title = Gtk.Label(label=str(issue.get("title") or "(sem título)"))
            title.add_css_class("linear-item-title")
            title.set_xalign(0.0)
            title.set_ellipsize(Pango.EllipsizeMode.END)
            main.append(title)

            id_lbl = Gtk.Label(label=str(issue.get("identifier") or "?"))
            id_lbl.add_css_class("linear-item-id")
            id_lbl.set_xalign(0.0)
            main.append(id_lbl)

            st_lbl = Gtk.Label(label=str(issue.get("stateName") or "?").upper())
            st_lbl.add_css_class("linear-item-state")
            st_lbl.set_valign(Gtk.Align.CENTER)

            row.append(main)
            row.append(st_lbl)
            self._list_box.append(row)

        has_items = len(issues) > 0
        self.scroller.set_visible(has_items)
        self._empty_lbl.set_text("nada atribuído no momento")
        self._empty_lbl.set_visible(not has_items)
        self.card.set_level("ok")


class WakaTimeWidget:
    source = "wakatime"
    stale_after_sec = 240.0

    def __init__(self) -> None:
        self._lang = DEFAULT_LANGUAGE
        self.card = RetroCard("wakatime", "WAKATIME", "wakatime")
        self.card.body.set_spacing(10)
        self._night = False
        self._fill_bgs: list[ProportionalFillBg] = []

        stats_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        stats_row.set_homogeneous(True)
        self._today_val, self._today_lbl, b1 = self._make_stat(t("hud.wakatime.today", self._lang))
        self._week_val, self._week_lbl, b2 = self._make_stat(t("hud.wakatime.week", self._lang))
        stats_row.append(b1)
        stats_row.append(b2)
        self.card.body.append(stats_row)

        self._sec_title = Gtk.Label(label=t("hud.wakatime.projects", self._lang))
        self._sec_title.add_css_class("wakatime-section-title")
        self._sec_title.set_xalign(0.0)
        self.card.body.append(self._sec_title)

        self._grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        self._grid.set_column_homogeneous(True)
        self._grid.set_row_homogeneous(True)
        self._grid.set_hexpand(True)
        self._grid.set_vexpand(True)

        self._empty_lbl = Gtk.Label(label=t("hud.wakatime.empty", self._lang))
        self._empty_lbl.add_css_class("empty-state")
        self._empty_lbl.set_vexpand(True)
        self._empty_lbl.set_visible(False)

        self.card.body.append(self._grid)
        self.card.body.append(self._empty_lbl)

    @staticmethod
    def _make_stat(label: str) -> tuple[Gtk.Label, Gtk.Label, Gtk.Box]:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.add_css_class("stat-box")
        val = Gtk.Label(label=NA)
        val.add_css_class("wakatime-stat-value")
        lbl = Gtk.Label(label=label)
        lbl.add_css_class("stat-label")
        box.append(val)
        box.append(lbl)
        return val, lbl, box

    def set_language(self, lang: str) -> None:
        self._lang = normalize_lang(lang)
        self._today_lbl.set_text(t("hud.wakatime.today", self._lang))
        self._week_lbl.set_text(t("hud.wakatime.week", self._lang))
        self._sec_title.set_text(t("hud.wakatime.projects", self._lang))
        self._empty_lbl.set_text(t("hud.wakatime.empty", self._lang))

    def set_theme(self, night: bool, scale: float) -> None:
        self._night = night
        self.card.set_scale(scale)
        for bg in self._fill_bgs:
            bg.set_night(night)

    def cleanup(self) -> None:
        pass

    def _clear_grid(self) -> None:
        self._fill_bgs.clear()
        child = self._grid.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._grid.remove(child)
            child = nxt

    def update(self, data: dict[str, Any], _cfg: dict[str, Any]) -> None:
        if not data or not data.get("available"):
            self._today_val.set_text(NA)
            self._week_val.set_text(NA)
            self._clear_grid()
            self._grid.set_visible(False)
            self._empty_lbl.set_text(str((data or {}).get("reason") or "integração indisponível"))
            self._empty_lbl.set_visible(True)
            self.card.set_note(str((data or {}).get("reason") or "indisponível"))
            self.card.set_level("ok")
            return

        self.card.set_note("")
        self._today_val.set_text(format_hours(data.get("todayHours")))
        self._week_val.set_text("processando" if data.get("weekPending") else format_hours(data.get("weekHours")))

        projects = data.get("projects") or []
        self._clear_grid()
        for idx, entry in enumerate(projects[:8]):
            pct_val = entry.get("percent")
            pct_num = float(pct_val) if isinstance(pct_val, (int, float)) and math.isfinite(pct_val) else 0.0

            overlay = Gtk.Overlay()
            overlay.add_css_class("wakatime-project")
            overlay.set_overflow(Gtk.Overflow.HIDDEN)
            overlay.set_hexpand(True)
            overlay.set_vexpand(True)

            bg = ProportionalFillBg(pct_num, night=self._night)
            self._fill_bgs.append(bg)
            overlay.set_child(bg)

            cell = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            cell.add_css_class("wakatime-project-inner")
            cell.set_hexpand(True)
            cell.set_vexpand(True)
            cell.set_valign(Gtk.Align.CENTER)

            name = Gtk.Label(label=str(entry.get("name") or "?"))
            name.add_css_class("wakatime-project-name")
            name.set_xalign(0.0)
            name.set_hexpand(True)
            name.set_ellipsize(Pango.EllipsizeMode.END)

            pct = Gtk.Label(label=f"{round(pct_num)}%" if isinstance(pct_val, (int, float)) else NA)
            pct.add_css_class("wakatime-project-pct")

            cell.append(name)
            cell.append(pct)
            overlay.add_overlay(cell)
            self._grid.attach(overlay, idx % 2, idx // 2, 1, 1)

        has_projects = len(projects) > 0
        self._grid.set_visible(has_projects)
        self._empty_lbl.set_text("sem dados na semana")
        self._empty_lbl.set_visible(not has_projects)
        self.card.set_level("ok")


class SentryWidget:
    source = "sentry"
    stale_after_sec = 300.0

    def __init__(self) -> None:
        self._lang = DEFAULT_LANGUAGE
        self.card = RetroCard("sentry", "SENTRY", "sentry")
        self.card.body.set_spacing(10)

        stats_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        stats_row.set_homogeneous(True)
        self._issues_val, self._issues_lbl, b1 = self._make_stat(t("hud.sentry.issues", self._lang))
        self._alerts_val, self._alerts_lbl, b2 = self._make_stat(t("hud.sentry.alerts", self._lang))
        self._crons_val, self._crons_lbl, b3 = self._make_stat(t("hud.sentry.crons", self._lang))
        self._fb_val, self._fb_lbl, b4 = self._make_stat(t("hud.sentry.feedback", self._lang))
        for b in (b1, b2, b3, b4):
            stats_row.append(b)
        self.card.body.append(stats_row)

        self._list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        self._list_box.set_hexpand(True)
        self._list_box.set_vexpand(True)
        self._list_box.set_valign(Gtk.Align.FILL)

        self._empty_lbl = Gtk.Label(label=t("hud.sentry.empty", self._lang))
        self._empty_lbl.add_css_class("empty-state")
        self._empty_lbl.set_vexpand(True)
        self._empty_lbl.set_visible(False)

        self.card.body.append(self._list_box)
        self.card.body.append(self._empty_lbl)

    @staticmethod
    def _make_stat(label: str) -> tuple[Gtk.Label, Gtk.Label, Gtk.Box]:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.add_css_class("stat-box")
        val = Gtk.Label(label=NA)
        val.add_css_class("sentry-stat-value")
        lbl = Gtk.Label(label=label)
        lbl.add_css_class("stat-label")
        box.append(val)
        box.append(lbl)
        return val, lbl, box

    def set_language(self, lang: str) -> None:
        self._lang = normalize_lang(lang)
        self._issues_lbl.set_text(t("hud.sentry.issues", self._lang))
        self._alerts_lbl.set_text(t("hud.sentry.alerts", self._lang))
        self._crons_lbl.set_text(t("hud.sentry.crons", self._lang))
        self._fb_lbl.set_text(t("hud.sentry.feedback", self._lang))
        self._empty_lbl.set_text(t("hud.sentry.empty", self._lang))

    def set_theme(self, _night: bool, scale: float) -> None:
        self.card.set_scale(scale)

    def cleanup(self) -> None:
        pass

    def _clear_list(self) -> None:
        child = self._list_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._list_box.remove(child)
            child = nxt

    def update(self, data: dict[str, Any], _cfg: dict[str, Any]) -> None:
        if not data or not data.get("available"):
            for lbl in (self._issues_val, self._alerts_val, self._crons_val, self._fb_val):
                lbl.set_text(NA)
            self._clear_list()
            self._list_box.set_visible(False)
            self._empty_lbl.set_text(str((data or {}).get("reason") or "integração indisponível"))
            self._empty_lbl.set_visible(True)
            self.card.set_note(str((data or {}).get("reason") or "indisponível"))
            self.card.set_level("ok")
            return

        org = data.get("org")
        project = data.get("project")
        self.card.set_note(f"{org}/{project}" if org and project else "")

        total = data.get("issuesTotal")
        total_str = format_count(total)
        if data.get("issuesMore") and total_str != NA:
            total_str += "+"
        self._issues_val.set_text(total_str)
        self._alerts_val.set_text(format_count(data.get("alertsTotal")))

        crons_failing = data.get("cronsFailing") or 0
        crons_total = data.get("cronsTotal")
        if crons_failing > 0 and crons_total is not None:
            self._crons_val.set_text(f"{crons_failing}/{crons_total}")
        else:
            self._crons_val.set_text(format_count(crons_total))
        self._fb_val.set_text(format_count(data.get("feedbackTotal")))

        issues = data.get("issues") or []
        self._clear_list()
        for issue in issues[:4]:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            row.add_css_class("sentry-item")
            row.set_hexpand(True)
            row.set_vexpand(True)

            main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            main.set_hexpand(True)
            main.set_valign(Gtk.Align.CENTER)

            title = Gtk.Label(label=str(issue.get("title") or "(sem título)"))
            title.add_css_class("sentry-item-title")
            title.set_xalign(0.0)
            title.set_ellipsize(Pango.EllipsizeMode.END)
            main.append(title)

            sid = Gtk.Label(label=str(issue.get("shortId") or "?"))
            sid.add_css_class("sentry-item-id")
            sid.set_xalign(0.0)
            main.append(sid)

            lvl_name = str(issue.get("level") or "error").lower()
            lvl = Gtk.Label(label=lvl_name.upper())
            lvl.add_css_class("sentry-level")
            lvl.set_valign(Gtk.Align.CENTER)
            if lvl_name in ("error", "fatal", "warning"):
                lvl.add_css_class(f"sentry-level-{lvl_name}")

            row.append(main)
            row.append(lvl)
            self._list_box.append(row)

        has_issues = len(issues) > 0
        self._list_box.set_visible(has_issues)
        self._empty_lbl.set_text("nenhuma issue aberta")
        self._empty_lbl.set_visible(not has_issues)

        card_level = "critical" if crons_failing > 0 else level_for(total, 10, 25)
        self.card.set_level(card_level)
