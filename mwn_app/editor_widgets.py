"""Drawn parts of the Clip editor window: icons and the timeline (2.9.57)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

from .cuts import CutList

# Line drawings on a 24 x 24 grid, drawn for this app.
SHAPES = {
    "play": '<path d="M8 5.5v13l11-6.5z" fill="{c}"/>',
    "pause": '<path d="M8 6v12M16 6v12" stroke-width="3"/>',
    "back": '<path d="M11 6l-6 6 6 6M19 6l-6 6 6 6"/>',
    "forward": '<path d="M13 6l6 6-6 6M5 6l6 6-6 6"/>',
    "sound": '<path d="M4 9.5v5h3.5L12 18V6L7.5 9.5zM15.5 9a4.5 4.5 0 010 6M18 6.5a8 8 0 010 11"/>',
    "muted": '<path d="M4 9.5v5h3.5L12 18V6L7.5 9.5zM16 9.5l5 5M21 9.5l-5 5"/>',
    "split": '<path d="M12 3v18M8.5 8L4.5 12l4 4M15.5 8l4 4-4 4"/>',
    "cut": '<circle cx="6.5" cy="6.5" r="2.5"/><circle cx="6.5" cy="17.5" r="2.5"/>'
    '<path d="M8.6 8L20 17.5M8.6 16L20 6.5"/>',
    "restore": '<path d="M12 5v14M5 12h14"/>',
    "undo": '<path d="M8.5 5L4 9.5 8.5 14M4.5 9.5H14a5 5 0 010 10h-3"/>',
    "redo": '<path d="M15.5 5L20 9.5 15.5 14M19.5 9.5H10a5 5 0 000 10h3"/>',
    "shuffle": '<path d="M4 7h3.5l9 10H20M4 17h3.5l2.3-2.6M14.2 9.6L16.5 7H20M17.5 4.5L20 7l-2.5 2.5'
    'M17.5 14.5L20 17l-2.5 2.5"/>',
    "add": '<path d="M12 5v14M5 12h14"/>',
    "remove": '<path d="M5 7h14M10 7V4.5h4V7M7 7l1 12.5h8L17 7M10.5 10.5v6M13.5 10.5v6"/>',
    "down": '<path d="M5 9l7 7 7-7" stroke-width="2.6"/>',
    "check": '<path d="M5.5 12.5l4.5 4.5 9-10" stroke-width="3"/>',
}


def svg(name: str, color: str) -> bytes:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<g fill="none" stroke="{color}" stroke-width="1.9" stroke-linecap="round" '
        f'stroke-linejoin="round">{SHAPES[name].format(c=color)}</g></svg>'
    ).encode()


def icon(name: str, color: str, disabled: str = "") -> QIcon:
    result = QIcon()
    for mode, tint in ((QIcon.Mode.Normal, color), (QIcon.Mode.Disabled, disabled or color)):
        picture = QPixmap(QSize(64, 64))
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        QSvgRenderer(QByteArray(svg(name, tint))).render(painter)
        painter.end()
        result.addPixmap(picture, mode)
    return result


def stylesheet_icons(folder: Path, theme: dict[str, str]) -> dict[str, str]:
    """The arrow and the tick as files, which is what a Qt stylesheet needs."""
    result = {}
    for name, color in (("down", theme["muted"]), ("check", theme["on_accent"])):
        path = folder / f"{name}.svg"
        path.write_bytes(svg(name, color))
        result[name] = path.as_posix()
    return result


def clock(seconds: float) -> str:
    tenths = max(0, int(seconds * 10 + 1e-6))
    return f"{tenths // 600:02}:{(tenths // 10) % 60:02}.{tenths % 10}"


class Timeline(QWidget):
    """The clip as a bar with its sound, its splits, cuts and trim edges.

    Click to move the playhead and choose a part; drag an end to trim.
    """

    seek = Signal(float)
    trim_changed = Signal()
    selected = Signal(int)

    SIDE = 12  # room for the trim handles
    RULER = 18

    def __init__(self, cuts: CutList, theme: dict[str, str], parent=None):
        super().__init__(parent)
        self.cuts, self.theme = cuts, theme
        self.playhead = 0.0
        self.part = -1
        self.peaks: list[float] = []
        self._drag = ""
        self.setMinimumHeight(92)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Timeline")
        self.setToolTip(
            "Click to move the playhead and choose a part. Drag an end to trim.\n"
            "Left and right arrow keys move by a tenth of a second."
        )

    # ---- places
    def _track(self) -> QRectF:
        return QRectF(
            self.SIDE, self.RULER, max(1, self.width() - 2 * self.SIDE), self.height() - self.RULER - 6
        )

    def _x(self, seconds: float) -> float:
        track = self._track()
        return track.left() + track.width() * seconds / (self.cuts.duration or 1)

    def _seconds(self, x: float) -> float:
        track = self._track()
        share = (x - track.left()) / track.width()
        return max(0.0, min(1.0, share)) * self.cuts.duration

    def set_playhead(self, seconds: float) -> None:
        self.playhead = seconds
        self.update()

    # ---- drawing
    def paintEvent(self, _event):
        t, cuts, track = self.theme, self.cuts, self._track()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        whole = QPainterPath()
        whole.addRoundedRect(track, 8, 8)
        painter.fillPath(whole, QColor(t["surf2"]))
        if cuts.duration <= 0:
            return
        self._draw_ruler(painter, track)
        painter.save()
        painter.setClipPath(whole)
        accent, quiet = QColor(t["accent"]), QColor(t["dim"])
        playing = QColor(t["accent"])
        playing.setAlpha(38)
        chosen = QColor(t["accent"])
        chosen.setAlpha(80)
        for index, part in enumerate(cuts.parts):
            left, right = max(part["start"], cuts.start), min(part["end"], cuts.end)
            if right > left and not part["removed"]:
                box = QRectF(self._x(left), track.top(), self._x(right) - self._x(left), track.height())
                painter.fillRect(box, chosen if index == self.part else playing)
        if self.peaks:
            step = track.width() / len(self.peaks)
            middle, tall = track.center().y(), track.height() * 0.40
            kept = cuts.keep_ranges()
            for number, peak in enumerate(self.peaks):
                seconds = (number + 0.5) * cuts.duration / len(self.peaks)
                on = any(a <= seconds < b for a, b in kept)
                painter.setPen(QPen(accent if on else quiet, max(1.0, step * 0.6)))
                x = track.left() + (number + 0.5) * step
                painter.drawLine(
                    QPointF(x, middle - peak * tall - 0.5), QPointF(x, middle + peak * tall + 0.5)
                )
        # What will not play: faded, and crossed out where it was cut.
        veil = QColor(t["surf"])
        veil.setAlpha(150)
        for left, right in ((0.0, cuts.start), (cuts.end, cuts.duration)):
            painter.fillRect(
                QRectF(self._x(left), track.top(), self._x(right) - self._x(left), track.height()), veil
            )
        for index, part in enumerate(cuts.parts):
            if part["removed"]:
                box = QRectF(
                    self._x(part["start"]), track.top(),
                    self._x(part["end"]) - self._x(part["start"]), track.height(),
                )  # fmt: skip
                painter.fillRect(box, veil)
                hatch = QColor(t["err"] if index == self.part else t["dim"])
                hatch.setAlpha(150)
                painter.save()
                painter.setClipRect(box, Qt.ClipOperation.IntersectClip)
                painter.setPen(QPen(hatch, 1.2))
                x = box.left() - box.height()
                while x < box.right():
                    painter.drawLine(QPointF(x, box.bottom()), QPointF(x + box.height(), box.top()))
                    x += 9
                painter.restore()
        painter.setPen(QPen(QColor(t["surf"]), 3))
        for edge in cuts.edges[1:-1]:
            painter.drawLine(QPointF(self._x(edge), track.top()), QPointF(self._x(edge), track.bottom()))
        painter.restore()
        if 0 <= self.part < len(cuts.removed) and len(cuts.removed) > 1:
            part = cuts.parts[self.part]
            left, right = self._x(part["start"]) + 1.5, self._x(part["end"]) - 1.5
            painter.setPen(QPen(QColor(t["err"] if part["removed"] else t["accent"]), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(
                QRectF(left, track.top() + 1, max(2, right - left), track.height() - 2), 6, 6
            )
        self._draw_handles(painter, track)
        x = self._x(self.playhead)
        painter.setPen(QPen(QColor(t["fg"]), 2))
        painter.drawLine(QPointF(x, track.top() - 5), QPointF(x, track.bottom() + 3))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t["fg"]))
        painter.drawEllipse(QPointF(x, track.top() - 5), 4.5, 4.5)
        if self.hasFocus():
            painter.setPen(QPen(accent, 1, Qt.PenStyle.DotLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(track.adjusted(-2, -2, 2, 2), 9, 9)

    def _draw_ruler(self, painter, track):
        duration = self.cuts.duration
        step = next(
            (s for s in (1, 2, 5, 10, 15, 30, 60) if track.width() * s / duration >= 64), 120
        )
        font = painter.font()
        font.setPointSizeF(8)
        painter.setFont(font)
        painter.setPen(QColor(self.theme["muted"]))
        for seconds in range(0, int(duration) + 1, step):
            x = self._x(seconds)
            if x + 34 <= self.width():
                painter.drawText(QPointF(x, self.RULER - 7), f"{seconds // 60}:{seconds % 60:02}")

    def _draw_handles(self, painter, track):
        painter.setPen(Qt.PenStyle.NoPen)
        for seconds, side in ((self.cuts.start, -1), (self.cuts.end, 1)):
            x = self._x(seconds)
            box = QRectF(x - 9 if side < 0 else x, track.top(), 9, track.height())
            painter.setBrush(QColor(self.theme["accent"]))
            painter.drawRoundedRect(box, 4, 4)
            painter.setBrush(QColor(self.theme["on_accent"]))
            painter.drawRoundedRect(QRectF(box.center().x() - 1, box.center().y() - 9, 2, 18), 1, 1)

    # ---- mouse and keys
    def _handle_at(self, x: float) -> str:
        left, right = self._x(self.cuts.start), self._x(self.cuts.end)
        if left - 13 <= x <= left + 4:
            return "start"
        if right - 4 <= x <= right + 13:
            return "end"
        return ""

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.cuts.duration <= 0:
            return
        x = event.position().x()
        self._drag = self._handle_at(x) or "seek"
        if self._drag == "seek":
            seconds = self._seconds(x)
            self.part = self.cuts.part_at(seconds)
            self.selected.emit(self.part)
            self.seek.emit(seconds)
        else:
            self.cuts.remember()
        self.update()

    def mouseMoveEvent(self, event):
        x = event.position().x()
        if self._drag == "seek":
            self.seek.emit(self._seconds(x))
        elif self._drag:
            self.cuts.set_trim(**{self._drag: self._seconds(x)})
            self.trim_changed.emit()
            self.seek.emit(getattr(self.cuts, self._drag))
        else:
            self.setCursor(
                Qt.CursorShape.SizeHorCursor
                if self._handle_at(x)
                else Qt.CursorShape.PointingHandCursor
            )
        self.update()

    def mouseReleaseEvent(self, _event):
        self._drag = ""

    def keyPressEvent(self, event):
        step = {Qt.Key.Key_Left: -0.1, Qt.Key.Key_Right: 0.1}.get(event.key())
        if step is None:
            super().keyPressEvent(event)
        else:
            self.seek.emit(max(0.0, min(self.cuts.duration, self.playhead + step)))
