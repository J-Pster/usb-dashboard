"""Lightweight Unix domain socket IPC between the HUD and Settings/CLI."""

from __future__ import annotations

import json
import os
import socket
import threading
from pathlib import Path
from typing import Any, Callable


def socket_path() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and Path(runtime).is_dir():
        return Path(runtime) / "usb-dashboard.sock"
    return Path(f"/tmp/usb-dashboard-{os.getuid()}.sock")


class ControlServer:
    """Listens on a local Unix socket so Settings/CLI can live-reload or query the HUD."""

    def __init__(self, handler: Callable[[str], dict[str, Any]], path: Path | None = None) -> None:
        self._handler = handler
        self._path = path or socket_path()
        self._sock: socket.socket | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._path.exists():
            try:
                self._path.unlink()
            except OSError:
                pass
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(str(self._path))
        try:
            os.chmod(self._path, 0o600)
        except OSError:
            pass
        sock.listen(5)
        sock.settimeout(0.5)
        self._sock = sock
        self._thread = threading.Thread(target=self._loop, name="ipc-server", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                try:
                    conn.settimeout(2.0)
                    raw = conn.recv(4096).decode("utf-8", errors="replace").strip()
                    reply = self._handler(raw) if raw else {"ok": False, "error": "empty"}
                    conn.sendall((json.dumps(reply) + "\n").encode("utf-8"))
                except Exception as exc:  # noqa: BLE001
                    try:
                        conn.sendall((json.dumps({"ok": False, "error": str(exc)}) + "\n").encode("utf-8"))
                    except OSError:
                        pass

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        try:
            self._path.unlink(missing_ok=True)
        except OSError:
            pass


def send_command(command: str, path: Path | None = None, timeout: float = 1.5) -> dict[str, Any] | None:
    target = path or socket_path()
    if not target.exists():
        return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(str(target))
            sock.sendall((command.strip() + "\n").encode("utf-8"))
            chunks: list[bytes] = []
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
                if b"\n" in data:
                    break
            raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
            return json.loads(raw) if raw else None
    except (OSError, json.JSONDecodeError):
        return None
