"""The percentage of a job, also for work that cannot report its own (2.9.77)."""

from __future__ import annotations

import math
import time


class Progress:
    """Counted steps, plus an estimate by time inside the current step.

    ``seconds`` is how long one step usually takes. A job without steps, such as
    waiting for ChatGPT, is one step: its percentage is only an estimate. It
    slows down as it runs late, never goes back, and is 100 only when the last
    step was reported as finished.
    """

    def __init__(self, seconds, clock=time.monotonic):
        self.seconds, self.clock = seconds, clock
        self.shown = 0
        self.step = (0, 1, clock())

    def report(self, done, total):
        """``done`` of ``total`` steps are finished. Safe from another thread."""
        self.step = (done, max(1, total), self.clock())

    def value(self) -> int:
        done, total, since = self.step
        if done >= total:
            self.shown = 100
        else:
            inside = 0.95 * (1 - math.exp(-1.5 * (self.clock() - since) / self.seconds))
            self.shown = max(self.shown, min(99, int(100 * (done + inside) / total)))
        return self.shown
