"""GDK 4 / Wayland monitor enumeration and target display selection."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class MonitorInfo:
    index: int
    connector: str
    model: str
    manufacturer: str
    x: int
    y: int
    width: int
    height: int
    scale_factor: int
    physical_width: int | None = None
    physical_height: int | None = None
    gdk_monitor: Any = None

    @property
    def area(self) -> int:
        return self.width * self.height

    @property
    def display_label(self) -> str:
        phys = (
            f"{self.physical_width}×{self.physical_height}"
            if self.physical_width and self.physical_height
            else f"{self.width}×{self.height}"
        )
        logical = (
            f" (lógico {self.width}×{self.height})"
            if self.physical_width and (self.physical_width != self.width or self.physical_height != self.height)
            else ""
        )
        model = self.model.strip() if self.model else ""
        suffix = f" — {model}" if model and model.lower() != self.connector.lower() else ""
        return f"{self.connector}{suffix} · {phys}{logical}"


def _read_drm_modes() -> dict[str, tuple[int, int]]:
    """Map connector names like 'HDMI-1' or 'HDMI-A-1' to preferred physical (w, h)."""
    result: dict[str, tuple[int, int]] = {}
    drm_root = Path("/sys/class/drm")
    if not drm_root.is_dir():
        return result
    for entry in drm_root.iterdir():
        status_file = entry / "status"
        modes_file = entry / "modes"
        if not status_file.is_file() or not modes_file.is_file():
            continue
        try:
            if status_file.read_text(encoding="utf-8").strip() != "connected":
                continue
            first_mode = modes_file.read_text(encoding="utf-8").splitlines()[0].strip()
            if "x" not in first_mode:
                continue
            w_str, h_str = first_mode.split("x", 1)
            dims = (int(w_str), int(h_str))
            # entry.name looks like "card1-HDMI-A-1" or "card1-DP-2"
            parts = entry.name.split("-", 1)
            if len(parts) == 2:
                conn = parts[1]
                result[conn] = dims
                # Wayland/GDK exposes "HDMI-A-1" as "HDMI-1"
                if conn.startswith("HDMI-A-"):
                    result["HDMI-" + conn[len("HDMI-A-"):]] = dims
        except (OSError, ValueError, IndexError):
            continue
    return result


def list_monitors(gdk_display: Any = None) -> list[MonitorInfo]:
    """Return all currently connected GDK 4 monitors with physical DRM resolution metadata."""
    import gi

    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk

    display = gdk_display or Gdk.Display.get_default()
    if display is None:
        return []

    drm_modes = _read_drm_modes()
    monitors_model = display.get_monitors()
    items: list[MonitorInfo] = []
    for i in range(monitors_model.get_n_items()):
        mon = monitors_model.get_item(i)
        geom = mon.get_geometry()
        connector = mon.get_connector() or f"MONITOR-{i}"
        phys = drm_modes.get(connector)
        items.append(
            MonitorInfo(
                index=i,
                connector=connector,
                model=mon.get_model() or "",
                manufacturer=mon.get_manufacturer() or "",
                x=geom.x,
                y=geom.y,
                width=geom.width,
                height=geom.height,
                scale_factor=mon.get_scale_factor(),
                physical_width=phys[0] if phys else None,
                physical_height=phys[1] if phys else None,
                gdk_monitor=mon,
            )
        )
    return items


def select_target_monitor(
    monitors: list[MonitorInfo],
    display_cfg: dict[str, Any],
) -> tuple[MonitorInfo | None, str]:
    """
    Pick the secondary USB/HDMI dashboard monitor in priority order:
      1. Explicit connector configured in settings (e.g. "HDMI-1").
      2. Exact physical OR logical resolution match against target_width x target_height.
      3. Smallest monitor whose logical/physical width <= 1280 when multiple monitors exist.
      4. None -> caller opens cleanly in a normal windowed fallback on the primary monitor.
    """
    if not monitors:
        return None, "no-monitors"

    configured_conn = str(display_cfg.get("connector") or "").strip()
    if configured_conn:
        for mon in monitors:
            if mon.connector.lower() == configured_conn.lower():
                return mon, f"connector:{mon.connector}"
        # Explicit connector was configured but is currently unplugged -> fallback windowed
        return None, f"configured-missing:{configured_conn}"

    target_w = int(display_cfg.get("target_width") or 960)
    target_h = int(display_cfg.get("target_height") or 640)

    # Tier 1: exact physical resolution match (handles GNOME fractional scaling cleanly!)
    for mon in monitors:
        if mon.physical_width == target_w and mon.physical_height == target_h:
            return mon, f"physical-resolution:{target_w}x{target_h}"

    # Tier 2: exact logical resolution match
    for mon in monitors:
        if mon.width == target_w and mon.height == target_h:
            return mon, f"logical-resolution:{target_w}x{target_h}"

    # Tier 3: secondary mini-display heuristic (multiple monitors, smallest is <= 1280px wide)
    if len(monitors) > 1:
        smallest = min(monitors, key=lambda m: (m.physical_width or m.width) * (m.physical_height or m.height))
        eff_w = smallest.physical_width or smallest.width
        eff_h = smallest.physical_height or smallest.height
        if eff_w <= 1280 and eff_h <= 800:
            return smallest, f"mini-display:{smallest.connector}({eff_w}x{eff_h})"

    return None, "not-found"


def should_use_compact_scale(monitor: MonitorInfo | None, scale_mode: str) -> bool:
    """
    Use compact scale (~0.8x typography) when GNOME fractional scaling shrinks the
    960x640 display to ~768x512 logical pixels, keeping physical legibility identical.
    """
    if scale_mode == "compact":
        return True
    if scale_mode == "normal":
        return False
    if monitor is None:
        return False
    return monitor.width <= 840 or monitor.height <= 560
