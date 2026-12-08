"""MetricsHub — threaded per-collector scheduler that never blocks the GTK main loop."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

from usb_dashboard.collectors.ai_usage import AiUsageCollector
from usb_dashboard.collectors.hardware import HardwareCollector
from usb_dashboard.collectors.linear import LinearCollector
from usb_dashboard.collectors.sentry import SentryCollector
from usb_dashboard.collectors.wakatime import WakaTimeCollector

LOG = logging.getLogger("usb-dashboard.hub")


class MetricsHub:
    """Runs each collector on its own daemon thread and pushes updates via callback."""

    def __init__(self, cfg: dict[str, Any]) -> None:
        self._cfg = cfg
        self._collectors = [
            HardwareCollector(cfg),
            AiUsageCollector(cfg),
            LinearCollector(cfg),
            WakaTimeCollector(cfg),
            SentryCollector(cfg),
        ]
        self._lock = threading.Lock()
        self._snapshot: dict[str, dict[str, Any]] = {}
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._threads: list[threading.Thread] = []
        self._on_update: Callable[[dict[str, Any]], None] | None = None

    def start(self, on_update: Callable[[dict[str, Any]], None]) -> None:
        self._on_update = on_update
        self._stop.clear()
        self._threads = []
        for collector in self._collectors:
            t = threading.Thread(
                target=self._run_loop,
                args=(collector,),
                name=f"collector-{collector.id}",
                daemon=True,
            )
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def reload_config(self, cfg: dict[str, Any]) -> None:
        self._cfg = cfg
        for collector in self._collectors:
            collector.update_config(cfg)
        # Wake sleeping threads so new API keys / sensors take effect immediately
        self._wake.set()
        threading.Timer(0.15, self._wake.clear).start()

    def get_snapshot(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return dict(self._snapshot)

    def _run_loop(self, collector: Any) -> None:
        first_logged = False
        while not self._stop.is_set():
            try:
                data = collector.collect()
                update = {
                    "source": collector.id,
                    "ts": time.time(),
                    "data": data,
                }
                with self._lock:
                    self._snapshot[collector.id] = update
                if not first_logged:
                    first_logged = True
                    LOG.info("Collector '%s' ready", collector.id)
                if self._on_update is not None:
                    self._on_update(update)
            except Exception:  # noqa: BLE001
                LOG.exception("Collector '%s' raised an unexpected error", collector.id)

            interval = collector.interval_sec
            deadline = time.monotonic() + interval
            while not self._stop.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                if self._wake.wait(timeout=min(remaining, 0.5)):
                    # Woken by config reload -> run immediately
                    break
