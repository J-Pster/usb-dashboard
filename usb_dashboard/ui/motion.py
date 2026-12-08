"""VSync-friendly GTK 4 motion helpers and easing primitives for USB Dashboard."""

from __future__ import annotations

import math
import time
from typing import Callable

from gi.repository import GLib


def ease_out_cubic(t: float) -> float:
    """Fast-start, smooth-settle ease-out curve (comparable to cubic-bezier(0.23, 1, 0.32, 1))."""
    x = max(0.0, min(1.0, t))
    inv = 1.0 - x
    return 1.0 - inv * inv * inv


def ease_out_quint(t: float) -> float:
    """Extra-snappy ease-out for responsive telemetry meters."""
    x = max(0.0, min(1.0, t))
    inv = 1.0 - x
    return 1.0 - inv * inv * inv * inv * inv


class AnimatedValue:
    """
    Interruptible 60fps float interpolator driven by monotonic time.

    Re-targeting mid-flight seamlessly eases from the current visual value to
    the new target without snapping or stacking overlapping timers.
    """

    def __init__(
        self,
        initial: float = 0.0,
        *,
        duration_ms: float = 240.0,
        easing: Callable[[float], float] = ease_out_cubic,
        on_update: Callable[[float], None] | None = None,
        epsilon: float = 0.05,
    ) -> None:
        self._value = float(initial)
        self._start_val = float(initial)
        self._target_val = float(initial)
        self._duration_sec = max(0.016, duration_ms / 1000.0)
        self._easing = easing
        self._on_update = on_update
        self._epsilon = epsilon
        self._start_ts = 0.0
        self._timer_id: int | None = None
        self._initialized = False

    @property
    def value(self) -> float:
        return self._value

    @property
    def target(self) -> float:
        return self._target_val

    def set_immediate(self, value: float) -> None:
        self.cancel()
        self._value = float(value)
        self._start_val = self._value
        self._target_val = self._value
        self._initialized = True
        if self._on_update is not None:
            self._on_update(self._value)

    def animate_to(self, target: float, *, duration_ms: float | None = None) -> None:
        if not math.isfinite(target):
            return
        target_f = float(target)
        if not self._initialized:
            self.set_immediate(target_f)
            return
        if abs(target_f - self._value) <= self._epsilon:
            self.cancel()
            self._value = target_f
            self._target_val = target_f
            if self._on_update is not None:
                self._on_update(self._value)
            return

        if duration_ms is not None:
            self._duration_sec = max(0.016, duration_ms / 1000.0)
        self._start_val = self._value
        self._target_val = target_f
        self._start_ts = time.monotonic()

        if self._timer_id is None:
            self._timer_id = GLib.timeout_add(16, self._tick)

    def _tick(self) -> bool:
        elapsed = time.monotonic() - self._start_ts
        progress = elapsed / self._duration_sec
        if progress >= 1.0:
            self._value = self._target_val
            self._timer_id = None
            if self._on_update is not None:
                self._on_update(self._value)
            return False

        eased = self._easing(progress)
        self._value = self._start_val + (self._target_val - self._start_val) * eased
        if self._on_update is not None:
            self._on_update(self._value)
        return True

    def cancel(self) -> None:
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None
