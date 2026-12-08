"""EWMH X11/XWayland window hints to keep the kiosk HUD out of Dock, taskbar & Alt+Tab."""

from __future__ import annotations

import ctypes
import ctypes.util
import logging
import os
from typing import Any

LOG = logging.getLogger("usb-dashboard.x11")

_CLIENT_MESSAGE = 33
_PROP_MODE_REPLACE = 0
_XA_ATOM = 4
_XA_CARDINAL = 6
_NET_WM_STATE_ADD = 1
_SUBSTRUCTURE_REDIRECT_MASK = 1 << 20
_SUBSTRUCTURE_NOTIFY_MASK = 1 << 19


class _XClientMessageEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("message_type", ctypes.c_ulong),
        ("format", ctypes.c_int),
        ("data", ctypes.c_long * 5),
    ]


def _load_x11() -> Any | None:
    lib_name = ctypes.util.find_library("X11")
    if not lib_name:
        return None
    try:
        x11 = ctypes.CDLL(lib_name)
    except OSError:
        return None

    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    x11.XCloseDisplay.restype = ctypes.c_int
    x11.XDefaultScreen.argtypes = [ctypes.c_void_p]
    x11.XDefaultScreen.restype = ctypes.c_int
    x11.XRootWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    x11.XRootWindow.restype = ctypes.c_ulong
    x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    x11.XInternAtom.restype = ctypes.c_ulong
    x11.XChangeProperty.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    x11.XChangeProperty.restype = ctypes.c_int
    x11.XSendEvent.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_long,
        ctypes.c_void_p,
    ]
    x11.XSendEvent.restype = ctypes.c_int
    x11.XFlush.argtypes = [ctypes.c_void_p]
    x11.XFlush.restype = ctypes.c_int
    return x11


def get_gtk_window_xid(window: Any) -> int | None:
    """Return X11 Window XID if running on GdkX11 backend, else None."""
    surface = window.get_surface()
    if surface is None:
        return None
    try:
        import gi

        gi.require_version("GdkX11", "4.0")
        from gi.repository import GdkX11

        if isinstance(surface, GdkX11.X11Surface):
            xid = int(surface.get_xid())
            return xid if xid > 0 else None
    except (ImportError, ValueError, AttributeError):
        return None
    return None


def apply_skip_taskbar_hints(
    xid: int,
    *,
    mapped: bool = False,
    sticky: bool = True,
) -> bool:
    """Apply EWMH SKIP_TASKBAR, SKIP_PAGER (and optional STICKY) to an X11/XWayland window."""
    if not xid or not os.environ.get("DISPLAY"):
        return False

    x11 = _load_x11()
    if x11 is None:
        return False

    dpy = x11.XOpenDisplay(None)
    if not dpy:
        return False

    try:
        screen = x11.XDefaultScreen(dpy)
        root = x11.XRootWindow(dpy, screen)

        atom_wm_state = x11.XInternAtom(dpy, b"_NET_WM_STATE", 0)
        atom_skip_taskbar = x11.XInternAtom(dpy, b"_NET_WM_STATE_SKIP_TASKBAR", 0)
        atom_skip_pager = x11.XInternAtom(dpy, b"_NET_WM_STATE_SKIP_PAGER", 0)
        atom_sticky = x11.XInternAtom(dpy, b"_NET_WM_STATE_STICKY", 0)
        atom_desktop = x11.XInternAtom(dpy, b"_NET_WM_DESKTOP", 0)

        if not mapped:
            # Set initial properties BEFORE mapping so Dock/Shell never flashes the app icon
            atoms = [atom_skip_taskbar, atom_skip_pager]
            if sticky:
                atoms.append(atom_sticky)
            arr = (ctypes.c_ulong * len(atoms))(*atoms)
            x11.XChangeProperty(
                dpy,
                ctypes.c_ulong(xid),
                atom_wm_state,
                _XA_ATOM,
                32,
                _PROP_MODE_REPLACE,
                ctypes.byref(arr),
                len(atoms),
            )
            if sticky:
                all_desktops = (ctypes.c_ulong * 1)(0xFFFFFFFF)
                x11.XChangeProperty(
                    dpy,
                    ctypes.c_ulong(xid),
                    atom_desktop,
                    _XA_CARDINAL,
                    32,
                    _PROP_MODE_REPLACE,
                    ctypes.byref(all_desktops),
                    1,
                )
        else:
            # Send live EWMH ClientMessage after map/fullscreen so WM retains all flags
            mask = _SUBSTRUCTURE_REDIRECT_MASK | _SUBSTRUCTURE_NOTIFY_MASK
            pairs: list[tuple[int, int]] = [(atom_skip_taskbar, atom_skip_pager)]
            if sticky:
                pairs.append((atom_sticky, 0))
            for a1, a2 in pairs:
                ev = _XClientMessageEvent()
                ev.type = _CLIENT_MESSAGE
                ev.send_event = 1
                ev.display = dpy
                ev.window = xid
                ev.message_type = atom_wm_state
                ev.format = 32
                ev.data[0] = _NET_WM_STATE_ADD
                ev.data[1] = a1
                ev.data[2] = a2
                ev.data[3] = 1
                ev.data[4] = 0
                x11.XSendEvent(dpy, root, 0, mask, ctypes.byref(ev))

            if sticky:
                ev_desk = _XClientMessageEvent()
                ev_desk.type = _CLIENT_MESSAGE
                ev_desk.send_event = 1
                ev_desk.display = dpy
                ev_desk.window = xid
                ev_desk.message_type = atom_desktop
                ev_desk.format = 32
                ev_desk.data[0] = 0xFFFFFFFF
                ev_desk.data[1] = 1
                x11.XSendEvent(dpy, root, 0, mask, ctypes.byref(ev_desk))

        x11.XFlush(dpy)
        return True
    except Exception as exc:  # noqa: BLE001
        LOG.debug("Failed to apply X11 EWMH skip-taskbar hints: %s", exc)
        return False
    finally:
        x11.XCloseDisplay(dpy)
