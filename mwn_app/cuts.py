"""Split, cut and trim decisions of the Clip editor (2.9.57).

Pure data, no Qt: the timeline is a row of parts that always covers the whole
clip. Splitting divides a part, cutting marks one as removed (it can be put
back), and the two trim edges hide everything outside them. ``keep_ranges``
is what the saved clip plays.
"""

from __future__ import annotations

from typing import Any

# A split closer than this to an edge would make a part too short to use.
MIN_PART_SECONDS = 0.2
# The shortest clip that can be saved.
MIN_CLIP_SECONDS = 1.0
# Edges closer than this count as the same moment.
TOLERANCE = 0.05


class CutList:
    """The parts of one clip, with undo."""

    def __init__(self, duration: float = 0.0):
        self.reset(duration)

    def reset(self, duration: float) -> None:
        self.duration = max(0.0, float(duration))
        self.edges = [0.0, self.duration]
        self.removed: list[bool] = [False]
        self.start, self.end = 0.0, self.duration
        self._undo: list[Any] = []
        self._redo: list[Any] = []

    # ---- undo
    def _state(self):
        return (tuple(self.edges), tuple(self.removed), self.start, self.end)

    def _restore(self, state) -> None:
        self.edges, self.removed = list(state[0]), list(state[1])
        self.start, self.end = state[2], state[3]

    def remember(self) -> None:
        """Keep the present state for undo; call before a change."""
        state = self._state()
        if not self._undo or self._undo[-1] != state:
            self._undo.append(state)
        self._redo.clear()

    def undo(self) -> bool:
        while self._undo:
            state = self._undo.pop()
            if state != self._state():
                self._redo.append(self._state())
                self._restore(state)
                return True
        return False

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self._state())
        self._restore(self._redo.pop())
        return True

    @property
    def can_undo(self) -> bool:
        return any(state != self._state() for state in self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    # ---- parts
    @property
    def parts(self) -> list[dict[str, Any]]:
        return [
            {"start": left, "end": right, "removed": gone}
            for left, right, gone in zip(self.edges, self.edges[1:], self.removed)
        ]

    def part_at(self, seconds: float) -> int:
        for index, right in enumerate(self.edges[1:]):
            if seconds < right:
                return index
        return len(self.removed) - 1

    def can_split(self, seconds: float) -> bool:
        return (
            self.start < seconds < self.end
            and min(abs(seconds - edge) for edge in (*self.edges, self.start, self.end))
            >= MIN_PART_SECONDS
        )

    def split(self, seconds: float) -> bool:
        if not self.can_split(seconds):
            return False
        self.remember()
        index = self.part_at(seconds)
        self.edges.insert(index + 1, round(float(seconds), 3))
        self.removed.insert(index, self.removed[index])
        return True

    def can_toggle(self, index: int) -> bool:
        if not 0 <= index < len(self.removed):
            return False
        if self.removed[index]:
            return True
        self.removed[index] = True
        left = self.kept_seconds()
        self.removed[index] = False
        return left >= MIN_CLIP_SECONDS

    def toggle(self, index: int) -> bool:
        """Cut a part out, or put it back."""
        if not self.can_toggle(index):
            return False
        self.remember()
        self.removed[index] = not self.removed[index]
        return True

    def set_trim(self, start: float | None = None, end: float | None = None) -> None:
        if start is not None:
            self.start = max(0.0, min(float(start), self.end - MIN_CLIP_SECONDS, self.duration))
            self.start = max(0.0, self.start)
        if end is not None:
            self.end = min(self.duration, max(float(end), self.start + MIN_CLIP_SECONDS))

    # ---- result
    def keep_ranges(self) -> list[tuple[float, float]]:
        """What plays, in order; parts that touch are one range."""
        ranges: list[tuple[float, float]] = []
        for part in self.parts:
            left, right = max(part["start"], self.start), min(part["end"], self.end)
            if part["removed"] or right - left <= 0.01:
                continue
            if ranges and left - ranges[-1][1] < 0.001:
                ranges[-1] = (ranges[-1][0], right)
            else:
                ranges.append((left, right))
        return ranges

    def kept_seconds(self) -> float:
        return sum(right - left for left, right in self.keep_ranges())

    def next_kept(self, seconds: float) -> float | None:
        """``seconds`` itself when it plays, else where playing goes on; None at the end."""
        for left, right in self.keep_ranges():
            if seconds < right - 0.02:
                return max(seconds, left)
        return None

    def to_output(self, seconds: float) -> float:
        """The moment in the saved clip that matches ``seconds`` in this one."""
        passed = 0.0
        for left, right in self.keep_ranges():
            if seconds <= left:
                break
            passed += min(seconds, right) - left
        return passed


def clean_ranges(ranges, duration: float) -> list[tuple[float, float]]:
    """Ranges from the editor window, checked: in order, inside the clip, not empty."""
    result: list[tuple[float, float]] = []
    for item in ranges or []:
        left, right = max(0.0, float(item[0])), min(float(duration), float(item[1]))
        if result and left < result[-1][1]:
            raise ValueError("The parts of the clip overlap.")
        if right - left > 0.01:
            result.append((left, right))
    if sum(right - left for left, right in result) < MIN_CLIP_SECONDS - 0.01:
        raise ValueError("Keep at least one second of the clip.")
    return result


def is_whole(ranges, duration: float) -> bool:
    """Do these ranges leave the clip as it is?"""
    return (
        len(ranges) == 1
        and ranges[0][0] <= TOLERANCE
        and ranges[0][1] >= float(duration) - TOLERANCE
    )
