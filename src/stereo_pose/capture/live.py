"""Keep camera ingestion independent of inference and display."""
from __future__ import annotations

from dataclasses import dataclass
from threading import Condition, Thread
import time


@dataclass(frozen=True)
class CapturedPair:
    index: int
    left: object
    right: object
    timing: dict
    rate_hz: float | None


class LiveCapture:
    """A single producer retains the most recent stereo pair in arrival order."""

    def __init__(self, read_pair, first_pair=None):
        self._read_pair = read_pair
        self._condition = Condition()
        self._latest = None
        self._closed = False
        self._error = None
        self._thread = Thread(target=self._collect, args=(first_pair,), name="stereo-capture", daemon=True)
        self._thread.start()

    def _collect(self, first_pair):
        index = 0
        last_ns = None
        period_s = None
        try:
            while True:
                with self._condition:
                    if self._closed:
                        return
                ok, left, right, timing = first_pair if first_pair is not None else self._read_pair(index)
                first_pair = None
                if not ok:
                    raise RuntimeError("Camera pair read failed")
                now = timing.get("host_midpoint_perf_ns", time.perf_counter_ns())
                if last_ns is not None and now > last_ns:
                    step_s = (now - last_ns) / 1e9
                    period_s = step_s if period_s is None else .85 * period_s + .15 * step_s
                last_ns = now
                rate = 1 / period_s if period_s else None
                with self._condition:
                    self._latest = CapturedPair(index, left, right, timing, rate)
                    self._condition.notify_all()
                index += 1
        except Exception as error:
            with self._condition:
                self._error = error
                self._condition.notify_all()

    def latest(self):
        with self._condition:
            return self._latest

    def next_after(self, index):
        with self._condition:
            self._condition.wait_for(lambda: self._error or self._closed or (
                self._latest is not None and self._latest.index > index), timeout=.01)
            if self._error:
                raise self._error
            if self._latest is not None and self._latest.index > index:
                return self._latest
            return None

    def close(self):
        with self._condition:
            self._closed = True
            self._condition.notify_all()
        self._thread.join()
