"""The Clip editor window: video, trim and captions for one clip (2.9.9).

This process is intentionally separate from the Tkinter application so Qt can
own its event loop and native Windows media backend without blocking Tk. The
separate Preview & trim window was removed in 2.9.10.
"""

import argparse
import os
import sys
from pathlib import Path

# Pin the preview to Qt's timestamp-aware FFmpeg backend for consistent
# audio/video timing across supported Windows media configurations.
os.environ["QT_MEDIA_BACKEND"] = "ffmpeg"

import threading

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QShortcut, QTextCharFormat, QTextCursor
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import srt_edit
from .config import PROJECT_DIR
from .settings import current_theme
from .themes import palette, qt_stylesheet


class _StdinReader(QObject):
    """Reads protocol lines from the main window on a thread; emits them in Qt."""

    message = Signal(dict)

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        for line in sys.stdin:
            payload = srt_edit.decode_message(line)
            if payload is not None:
                self.message.emit(payload)
        # The main window closed the pipe (it exited): close the editor too.
        self.message.emit({"type": "close"})


class CueEdit(QPlainTextEdit):
    """The caption text; a double-click jumps the video to that caption."""

    cue_double_clicked = Signal(int)

    def mouseDoubleClickEvent(self, event):
        super().mouseDoubleClickEvent(event)
        self.cue_double_clicked.emit(self.textCursor().position())


class ClipEditor(QMainWindow):
    """Video, trim and caption editing for one clip in one window (2.9.9).

    The main app does the work (Whisper re-transcription, rendering, saving)
    and talks to this window over stdin/stdout lines (``srt_edit`` protocol):
    this window sends "retranscribe" and "save"; the app answers with
    "progress", "captions", "done" or "error".
    """

    def __init__(self, media_path, srt_text, title):
        super().__init__()
        self.media_path = Path(media_path).resolve()
        self.original_srt = srt_text
        self.cues = []
        self.active_cue = None
        self.matches = []
        self.match_index = -1
        self.busy = False
        # True from pressing Save until the app answers "done" or "error".
        self._saving = False
        # Set by a save that re-renders in a new caption style: the reloaded
        # clip then plays by itself to show the new look (2.9.18).
        self._saving_new_style = False
        self._autoplay = False
        self._seeking = False
        self._closing_ok = False
        theme = palette(current_theme())
        self.highlight = QColor(theme["accent"])
        self.highlight.setAlpha(70)
        # Search matches: every match faint, the current one strong.
        self.match_color = QColor(theme["warn"])
        self.match_color.setAlpha(90)
        self.current_match_color = QColor(theme["warn"])
        self.current_match_color.setAlpha(200)
        self.setWindowTitle(f"Clip editor · {title}")
        self.resize(1360, 860)
        self.setMinimumSize(980, 620)
        self.setStyleSheet(qt_stylesheet(current_theme()))

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.setCentralWidget(splitter)

        # ---- left: video, live caption, transport, trim
        left = QWidget(splitter)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(16, 14, 8, 14)
        left_layout.setSpacing(8)
        heading = QLabel("VIDEO & TRIM", left)
        heading.setObjectName("section")
        left_layout.addWidget(heading)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(0.8)
        self.video = QVideoWidget(left)
        self.video.setMinimumSize(300, 400)
        self.video.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        self.video.setStyleSheet(f"background: {theme['video_bg']};")
        left_layout.addWidget(self.video, 1)
        # The caption strip under the video was removed in 2.9.12: the
        # caption at the playhead is highlighted in the text on the right.

        timeline_row = QHBoxLayout()
        self.time_label = QLabel("00:00.0 / 00:00.0", left)
        self.timeline = QSlider(Qt.Orientation.Horizontal, left)
        self.timeline.sliderPressed.connect(lambda: setattr(self, "_seeking", True))
        self.timeline.sliderMoved.connect(self._show_time)
        self.timeline.sliderReleased.connect(self._seek_from_slider)
        timeline_row.addWidget(self.time_label)
        timeline_row.addWidget(self.timeline, 1)
        left_layout.addLayout(timeline_row)

        transport = QHBoxLayout()
        self.play_button = QPushButton("Play", left)
        self.play_button.clicked.connect(self._toggle_play)
        back = QPushButton("−2 s", left)
        back.clicked.connect(lambda: self._nudge(-2000))
        forward = QPushButton("+2 s", left)
        forward.clicked.connect(lambda: self._nudge(2000))
        transport.addWidget(self.play_button)
        transport.addWidget(back)
        transport.addWidget(forward)
        transport.addStretch(1)
        transport.addWidget(QLabel("Speed", left))
        self.speed = QComboBox(left)
        for rate in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            self.speed.addItem(f"{rate:g}×", rate)
        self.speed.setCurrentIndex(2)
        self.speed.currentIndexChanged.connect(
            lambda: self.player.setPlaybackRate(float(self.speed.currentData()))
        )
        transport.addWidget(self.speed)
        self.mute = QCheckBox("Mute", left)
        self.mute.toggled.connect(self.audio.setMuted)
        transport.addWidget(self.mute)
        left_layout.addLayout(transport)

        trim_row = QHBoxLayout()
        trim_row.addWidget(QLabel("Trim start", left))
        self.trim_start = QDoubleSpinBox(left)
        self.trim_start.setDecimals(2)
        self.trim_start.setSuffix(" s")
        trim_row.addWidget(self.trim_start)
        set_start = QPushButton("At playhead", left)
        set_start.clicked.connect(lambda: self.trim_start.setValue(self._playhead()))
        trim_row.addWidget(set_start)
        trim_row.addSpacing(12)
        trim_row.addWidget(QLabel("Trim end", left))
        self.trim_end = QDoubleSpinBox(left)
        self.trim_end.setDecimals(2)
        self.trim_end.setSuffix(" s")
        trim_row.addWidget(self.trim_end)
        set_end = QPushButton("At playhead", left)
        set_end.clicked.connect(lambda: self.trim_end.setValue(self._playhead()))
        trim_row.addWidget(set_end)
        trim_row.addStretch(1)
        left_layout.addLayout(trim_row)
        self.trim_start.valueChanged.connect(self._update_save_label)
        self.trim_end.valueChanged.connect(self._update_save_label)

        # ---- right: captions and their buttons
        right = QWidget(splitter)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 14, 16, 14)
        right_layout.setSpacing(8)
        heading = QLabel("CAPTIONS", right)
        heading.setObjectName("section")
        right_layout.addWidget(heading)
        cue_row = QHBoxLayout()
        self.retranscribe_button = QPushButton("Re-transcribe", right)
        self.retranscribe_button.setToolTip(
            "Transcribe this clip again with Whisper and replace the captions below."
        )
        self.retranscribe_button.clicked.connect(self._retranscribe)
        jump = QPushButton("Play this caption", right)
        jump.setToolTip("Jump the video to the caption the cursor is in (or double-click it).")
        jump.clicked.connect(lambda: self._jump_to_cue(self.editor.textCursor().position()))
        # "Caption start/end = playhead" were removed in 2.9.12: times are
        # edited in the text.
        for button in (self.retranscribe_button, jump):
            cue_row.addWidget(button)
        cue_row.addStretch(1)
        right_layout.addLayout(cue_row)
        # Search the caption text (2.9.11): Enter = next, Shift+Enter = previous.
        search_row = QHBoxLayout()
        self.search = QLineEdit(right)
        self.search.setPlaceholderText("Search captions…  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip(
            "Find caption lines with this text. Enter goes to the next match, "
            "Shift+Enter to the previous one. The video jumps to that caption."
        )
        self.search.textChanged.connect(self._search_changed)
        self.search.returnPressed.connect(lambda: self._step_match(1))
        for keys in ("Shift+Return", "Shift+Enter"):
            backwards = QShortcut(QKeySequence(keys), self.search, lambda: self._step_match(-1))
            # Only in the search box: Shift+Enter in the captions stays a line break.
            backwards.setContext(Qt.ShortcutContext.WidgetShortcut)
        QShortcut(QKeySequence.StandardKey.Find, self, self._focus_search)
        QShortcut(QKeySequence("F3"), self, lambda: self._step_match(1))
        QShortcut(QKeySequence("Shift+F3"), self, lambda: self._step_match(-1))
        self.previous_match = QPushButton("Previous", right)
        self.previous_match.clicked.connect(lambda: self._step_match(-1))
        self.next_match = QPushButton("Next", right)
        self.next_match.clicked.connect(lambda: self._step_match(1))
        self.match_label = QLabel("", right)
        self.match_label.setObjectName("status")
        self.match_label.setMinimumWidth(90)
        search_row.addWidget(self.search, 1)
        search_row.addWidget(self.match_label)
        search_row.addWidget(self.previous_match)
        search_row.addWidget(self.next_match)
        right_layout.addLayout(search_row)
        self.editor = CueEdit(right)
        self.editor.setPlainText(srt_text)
        self.editor.textChanged.connect(self._text_changed)
        self.editor.cue_double_clicked.connect(self._jump_to_cue)
        right_layout.addWidget(self.editor, 1)
        self.status = QLabel("Loading video…", right)
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        right_layout.addWidget(self.status)
        footer = QHBoxLayout()
        # On (default): saving gives the captions a new random look. Off:
        # edits and trims keep the clip's current look (2.9.15).
        self.new_style = QCheckBox("New random caption style", right)
        self.new_style.setChecked(True)
        self.new_style.setToolTip(
            "On: saving re-renders the clip with a new random caption style.\n"
            "Off: your caption edits and trim keep the clip's current caption style."
        )
        self.new_style.toggled.connect(self._update_save_label)
        footer.addWidget(self.new_style)
        footer.addStretch(1)
        self.close_button = QPushButton("Close", right)
        self.close_button.clicked.connect(self.close)
        self.save_button = QPushButton("Save", right)
        self.save_button.setObjectName("save")
        self.save_button.clicked.connect(self._save)
        footer.addWidget(self.close_button)
        footer.addWidget(self.save_button)
        right_layout.addLayout(footer)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([600, 760])

        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        self.player.positionChanged.connect(self._position_changed)
        self.player.durationChanged.connect(self._duration_changed)
        self.player.playbackStateChanged.connect(
            lambda state: self.play_button.setText(
                "Pause" if state == QMediaPlayer.PlaybackState.PlayingState else "Play"
            )
        )
        self.player.mediaStatusChanged.connect(self._media_status_changed)
        self.player.errorOccurred.connect(
            lambda _error, text: self._set_status(f"Playback error: {text}", warn=True)
        )
        self._text_changed()
        self._load_media()

        self.reader = _StdinReader()
        self.reader.message.connect(self._on_message)
        self.reader.start()

    # ---- protocol
    @staticmethod
    def _send(payload):
        sys.stdout.write(srt_edit.encode_message(payload))
        sys.stdout.flush()

    def _on_message(self, payload):
        kind = payload.get("type")
        if kind == "progress":
            self._set_status(payload.get("message", "Working…"))
        elif kind == "captions":
            self.editor.setPlainText(payload.get("srt", ""))
            self._set_busy(False)
            self._set_status(payload.get("message", "New captions are in. Review, then save."))
        elif kind == "done":
            srt_text = payload.get("srt")
            if srt_text is not None:
                self.original_srt = srt_text
                self.editor.setPlainText(srt_text)
            self._set_busy(False)
            self._autoplay = self._saving and self._saving_new_style
            self._saving_new_style = False
            self._load_media(reset_trim=True)
            self._update_save_label()
            message = payload.get("message", "Saved.")
            self._set_status(message)
            if self._saving:
                self._saving = False
                self._popup("Clip saved", message, QMessageBox.Icon.Information)
        elif kind == "error":
            self._set_busy(False)
            self._saving_new_style = False
            if self._saving:
                self._saving = False
                self._popup(
                    "Clip not saved",
                    payload.get("message", "Something went wrong."),
                    QMessageBox.Icon.Warning,
                )
            if self.player.source().isEmpty():
                self._load_media()
            self._set_status(payload.get("message", "Something went wrong."), warn=True)
        elif kind == "close":
            self._closing_ok = True
            self.close()

    def _popup(self, title, text, icon):
        """Tell the user how a save ended (2.9.17), without blocking the window:
        progress and the reloaded video keep coming while it is open."""
        box = QMessageBox(icon, title, text, QMessageBox.StandardButton.Ok, self)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    # ---- media
    def _load_media(self, reset_trim=False):
        self._reset_trim = reset_trim or not self.trim_end.value()
        self.player.setSource(QUrl())
        self.player.setSource(QUrl.fromLocalFile(str(self.media_path)))

    def _release_media(self):
        """Let go of the clip file so the app can replace it."""
        self.player.stop()
        self.player.setSource(QUrl())

    def _playhead(self):
        return self.player.position() / 1000.0

    @staticmethod
    def _clock(milliseconds):
        tenths = max(0, int(milliseconds // 100))
        return f"{tenths // 600:02}:{(tenths // 10) % 60:02}.{tenths % 10}"

    def _show_time(self, milliseconds):
        self.time_label.setText(
            f"{self._clock(milliseconds)} / {self._clock(self.player.duration())}"
        )

    def _position_changed(self, milliseconds):
        if not self._seeking:
            self.timeline.setValue(milliseconds)
        self._show_time(milliseconds)
        self._show_active_cue(milliseconds / 1000.0)

    def _seek_from_slider(self):
        self.player.setPosition(self.timeline.value())
        self._seeking = False

    def _nudge(self, milliseconds):
        self.player.setPosition(
            max(0, min(self.player.duration(), self.player.position() + milliseconds))
        )

    def _duration_changed(self, milliseconds):
        if milliseconds <= 0:
            return
        self.timeline.setRange(0, milliseconds)
        duration = milliseconds / 1000.0
        for box in (self.trim_start, self.trim_end):
            box.setRange(0.0, duration)
        if self._reset_trim:
            self.trim_start.setValue(0.0)
            self.trim_end.setValue(duration)
            self._reset_trim = False
        self._show_time(self.player.position())
        self._update_save_label()

    def _media_status_changed(self, status):
        if status == QMediaPlayer.MediaStatus.LoadedMedia and self._autoplay:
            # Show the new caption style straight away, from the start.
            self._autoplay = False
            self.player.setPosition(0)
            self.player.play()
        if status == QMediaPlayer.MediaStatus.LoadedMedia and not self.busy:
            self._set_status(
                "Edit captions on the right, set a trim on the left, then press Save. "
                "Double-click a caption to play it."
            )
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self._autoplay = False
            self._set_status("This clip could not be played.", warn=True)

    def _toggle_play(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    # ---- captions
    def _text_changed(self):
        self.cues = srt_edit.parse_cues(self.editor.toPlainText())
        self.active_cue = None
        # Keep the search results in step with the edits, without jumping.
        self._find_matches(keep_position=True)
        self._show_active_cue(self._playhead())
        self._update_save_label()

    def _show_active_cue(self, seconds):
        index = srt_edit.cue_at(self.cues, seconds)
        if index == self.active_cue:
            return
        self.active_cue = index
        self._apply_highlights()

    def _selection(self, start, end, color):
        selection = QTextEdit.ExtraSelection()
        fmt = QTextCharFormat()
        fmt.setBackground(color)
        selection.format = fmt
        cursor = self.editor.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        selection.cursor = cursor
        return selection

    def _apply_highlights(self):
        """The caption under the playhead, then every search match on top."""
        selections = []
        if self.active_cue is not None and self.active_cue < len(self.cues):
            cue = self.cues[self.active_cue]
            selections.append(self._selection(cue["block_start"], cue["block_end"], self.highlight))
        for number, match in enumerate(self.matches):
            color = self.current_match_color if number == self.match_index else self.match_color
            selections.append(self._selection(match["start"], match["end"], color))
        self.editor.setExtraSelections(selections)

    # ---- caption search (2.9.11)
    def _focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def _find_matches(self, keep_position=False):
        if not hasattr(self, "search"):
            return
        previous = (
            self.matches[self.match_index]["start"]
            if keep_position and 0 <= self.match_index < len(self.matches)
            else None
        )
        self.matches = srt_edit.find_in_captions(
            self.editor.toPlainText(), self.search.text(), self.cues
        )
        if not self.matches:
            self.match_index = -1
        elif previous is None:
            self.match_index = 0
        else:
            # The match at or after where the current one was.
            self.match_index = next(
                (i for i, match in enumerate(self.matches) if match["start"] >= previous),
                len(self.matches) - 1,
            )
        self._show_match_count()

    def _show_match_count(self):
        query = self.search.text().strip()
        if not query:
            text = ""
        elif not self.matches:
            text = "No matches"
        else:
            text = f"{self.match_index + 1} of {len(self.matches)}"
        self.match_label.setText(text)
        for button in (self.previous_match, self.next_match):
            button.setEnabled(len(self.matches) > 1)

    def _search_changed(self):
        self._find_matches()
        if self.matches:
            self._go_to_match()
        else:
            self._apply_highlights()

    def _step_match(self, step):
        if not self.matches:
            return
        self.match_index = (self.match_index + step) % len(self.matches)
        self._show_match_count()
        self._go_to_match()

    def _go_to_match(self):
        """Show the current match in the captions and move the video to its caption."""
        match = self.matches[self.match_index]
        cursor = self.editor.textCursor()
        cursor.setPosition(match["start"])
        cursor.setPosition(match["end"], QTextCursor.MoveMode.KeepAnchor)
        self.editor.setTextCursor(cursor)
        self.editor.centerCursor()
        if self.player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
            self.player.setPosition(int(self.cues[match["cue"]]["start"] * 1000) + 1)
        self._apply_highlights()

    def _jump_to_cue(self, position):
        index = srt_edit.cue_at_position(self.cues, position)
        if index is None:
            return
        self.player.setPosition(int(self.cues[index]["start"] * 1000) + 1)
        self.player.play()

    # ---- actions
    def _plan(self):
        duration = self.player.duration() / 1000.0 or self.trim_end.value()
        return srt_edit.plan_clip_edit(
            self.original_srt,
            self.editor.toPlainText(),
            duration,
            self.trim_start.value(),
            self.trim_end.value(),
            self._new_style(),
        )

    def _new_style(self):
        box = getattr(self, "new_style", None)
        return True if box is None else box.isChecked()

    def _update_save_label(self):
        if not hasattr(self, "save_button"):
            return
        plan = self._plan()
        if plan["action"] == "render":
            if plan["captions_changed"]:
                text = "Save captions and re-render"
            elif plan["trimmed"]:
                text = "Save trim and re-render"
            else:
                text = "Re-render in a new style"
        else:
            text = {"trim": "Save trim", "none": "Save"}[plan["action"]]
        self.save_button.setText(text)
        self.save_button.setEnabled(not self.busy and plan["action"] != "none")

    def _set_busy(self, busy):
        self.busy = busy
        self.editor.setReadOnly(busy)
        self.retranscribe_button.setEnabled(not busy)
        self.close_button.setEnabled(not busy)
        self._update_save_label()

    def _set_status(self, text, warn=False):
        self.status.setObjectName("warn" if warn else "status")
        # Re-apply the stylesheet rule for the new object name.
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setText(text)

    def _retranscribe(self):
        if self.editor.toPlainText().strip() != self.original_srt.strip():
            answer = QMessageBox.question(
                self,
                "Re-transcribe",
                "Re-transcribing replaces the captions you edited. Continue?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._set_busy(True)
        self._set_status("Re-transcribing this clip with Whisper…")
        self._send({"type": "retranscribe"})

    def _save(self):
        plan = self._plan()
        if plan["action"] == "none":
            return
        left, right = self.trim_start.value(), self.trim_end.value()
        if right - left < 1.0:
            self._set_status("Keep at least one second between trim start and end.", warn=True)
            return
        duration = self.player.duration() / 1000.0 or right
        problems = srt_edit.timing_problems(self.cues, duration)
        if plan["captions_changed"] and problems:
            self._set_status("Fix the caption times first: " + "; ".join(problems[:3]), warn=True)
            return
        self._set_busy(True)
        self._saving = True
        self._saving_new_style = plan["action"] == "render" and plan["new_style"]
        self._set_status("Saving…")
        # The app replaces the clip file: the player must let go of it first.
        self._release_media()
        self._send(
            {
                "type": "save",
                "action": plan["action"],
                "srt": self.editor.toPlainText(),
                "trim_start": left,
                "trim_end": right,
                "duration": duration,
                "new_style": self._new_style(),
            }
        )

    def closeEvent(self, event):
        if self.busy and not self._closing_ok:
            self._set_status("Wait until saving or re-transcribing has finished.", warn=True)
            event.ignore()
            return
        plan = self._plan()
        # Only real edits count: the ticked style checkbox alone is not a change.
        if not self._closing_ok and (plan["captions_changed"] or plan["trimmed"]):
            answer = QMessageBox.question(
                self, "Close clip editor", "Close without saving your changes?"
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self._release_media()
        self.player.setVideoOutput(None)
        self.audio.setMuted(True)
        if not self._closing_ok:
            self._send({"type": "closed"})
        event.accept()
        QApplication.instance().quit()


def _app_identity(app):
    """Share the main app's taskbar identity and logo."""
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MWN.MarketingAI")
    except Exception:
        pass
    logo = PROJECT_DIR / "logo.png"
    if logo.is_file():
        app.setWindowIcon(QIcon(str(logo)))


def editor_main(args):
    # The pipe carries UTF-8 protocol lines both ways.
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    app = QApplication(sys.argv[:1])
    _app_identity(app)
    srt_text = Path(args.srt).read_text(encoding="utf-8-sig", errors="replace")
    window = ClipEditor(args.media, srt_text, args.title or Path(args.media).stem)
    # Opens maximized (2.9.13): on a laptop screen the video and captions need
    # all the room. Restoring the window brings back its 1360×860 size.
    window.showMaximized()
    window.raise_()
    window.activateWindow()
    return app.exec()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--media", required=True)
    parser.add_argument("--srt", required=True)
    parser.add_argument("--title", default="")
    # Kept so older launch lines still parse; the Clip editor is the only mode
    # since the separate Preview & trim window was removed (2.9.10).
    parser.add_argument("--edit", action="store_true")
    args = parser.parse_args()
    if not Path(args.media).is_file() or not Path(args.srt).is_file():
        sys.stdout.write(
            srt_edit.encode_message(
                {"type": "fatal", "message": "The clip or its captions file is missing."}
            )
        )
        return 2
    return editor_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
