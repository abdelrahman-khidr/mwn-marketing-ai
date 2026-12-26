"""The Clip editor window: video, cuts, captions and sound for one clip (2.9.9).

This process is intentionally separate from the Tkinter application so Qt can
own its event loop and native Windows media backend without blocking Tk. The
separate Preview & trim window was removed in 2.9.10. Rebuilt in 2.9.57 with a
timeline (split, cut, trim) and a Sound tab (nasheed and volumes).
"""

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

# Pin the preview to Qt's timestamp-aware FFmpeg backend for consistent
# audio/video timing across supported Windows media configurations.
os.environ["QT_MEDIA_BACKEND"] = "ffmpeg"

import threading

from PySide6.QtCore import QObject, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QIcon,
    QKeySequence,
    QShortcut,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QSplitter,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import audio_mix, nasheeds, srt_edit
from .config import PROJECT_DIR
from .cuts import CutList
from .editor_widgets import Timeline, clock, icon, stylesheet_icons
from .progress import Progress
from .settings import current_theme, default_nasheed_volume
from .themes import palette, qt_stylesheet

# Where the user can get nasheeds that may be used in videos.
NASHEED_SITE = "https://aswati.co/vocals"


class _StdinReader(QObject):
    """Reads protocol lines from the main window on a thread; emits them in Qt."""

    message = Signal(dict)

    def start(self):
        self.pipe = self._private_pipe()
        threading.Thread(target=self._run, daemon=True).start()

    @staticmethod
    def _private_pipe():
        """Move the app's pipe away from standard input (2.9.58).

        On Windows, a library that loads (numpy) or a program that starts
        (FFmpeg) looks at standard input. While this thread waits for a line
        there, that look waits too, and the whole window froze.
        """
        pipe = os.fdopen(os.dup(0), encoding="utf-8", errors="replace")
        nothing = os.open(os.devnull, os.O_RDONLY)
        os.dup2(nothing, 0)
        os.close(nothing)
        if os.name == "nt":
            import ctypes
            import msvcrt

            set_handle = ctypes.windll.kernel32.SetStdHandle
            set_handle.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
            set_handle(0xFFFFFFF6, msvcrt.get_osfhandle(0))  # STD_INPUT_HANDLE
        return pipe

    def _run(self):
        for line in self.pipe:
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
    """Video, cuts, captions and sound for one clip in one window (2.9.9).

    The main app does the work (rendering, mixing, saving)
    and talks to this window over stdin/stdout lines (``srt_edit`` protocol):
    this window sends "save"; the app answers with "progress", "done" or
    "error". It sends "clip" once at the
    start: the clip's saved sound, what it is about, and nasheeds used nearby.

    The player always plays the speaker alone and a second player plays the
    nasheed made ready by ``audio_mix.build_stem``, so both volumes can be
    changed while listening.
    """

    worked = Signal(str, int, object, object)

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
        self._closing_ok = False
        self._reset_cuts = True
        self.cuts = CutList()
        self.saved_sound = audio_mix.normalized({})
        self.saved_zooms = self.zooms_chosen = False
        # Set by the app's first message. An app that was open during an update
        # never sends it and would misread this window's saves.
        self.connected = False
        self.nasheed_id, self.nasheed_start = "", 0
        self.library = []
        self.about, self.used = "", []
        self.match_note = ""
        self._tokens = {}
        self._loads = 0
        self.folder = Path(tempfile.mkdtemp(prefix="mwn-editor-"))
        self.worked.connect(self._work_done)
        theme = self.theme = palette(current_theme())
        self.highlight = QColor(theme["accent"])
        self.highlight.setAlpha(70)
        # Search matches: every match faint, the current one strong.
        self.match_color = QColor(theme["warn"])
        self.match_color.setAlpha(90)
        self.current_match_color = QColor(theme["warn"])
        self.current_match_color.setAlpha(200)
        self.setWindowTitle(f"Clip editor · {title}")
        self.resize(1360, 860)
        self.setMinimumSize(1100, 700)
        self.setStyleSheet(qt_stylesheet(current_theme(), stylesheet_icons(self.folder, theme)))

        self.audio = QAudioOutput(self)
        self.nasheed_audio = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.nasheed_player = QMediaPlayer(self)
        # Plays the nasheed alone, to find the place it should start from.
        self.listen_audio = QAudioOutput(self)
        self.listen_player = QMediaPlayer(self)
        self._listen_waiting = False
        self.stem_timer = QTimer(self, singleShot=True, interval=500)
        self.stem_timer.timeout.connect(self._prepare_nasheed)

        page = QWidget(self)
        self.setCentralWidget(page)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 14, 18, 12)
        layout.setSpacing(12)
        layout.addLayout(self._build_top(title))
        splitter = QSplitter(Qt.Orientation.Horizontal, page)
        splitter.setHandleWidth(14)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._build_video())
        splitter.addWidget(self._build_side())
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([800, 540])
        layout.addWidget(splitter, 1)
        self.status = QLabel("Loading video… 0%", page)
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.percent_timer = QTimer(self)
        self.percent_timer.setInterval(250)
        self.percent_timer.timeout.connect(self._show_percent)
        self._work_status("Loading video…", 2)
        self._build_shortcuts()

        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        self.nasheed_player.setAudioOutput(self.nasheed_audio)
        self.listen_player.setAudioOutput(self.listen_audio)
        self.listen_player.playbackStateChanged.connect(self._listen_changed)
        self.listen_player.mediaStatusChanged.connect(self._listen_loaded)
        self.player.positionChanged.connect(self._position_changed)
        self.player.durationChanged.connect(self._duration_changed)
        self.player.playbackStateChanged.connect(self._playback_changed)
        self.player.mediaStatusChanged.connect(self._media_status_changed)
        self.player.errorOccurred.connect(
            lambda _error, text: self._set_status(f"Playback error: {text}", warn=True)
        )
        self.editor.setPlainText(srt_text)
        self._set_volumes()
        self._refresh_library()
        self._load_media()

        self.reader = _StdinReader()
        self.reader.message.connect(self._on_message)
        self.reader.start()

    # ---- building the window
    def _button(self, text="", name="", shape="", tip="", run=None):
        button = QPushButton(text, self)
        if name:
            button.setObjectName(name)
        if shape:
            color = "on_accent" if name in ("play", "save") else "fg"
            button.setIcon(icon(shape, self.theme[color], self.theme["disabled_fg"]))
            button.setIconSize(QSize(18, 18))
        if tip:
            button.setToolTip(tip)
        button.setAccessibleName(text or tip.split("\n")[0].split(" (")[0])
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if run:
            button.clicked.connect(lambda _checked=False: run())
        return button

    def _label(self, text, name=""):
        label = QLabel(text, self)
        if name:
            label.setObjectName(name)
        return label

    @staticmethod
    def _card(name="card", margins=(14, 14, 14, 14)):
        card = QFrame()
        card.setObjectName(name)
        inside = QVBoxLayout(card)
        inside.setContentsMargins(*margins)
        inside.setSpacing(10)
        return card, inside

    def _build_top(self, title):
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self._label(title, "title"))
        self.length_chip = self._label("", "chip")
        row.addWidget(self.length_chip)
        row.addStretch(1)
        # Ticked by default, also for an older clip that has no zooms yet.
        self.zooms = QCheckBox("Zoom effect", self)
        self.zooms.setChecked(True)
        self.zooms.setToolTip(
            "On: saving makes the clip with cuts to a slightly closer picture and back,\n"
            "only in pauses and never during Arabic. Off: one steady picture.\n"
            "Saving only the sound never changes the picture."
        )
        self.zooms.clicked.connect(self._zooms_clicked)
        row.addWidget(self.zooms)
        # On (default): saving gives the captions a new random look. Off:
        # edits and trims keep the clip's current look (2.9.15).
        self.new_style = QCheckBox("New random caption style", self)
        self.new_style.setChecked(True)
        self.new_style.setToolTip(
            "On: saving captions or cuts makes the clip again with a new random caption style.\n"
            "Off: they keep the clip's current caption style.\n"
            "Saving only the sound never changes the captions."
        )
        self.new_style.toggled.connect(self._update_save_label)
        row.addWidget(self.new_style)
        self.close_button = self._button("Close", run=self.close)
        self.save_button = self._button("Save", "save", run=self._save)
        row.addWidget(self.close_button)
        row.addWidget(self.save_button)
        return row

    def _build_video(self):
        card, inside = self._card()
        self.video = QVideoWidget(card)
        self.video.setMinimumSize(300, 240)
        self.video.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        self.video.setStyleSheet(f"background: {self.theme['video_bg']};")
        inside.addWidget(self.video, 1)

        transport = QHBoxLayout()
        transport.setSpacing(6)
        self.time_label = self._label("00:00.0 / 00:00.0", "time")
        self.time_label.setMinimumWidth(150)
        transport.addWidget(self.time_label)
        transport.addStretch(1)
        transport.addWidget(
            self._button("", "icon", "back", "Back 2 seconds", lambda: self._nudge(-2.0))
        )
        self.play_button = self._button("", "play", "play", "Play (Space)", self._toggle_play)
        self.play_button.setFixedSize(40, 40)
        transport.addWidget(self.play_button)
        transport.addWidget(
            self._button("", "icon", "forward", "Forward 2 seconds", lambda: self._nudge(2.0))
        )
        transport.addStretch(1)
        self.speed = QComboBox(self)
        self.speed.setToolTip("Playing speed, in this window only")
        self.speed.setAccessibleName("Playing speed")
        for rate in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            self.speed.addItem(f"{rate:g}×", rate)
        self.speed.setCurrentIndex(2)
        self.speed.currentIndexChanged.connect(self._speed_changed)
        transport.addWidget(self.speed)
        self.mute = self._button("", "icon", "sound", "Mute, in this window only")
        self.mute.setCheckable(True)
        self.mute.toggled.connect(self._mute_changed)
        transport.addWidget(self.mute)
        inside.addLayout(transport)

        self.timeline = Timeline(self.cuts, self.theme, card)
        self.timeline.seek.connect(self._seek)
        self.timeline.selected.connect(lambda _index: self._refresh_cut_buttons())
        self.timeline.trim_changed.connect(self._cuts_changed)
        inside.addWidget(self.timeline)

        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.split_button = self._button(
            "Split", shape="split", tip="Split the clip at the playhead (S)", run=self._split
        )
        self.cut_button = self._button(
            "Cut out", shape="cut", tip="Leave the chosen part out of the clip (Delete)",
            run=self._toggle_part,
        )  # fmt: skip
        # Wide enough for both of its texts, so the row never jumps or clips.
        self.cut_button.setMinimumWidth(104)
        self.split_button.setMinimumWidth(84)
        self.undo_button = self._button("", "icon", "undo", "Undo (Ctrl+Z)", self._undo)
        self.redo_button = self._button("", "icon", "redo", "Redo (Ctrl+Y)", self._redo)
        for button in (self.split_button, self.cut_button, self.undo_button, self.redo_button):
            tools.addWidget(button)
        tools.addStretch(1)
        self.trim_start = self._time_box("Start of the clip", "start")
        self.trim_end = self._time_box("End of the clip", "end")
        for text, box, side in (("Start", self.trim_start, "start"), ("End", self.trim_end, "end")):
            tools.addWidget(self._label(text, "muted"))
            tools.addWidget(box)
            tools.addWidget(
                self._button(
                    "Set", tip=f"Make the playhead the {side} of the clip",
                    run=lambda side=side: self._trim(side, self._playhead()),
                )  # fmt: skip
            )
        inside.addLayout(tools)
        return card

    def _time_box(self, name, side):
        box = QDoubleSpinBox(self)
        # Without arrows: the arrow keys, the wheel and typing do the same.
        box.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        box.setDecimals(2)
        box.setSingleStep(0.1)
        box.setSuffix(" s")
        box.setFixedWidth(82)
        box.setKeyboardTracking(False)
        box.setAccessibleName(name)
        box.setToolTip(f"{name}, in seconds")
        box.valueChanged.connect(lambda value: self._trim(side, value))
        return box

    def _build_side(self):
        card, inside = self._card()
        tabs, tab_row = self._card("inset", (4, 4, 4, 4))
        row = QHBoxLayout()
        row.setSpacing(4)
        tab_row.addLayout(row)
        self.pages = QStackedWidget(card)
        self.tabs = []
        for number, text in enumerate(("Captions", "Sound")):
            tab = self._button(text, "tab", run=lambda number=number: self._show_page(number))
            tab.setCheckable(True)
            row.addWidget(tab, 1)
            self.tabs.append(tab)
        self.pages.addWidget(self._build_captions())
        self.pages.addWidget(self._build_sound())
        inside.addWidget(tabs)
        inside.addWidget(self.pages, 1)
        self._show_page(0)
        return card

    def _show_page(self, number):
        self.pages.setCurrentIndex(number)
        for index, tab in enumerate(self.tabs):
            tab.setChecked(index == number)

    def _build_captions(self):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        # Search the caption text (2.9.11): Enter = next, Shift+Enter = previous.
        search_row = QHBoxLayout()
        search_row.setSpacing(6)
        self.search = QLineEdit(page)
        self.search.setPlaceholderText("Search captions (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip(
            "Find caption lines with this text. Enter goes to the next match, "
            "Shift+Enter to the previous one. The video jumps to that caption."
        )
        self.search.textChanged.connect(self._search_changed)
        self.search.returnPressed.connect(lambda: self._step_match(1))
        self.match_label = self._label("", "muted")
        self.previous_match = self._button("Previous", run=lambda: self._step_match(-1))
        self.next_match = self._button("Next", run=lambda: self._step_match(1))
        search_row.addWidget(self.search, 1)
        for widget in (self.match_label, self.previous_match, self.next_match):
            search_row.addWidget(widget)
        column.addLayout(search_row)
        self.editor = CueEdit(page)
        self.editor.textChanged.connect(self._text_changed)
        self.editor.cue_double_clicked.connect(self._jump_to_cue)
        column.addWidget(self.editor, 1)
        cue_row = QHBoxLayout()
        cue_row.addWidget(
            self._button(
                "Play this caption",
                tip="Jump the video to the caption the cursor is in (or double-click it)",
                run=lambda: self._jump_to_cue(self.editor.textCursor().position()),
            )
        )
        cue_row.addStretch(1)
        column.addLayout(cue_row)
        return page

    def _build_sound(self):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)

        box, inside = self._card("inset")
        head = QHBoxLayout()
        head.addWidget(self._label("Volume", "section"))
        head.addStretch(1)
        self.levels_button = self._button(
            "Recommended",
            tip="Speaker as recorded, nasheed quiet behind them",
            run=self._recommended_levels,
        )
        head.addWidget(self.levels_button)
        inside.addLayout(head)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        self.speaker_volume, self.speaker_value = self._volume_row(
            grid, 0, "Speaker", 200, 100, "100% is the speaker as recorded"
        )
        self.nasheed_volume, self.nasheed_value = self._volume_row(
            grid, 1, "Nasheed", 100, audio_mix.RECOMMENDED,
            "50% is recommended. Even 100% stays below the speaker's normal loudness",
        )  # fmt: skip
        inside.addLayout(grid)
        self.level_note = self._label("", "muted")
        self.level_note.setWordWrap(True)
        inside.addWidget(self.level_note)
        column.addWidget(box)

        box, inside = self._card("inset")
        head = QHBoxLayout()
        self.nasheed_on = QCheckBox("Nasheed under this clip", self)
        self.nasheed_on.toggled.connect(self._nasheed_toggled)
        head.addWidget(self.nasheed_on)
        head.addStretch(1)
        self.shuffle_button = self._button(
            "Pick another", shape="shuffle",
            tip="A different nasheed that suits what is said in this clip",
            run=self._pick_another,
        )  # fmt: skip
        head.addWidget(self.shuffle_button)
        inside.addLayout(head)
        now = QHBoxLayout()
        self.now_title = self._label("", "section")
        self.now_title.setWordWrap(True)
        self.now_tone = self._label("", "chip")
        now.addWidget(self.now_title, 1)
        now.addWidget(self.now_tone)
        inside.addLayout(now)
        self.start_row = QWidget(self)
        row = QHBoxLayout(self.start_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        row.addWidget(self._label("Start from"))
        self.start_from = QSlider(Qt.Orientation.Horizontal, self)
        self.start_from.setPageStep(10)
        self.start_from.setToolTip("The part of the nasheed that the clip begins with")
        self.start_from.setAccessibleName("Start the nasheed from")
        self.start_from.valueChanged.connect(self._start_moved)
        row.addWidget(self.start_from, 1)
        self.start_value = self._label("0:00")
        self.start_value.setMinimumWidth(44)
        self.start_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.start_value)
        self.listen_button = self._button("Listen", shape="play", run=self._listen)
        self.listen_button.setToolTip("Play only the nasheed, from this place")
        row.addWidget(self.listen_button)
        inside.addWidget(self.start_row)
        self.now_note = self._label("", "muted")
        self.now_note.setWordWrap(True)
        inside.addWidget(self.now_note)
        column.addWidget(box)

        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(self._label("Library", "section"))
        head.addStretch(1)
        self.tone_filter = QComboBox(self)
        self.tone_filter.setAccessibleName("Show nasheeds of this tone")
        self.tone_filter.setFixedWidth(132)
        self.tone_filter.addItem("All tones", "")
        for tone, text in nasheeds.TONES.items():
            self.tone_filter.addItem(text, tone)
        self.tone_filter.currentIndexChanged.connect(lambda _index: self._show_library())
        head.addWidget(self.tone_filter)
        self.add_button = self._button(
            "Add nasheeds…", shape="add", tip="Add sound files, or a ZIP with sound files",
            run=self._add_nasheeds,
        )  # fmt: skip
        head.addWidget(self.add_button)
        column.addLayout(head)
        self.nasheed_list = QListWidget(page)
        self.nasheed_list.setAccessibleName("Nasheed library")
        self.nasheed_list.itemClicked.connect(self._nasheed_clicked)
        self.nasheed_list.itemActivated.connect(self._nasheed_clicked)
        self.nasheed_list.currentItemChanged.connect(lambda *_items: self._refresh_library_row())
        column.addWidget(self.nasheed_list, 1)
        self.empty_note = QLabel(
            "Your library is empty. Add nasheeds you may use in your videos. "
            f'<a href="{NASHEED_SITE}" style="color:{self.theme["highlight_fg"]}">Aswati</a> '
            "offers a free pack of voice-only ones for videos: download its ZIP, then add it here. "
            "Each nasheed is sorted by tone on this PC.",
            page,
        )
        self.empty_note.setObjectName("muted")
        self.empty_note.setWordWrap(True)
        self.empty_note.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.empty_note.linkActivated.connect(lambda url: QDesktopServices.openUrl(QUrl(url)))
        column.addWidget(self.empty_note, 1)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.remove_button = self._button(
            "", "icon", "remove", "Remove the selected nasheed from the library", self._remove_nasheed
        )
        row.addStretch(1)
        row.addWidget(self.remove_button)
        column.addLayout(row)
        return page

    def _volume_row(self, grid, row, text, highest, value, tip):
        slider = QSlider(Qt.Orientation.Horizontal, self)
        slider.setRange(0, highest)
        slider.setValue(value)
        slider.setPageStep(10)
        slider.setToolTip(tip)
        slider.setAccessibleName(f"{text} volume")
        slider.valueChanged.connect(lambda _value: self._sound_changed())
        shown = self._label(f"{value}%")
        shown.setMinimumWidth(44)
        grid.setRowMinimumHeight(row, 26)
        shown.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(self._label(text), row, 0)
        grid.addWidget(slider, row, 1)
        grid.addWidget(shown, row, 2)
        return slider, shown

    def _build_shortcuts(self):
        for keys in ("Shift+Return", "Shift+Enter"):
            backwards = QShortcut(QKeySequence(keys), self.search, lambda: self._step_match(-1))
            # Only in the search box: Shift+Enter in the captions stays a line break.
            backwards.setContext(Qt.ShortcutContext.WidgetShortcut)
        # While typing, the text boxes take the plain keys before these do.
        for keys, run in (
            (QKeySequence.StandardKey.Find, self._focus_search),
            ("F3", lambda: self._step_match(1)),
            ("Shift+F3", lambda: self._step_match(-1)),
            ("Space", self._space),
            ("S", self._split),
            ("Delete", self._toggle_part),
            ("Ctrl+Z", self._undo),
            ("Ctrl+Y", self._redo),
            ("Ctrl+S", self._save),
        ):
            QShortcut(QKeySequence(keys), self, run)

    def _space(self):
        """Space plays, unless it should press the button that has the focus."""
        focused = self.focusWidget()
        if isinstance(focused, QAbstractButton) and focused is not self.play_button:
            focused.click()
        else:
            self._toggle_play()

    # ---- work in the background
    def _work(self, key, job):
        """Run ``job`` in a thread; only the newest result per key is used."""
        token = self._tokens[key] = self._tokens.get(key, 0) + 1

        def run():
            result = error = None
            try:
                result = job(token)
            except Exception as exc:
                error = exc
            try:
                self.worked.emit(key, token, result, error)
            except (RuntimeError, TypeError):
                pass  # the window was closed meanwhile

        threading.Thread(target=run, daemon=True).start()

    def _work_done(self, key, token, result, error):
        if token != self._tokens.get(key):
            return
        if key == "peaks" and not error:
            self.timeline.peaks = result
            self.timeline.update()
        elif key == "stem":
            if error:
                self._set_status(f"The nasheed could not be played: {error}", warn=True)
                return
            self.nasheed_player.setSource(QUrl.fromLocalFile(str(result)))
            self._follow_nasheed(force=True)
            self._refresh_now()
        elif key == "library":
            self.library = result or []
            self._show_library()
            self._refresh_now()
            self._sound_changed(rebuild=True)
        elif key == "add":
            self.add_button.setEnabled(True)
            if error:
                self._set_status(f"The nasheeds could not be added: {error}", warn=True)
                return
            added, failed = result["added"], result["failed"]
            text = f"Added {len(added)} nasheed{'s' if len(added) != 1 else ''}."
            if failed:
                text += " Not added: " + "; ".join(failed[:3])
                text += f"; and {len(failed) - 3} more." if len(failed) > 3 else "."
            self._set_status(text, warn=bool(failed))
            self._refresh_library()

    # ---- protocol
    @staticmethod
    def _send(payload):
        sys.stdout.write(srt_edit.encode_message(payload))
        sys.stdout.flush()

    def _on_message(self, payload):
        kind = payload.get("type")
        if kind == "clip":
            self.connected = True
            self.about = str(payload.get("about") or "")
            self.used = list(payload.get("used") or [])
            self._show_sound(payload.get("sound"))
            self._show_zooms(payload.get("zooms"), payload.get("zoom_effect", True))
        elif kind == "progress":
            self._set_status(payload.get("message", "Working…"))
        elif kind == "done":
            srt_text = payload.get("srt")
            if srt_text is not None:
                self.original_srt = srt_text
                self.editor.setPlainText(srt_text)
            self._set_busy(False)
            self._autoplay = self._saving and self._saving_new_style
            self._saving_new_style = False
            if "sound" in payload:
                self._show_sound(payload["sound"])
            if "zooms" in payload:
                self._show_zooms(payload["zooms"], payload.get("zoom_effect", True))
            self._load_media(reset_cuts=True)
            self._update_save_label()
            message = payload.get("message", "Saved.")
            warning = bool(payload.get("warning"))
            self._set_status(message, warn=warning)
            if self._saving:
                self._saving = False
                kind = QMessageBox.Icon.Warning if warning else QMessageBox.Icon.Information
                self._popup("Clip saved", message, kind)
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

    def _show_zooms(self, on, ticked):
        self.saved_zooms, self.zooms_chosen = bool(on), False
        self.zooms.setChecked(bool(ticked))
        self._update_save_label()

    def _zooms_clicked(self):
        self.zooms_chosen = True
        self._update_save_label()

    # ---- media
    def _load_media(self, reset_cuts=False):
        self._reset_cuts = self._reset_cuts or reset_cuts
        self.player.setSource(QUrl())
        self._loads += 1
        folder = self.folder / f"clip-{self._loads}"
        folder.mkdir()
        try:
            self.playing = audio_mix.clean_media(self.media_path, folder)
        except Exception as exc:
            self.playing = self.media_path
            self._set_status(f"The clip plays with its saved sound: {exc}", warn=True)
        self.player.setSource(QUrl.fromLocalFile(str(self.playing)))
        media = self.playing
        self._work("peaks", lambda _token: audio_mix.peaks(media))
        self.stem_timer.start()

    def _release_media(self):
        """Let go of the clip file so the app can replace it."""
        for player in (self.player, self.nasheed_player, self.listen_player):
            player.stop()
            player.setSource(QUrl())

    def _playhead(self):
        return self.player.position() / 1000.0

    def _show_time(self, seconds):
        self.time_label.setText(f"{clock(seconds)} / {clock(self.cuts.duration)}")

    def _position_changed(self, milliseconds):
        seconds = milliseconds / 1000.0
        playing = self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        if playing and self.cuts.duration:
            # Playing shows the clip as it will be saved: jump over what is cut.
            goes_on = self.cuts.next_kept(seconds)
            if goes_on is None:
                self.player.pause()
            elif goes_on > seconds + 0.02:
                self.player.setPosition(int(goes_on * 1000) + 1)
                return
        self.timeline.set_playhead(seconds)
        self._show_time(seconds)
        self._show_active_cue(seconds)
        self._refresh_cut_buttons()
        self._follow_nasheed()

    def _seek(self, seconds):
        self.player.setPosition(int(seconds * 1000))
        self._follow_nasheed(force=True)

    def _nudge(self, seconds):
        self._seek(max(0.0, min(self.cuts.duration, self._playhead() + seconds)))

    def _duration_changed(self, milliseconds):
        if milliseconds <= 0:
            return
        duration = milliseconds / 1000.0
        if self._reset_cuts or (
            abs(duration - self.cuts.duration) > 0.01 and not self.cuts.can_undo
        ):
            self.cuts.reset(duration)
            self.timeline.part = -1
            self._reset_cuts = False
        self._cuts_changed(rebuild=False)
        self._show_time(self._playhead())

    def _media_status_changed(self, status):
        if status == QMediaPlayer.MediaStatus.LoadedMedia and self._autoplay:
            # Show the new caption style straight away, from the start.
            self._autoplay = False
            self.player.setPosition(0)
            self.player.play()
        if status == QMediaPlayer.MediaStatus.LoadedMedia and not self.busy:
            if self.status.text().startswith("Loading video…"):
                self._set_status(
                    "Split at the playhead, choose a part on the timeline and cut it out. "
                    "Double-click a caption to play it."
                )
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self._autoplay = False
            self._set_status("This clip could not be played.", warn=True)

    def _toggle_play(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            return
        if self.cuts.next_kept(self._playhead()) is None and self.cuts.keep_ranges():
            self.player.setPosition(int(self.cuts.keep_ranges()[0][0] * 1000))
        self.player.play()

    def _playback_changed(self, state):
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        if playing:
            self.listen_player.stop()
        self.play_button.setIcon(icon("pause" if playing else "play", self.theme["on_accent"]))
        self.play_button.setToolTip("Pause (Space)" if playing else "Play (Space)")
        self.play_button.setAccessibleName("Pause" if playing else "Play")
        self._follow_nasheed(force=True)

    def _speed_changed(self):
        for player in (self.player, self.nasheed_player):
            player.setPlaybackRate(float(self.speed.currentData()))

    def _mute_changed(self, muted):
        self.audio.setMuted(muted)
        self.nasheed_audio.setMuted(muted)
        self.listen_audio.setMuted(muted)
        self.mute.setIcon(icon("muted" if muted else "sound", self.theme["fg"]))
        self.mute.setAccessibleName("Unmute" if muted else "Mute")

    def _follow_nasheed(self, force=False):
        """Keep the nasheed at the same moment as the video."""
        player = self.nasheed_player
        if player.source().isEmpty():
            return
        wanted = int(self.cuts.to_output(self._playhead()) * 1000)
        if force or abs(player.position() - wanted) > 300:
            player.setPosition(wanted)
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            if player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                player.play()
        else:
            player.pause()

    # ---- splitting, cutting and trimming
    def _cuts_changed(self, rebuild=True):
        cuts = self.cuts
        for box, value in ((self.trim_start, cuts.start), (self.trim_end, cuts.end)):
            box.blockSignals(True)
            box.setRange(0.0, cuts.duration)
            box.setValue(value)
            box.blockSignals(False)
        kept = cuts.kept_seconds()
        self.length_chip.setText(
            f"{kept:.1f} s"
            if abs(kept - cuts.duration) < 0.05
            else f"{kept:.1f} s of {cuts.duration:.1f} s"
        )
        self.timeline.part = min(self.timeline.part, len(cuts.removed) - 1)
        self.timeline.update()
        self._refresh_cut_buttons()
        self._update_save_label()
        if rebuild:
            self.stem_timer.start()

    def _refresh_cut_buttons(self):
        cuts, part = self.cuts, self.timeline.part
        ready = not self.busy
        self.split_button.setEnabled(ready and cuts.can_split(self._playhead()))
        gone = 0 <= part < len(cuts.removed) and cuts.removed[part]
        text = "Put back" if gone else "Cut out"
        if self.cut_button.text() != text:
            self.cut_button.setText(text)
            self.cut_button.setAccessibleName(text)
            shape = "restore" if gone else "cut"
            self.cut_button.setIcon(icon(shape, self.theme["fg"], self.theme["disabled_fg"]))
        self.cut_button.setEnabled(ready and len(cuts.removed) > 1 and cuts.can_toggle(part))
        self.undo_button.setEnabled(ready and cuts.can_undo)
        self.redo_button.setEnabled(ready and cuts.can_redo)

    def _split(self):
        if self.busy or not self.cuts.split(self._playhead()):
            return
        # The part after the split is usually the one to look at next.
        self.timeline.part = self.cuts.part_at(self._playhead() + 0.001)
        self._cuts_changed(rebuild=False)

    def _toggle_part(self):
        if self.busy or len(self.cuts.removed) < 2:
            return
        if self.cuts.toggle(self.timeline.part):
            self._cuts_changed()

    def _undo(self):
        if not self.busy and self.cuts.undo():
            self._cuts_changed()

    def _redo(self):
        if not self.busy and self.cuts.redo():
            self._cuts_changed()

    def _trim(self, side, seconds):
        if self.busy:
            return
        self.cuts.remember()
        self.cuts.set_trim(**{side: seconds})
        self._cuts_changed()

    # ---- sound
    def _sound(self):
        """The choices on the Sound tab, as they are saved with the clip."""
        return audio_mix.normalized(
            {
                "speaker": self.speaker_volume.value(),
                "nasheed": self.nasheed_id if self.nasheed_on.isChecked() else "",
                "volume": self.nasheed_volume.value(),
                "start": self.nasheed_start,
            }
        )

    def _show_sound(self, sound):
        """Show a clip's saved sound; this is also what "changed" is measured from."""
        self.saved_sound = audio_mix.normalized(sound)
        if self.saved_sound["nasheed"]:
            self.nasheed_id = self.saved_sound["nasheed"]
            self.nasheed_start = self.saved_sound["start"]
        self.match_note = ""
        for widget, value in (
            (self.speaker_volume, self.saved_sound["speaker"]),
            (
                self.nasheed_volume,
                # Not chosen yet: the default from Setup, Nasheeds.
                self.saved_sound["volume"]
                if self.saved_sound["nasheed"]
                else default_nasheed_volume(),
            ),
            (self.nasheed_on, bool(self.saved_sound["nasheed"])),
        ):
            widget.blockSignals(True)
            widget.setValue(value) if isinstance(widget, QSlider) else widget.setChecked(value)
            widget.blockSignals(False)
        self._show_library()
        self._sound_changed(rebuild=True)

    def _set_volumes(self):
        # Half of full volume is "as recorded", so 200% can be heard here too.
        sound = self._sound()
        self.audio.setVolume(audio_mix.speaker_gain(sound["speaker"]) / 2)
        self.nasheed_audio.setVolume(audio_mix.nasheed_gain(sound["volume"]) / 2)

    def _sound_changed(self, rebuild=False):
        self._set_volumes()
        self.speaker_value.setText(f"{self.speaker_volume.value()}%")
        self.nasheed_value.setText(f"{self.nasheed_volume.value()}%")
        on = bool(self._sound()["nasheed"])
        self.nasheed_volume.setEnabled(on and not self.busy)
        gap = audio_mix.below_speaker_db(self._sound())
        close = gap is not None and gap < 10
        self.level_note.setObjectName("warn" if close else "muted")
        self._restyle(self.level_note)
        self.level_note.setText(
            "The nasheed may cover the speaker's words. Lower it, or raise the speaker."
            if close
            else "The nasheed is quieter while the speaker talks and rises a little in the pauses."
        )
        self._refresh_now()
        self._update_save_label()
        if rebuild:
            self.stem_timer.start()

    def _recommended_levels(self):
        self.speaker_volume.setValue(100)
        self.nasheed_volume.setValue(audio_mix.RECOMMENDED)

    def _start_moved(self, seconds):
        self.nasheed_start = seconds
        if self.listen_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.listen_player.setPosition(seconds * 1000)
        self._sound_changed(rebuild=True)

    def _listen(self):
        """Play the nasheed by itself from the chosen place, or stop it."""
        player, track = self.listen_player, self._track()
        if player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            player.stop()
        elif track is not None:
            self.player.pause()
            # It can only jump to a place once the file is loaded. Stopping gives
            # the same "loaded" message, which must not start it again.
            player.setSource(QUrl())
            self._listen_waiting = True
            player.setSource(QUrl.fromLocalFile(str(track["path"])))

    def _listen_loaded(self, status):
        if status == QMediaPlayer.MediaStatus.LoadedMedia and self._listen_waiting:
            self._listen_waiting = False
            self.listen_player.setPosition(self.nasheed_start * 1000)
            self.listen_player.play()
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self._set_status("This nasheed could not be played.", warn=True)

    def _listen_changed(self, state):
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.listen_button.setText("Stop" if playing else "Listen")
        self.listen_button.setAccessibleName("Stop" if playing else "Listen")
        self.listen_button.setIcon(
            icon("pause" if playing else "play", self.theme["fg"], self.theme["disabled_fg"])
        )

    def _show_start(self, track):
        """The slider for the nasheed that is under the clip, as long as that nasheed is."""
        self.start_row.setVisible(track is not None)
        if track is None:
            self.listen_player.stop()
            return
        self.start_from.blockSignals(True)
        self.start_from.setRange(0, max(0, int(track["seconds"]) - 5))
        self.start_from.setValue(self.nasheed_start)
        self.start_from.blockSignals(False)
        self.start_value.setText(f"{self.nasheed_start // 60}:{self.nasheed_start % 60:02}")
        self.start_from.setEnabled(not self.busy)
        self.listen_button.setEnabled(not self.busy)

    def _track(self):
        return next((item for item in self.library if item["id"] == self.nasheed_id), None)

    def _nasheed_toggled(self, on):
        if on and self._track() is None:
            self._pick_another()
            if self._track() is None:
                self.nasheed_on.blockSignals(True)
                self.nasheed_on.setChecked(False)
                self.nasheed_on.blockSignals(False)
                self._set_status("Add nasheeds to your library first.", warn=True)
                return
        self._sound_changed(rebuild=True)

    def _pick_another(self):
        """A random nasheed in the tone that suits what is said in the clip."""
        kept = self.cuts.keep_ranges()
        said = " ".join(
            cue["text"]
            for cue in self.cues
            if not kept or any(a < cue["end"] and cue["start"] < b for a, b in kept)
        )
        match = nasheeds.clip_tone(said, self.about, self.cuts.kept_seconds())
        chosen = nasheeds.pick(self.library, match["tone"], self.used, self.nasheed_id)
        if chosen is None:
            return
        wanted = nasheeds.TONES[match["tone"]].lower()
        note = f"This clip suits {'a' if wanted[0] not in 'aeiou' else 'an'} {wanted} nasheed"
        if match["words"]:
            note += ": it mentions " + ", ".join(f"“{word}”" for word in match["words"])
        note += "."
        if chosen["tone"] != match["tone"]:
            note += " Your library has none, so this is the closest."
        self._use(chosen["id"], note)

    def _use(self, nasheed_id, note=""):
        self.listen_player.stop()
        if nasheed_id != self.nasheed_id:
            self.nasheed_start = 0
        self.nasheed_id, self.match_note = nasheed_id, note
        self.nasheed_on.blockSignals(True)
        self.nasheed_on.setChecked(True)
        self.nasheed_on.blockSignals(False)
        self._select_in_list(nasheed_id)
        self._sound_changed(rebuild=True)

    def _prepare_nasheed(self):
        """Make the nasheed ready for the clip as it is cut now, then play along."""
        sound, track = self._sound(), self._track()
        self._tokens["stem"] = self._tokens.get("stem", 0) + 1
        if self.busy:
            return
        ranges = self.cuts.keep_ranges()
        if not sound["nasheed"] or track is None or not ranges or self.player.source().isEmpty():
            self.nasheed_player.stop()
            self.nasheed_player.setSource(QUrl())
            return
        media, folder = self.playing, self.folder
        self._work(
            "stem",
            lambda token: audio_mix.build_stem(
                media, track, folder / f"nasheed-{token}.wav", ranges, sound["start"]
            ),
        )

    # ---- the nasheed library
    def _refresh_library(self):
        self._work("library", lambda _token: nasheeds.library())

    def _show_library(self):
        wanted, chosen = self.tone_filter.currentData(), self._selected_id()
        self.nasheed_list.blockSignals(True)
        self.nasheed_list.clear()
        for item in self.library:
            if wanted and item["tone"] != wanted:
                continue
            length = int(item["seconds"])
            row = QListWidgetItem(
                f"{item['title']}\n{nasheeds.TONES[item['tone']]}  ·  {length // 60}:{length % 60:02}"
            )
            row.setData(Qt.ItemDataRole.UserRole, item["id"])
            self.nasheed_list.addItem(row)
        self.nasheed_list.blockSignals(False)
        self._select_in_list(chosen or self.nasheed_id)
        empty = not self.library
        self.empty_note.setVisible(empty)
        self.nasheed_list.setVisible(not empty)
        self._refresh_library_row()

    def _select_in_list(self, nasheed_id):
        for row in range(self.nasheed_list.count()):
            if self.nasheed_list.item(row).data(Qt.ItemDataRole.UserRole) == nasheed_id:
                self.nasheed_list.setCurrentRow(row)
                self.nasheed_list.scrollToItem(self.nasheed_list.item(row))
                return
        self.nasheed_list.setCurrentRow(-1)

    def _selected_id(self):
        row = self.nasheed_list.currentItem()
        return row.data(Qt.ItemDataRole.UserRole) if row else ""

    def _refresh_library_row(self):
        chosen = next((item for item in self.library if item["id"] == self._selected_id()), None)
        for widget in (self.remove_button, self.tone_filter):
            widget.setVisible(bool(self.library))
        self.remove_button.setEnabled(chosen is not None and not self.busy)

    def _refresh_now(self):
        """The line that says which nasheed is under the clip, and why."""
        track, on = self._track(), self.nasheed_on.isChecked()
        shown = on and track is not None
        self.now_title.setVisible(on)
        self.now_tone.setVisible(shown)
        self._show_start(track if shown else None)
        if shown:
            self.now_title.setText(track["title"])
            self.now_tone.setText(nasheeds.TONES[track["tone"]])
            note = self.match_note
        elif on:
            self.now_title.setText(nasheeds.title_of(self.nasheed_id))
            note = "This nasheed is no longer in your library. Pick another one."
        else:
            note = "Turn it on and the app picks one that suits this clip." if self.library else ""
        self.now_note.setText(note)
        self.now_note.setVisible(bool(note))
        ready = bool(self.library) and not self.busy
        self.shuffle_button.setEnabled(ready)
        self.nasheed_on.setEnabled((ready or on) and not self.busy)

    def _nasheed_clicked(self, row):
        chosen = row.data(Qt.ItemDataRole.UserRole)
        if not self.busy and (chosen != self.nasheed_id or not self.nasheed_on.isChecked()):
            self._use(chosen, "Your choice.")

    def _add_nasheeds(self):
        kinds = " ".join(f"*{ending}" for ending in (*nasheeds.SOUND_FILES, ".zip"))
        paths, _kind = QFileDialog.getOpenFileNames(
            self, "Add nasheeds", str(Path.home() / "Downloads"), f"Nasheeds ({kinds})"
        )
        if not paths:
            return
        self.add_button.setEnabled(False)
        progress = self._work_status("Adding the nasheeds and listening to their tone…", 4)
        self._work("add", lambda _token: nasheeds.add(paths, progress.report))

    def _remove_nasheed(self):
        chosen = next((item for item in self.library if item["id"] == self._selected_id()), None)
        if chosen is None:
            return
        answer = QMessageBox.question(
            self,
            "Remove nasheed",
            f"Delete “{chosen['title']}” from the app's library?\n\n"
            "Clips that already have it keep their sound.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        for player in (self.nasheed_player, self.listen_player):
            player.stop()
            player.setSource(QUrl())
        nasheeds.remove(chosen["id"])
        self._refresh_library()

    # ---- captions
    def _text_changed(self):
        self.cues = srt_edit.parse_cues(self.editor.toPlainText())
        self.active_cue = None
        # Keep the search results in step with the edits, without jumping.
        self._find_matches(keep_position=True)
        self._show_active_cue(self._playhead())
        self._update_save_label()
        self.stem_timer.start()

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
        duration = self.cuts.duration
        ranges = self.cuts.keep_ranges() or [(0.0, duration)]
        return srt_edit.plan_clip_edit(
            self.original_srt,
            self.editor.toPlainText(),
            duration,
            ranges[0][0],
            ranges[-1][1],
            self.new_style.isChecked(),
            self._sound() != self.saved_sound,
            len(ranges) > 1,
            self.saved_zooms,
            self.zooms.isChecked() != self.saved_zooms,
            self.zooms_chosen,
        )

    def _update_save_label(self):
        plan = self._plan()
        cut = "cuts" if len(self.cuts.keep_ranges()) > 1 else "trim"
        if plan["action"] == "render":
            if plan["captions_changed"]:
                text = "Save captions"
            elif plan["trimmed"]:
                text = f"Save {cut} in a new style" if plan["new_style"] else f"Save {cut}"
            elif plan["new_style"]:
                text = "Apply a new caption style"
            else:
                text = "Add zoom effect" if self.zooms.isChecked() else "Remove zoom effect"
        else:
            text = {"trim": f"Save {cut}", "sound": "Save sound", "none": "Save"}[plan["action"]]
        if plan["sound_changed"] and plan["action"] in ("render", "trim"):
            text = "Save changes"
        self.save_button.setText(text)
        self.save_button.setAccessibleName(text)
        self.save_button.setEnabled(
            not self.busy and plan["action"] != "none" and self.cuts.duration > 0
        )

    def _set_busy(self, busy):
        self.busy = busy
        self.editor.setReadOnly(busy)
        for widget in (
            self.close_button,
            self.zooms,
            self.trim_start,
            self.trim_end,
            self.speaker_volume,
            self.levels_button,
            self.add_button,
            self.timeline,
            self.nasheed_list,
        ):
            widget.setEnabled(not busy)
        self._refresh_cut_buttons()
        self._refresh_library_row()
        self._sound_changed()

    @staticmethod
    def _restyle(widget):
        """Apply the stylesheet rule for the widget's new object name."""
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def _work_status(self, text, seconds):
        """Show ``text`` with a percentage until the next message replaces it."""
        self.percent_of, self.percent = text, Progress(seconds)
        self._set_status(f"{text} 0%")
        self.percent_timer.start()
        return self.percent

    def _show_percent(self):
        self.status.setText(f"{self.percent_of} {self.percent.value()}%")

    def _set_status(self, text, warn=False):
        self.percent_timer.stop()
        self.status.setObjectName("warn" if warn else "status")
        self._restyle(self.status)
        self.status.setText(text)

    def _save(self):
        plan = self._plan()
        if self.busy or plan["action"] == "none" or self.cuts.duration <= 0:
            return
        if not self.connected:
            self._set_status(
                "The app was updated while it was open. Close it, start it again and edit this "
                "clip there. Nothing was saved.",
                warn=True,
            )
            return
        sound = self._sound()
        if plan["sound_changed"] and sound["nasheed"] and self._track() is None:
            self._set_status("This nasheed is no longer in your library. Pick another one.", True)
            return
        duration = self.cuts.duration
        problems = srt_edit.timing_problems(self.cues, duration)
        if plan["captions_changed"] and problems:
            self._set_status("Fix the caption times first: " + "; ".join(problems[:3]), warn=True)
            return
        self._set_busy(True)
        self._saving = True
        self._saving_new_style = plan["action"] == "render" and plan["new_style"]
        self._work_status("Saving…", 4)
        # The app replaces the clip file: the player must let go of it first.
        self._release_media()
        self._send(
            {
                "type": "save",
                "srt": self.editor.toPlainText(),
                "ranges": self.cuts.keep_ranges(),
                "duration": duration,
                "new_style": self.new_style.isChecked(),
                "zooms": self.zooms.isChecked(),
                "zooms_chosen": self.zooms_chosen,
                "sound": sound,
            }
        )

    def closeEvent(self, event):
        if self.busy and not self._closing_ok:
            self._set_status("Wait until saving has finished.", warn=True)
            event.ignore()
            return
        plan = self._plan()
        # Only real edits count: a box that was ticked already is not a change.
        if not self._closing_ok and (
            plan["captions_changed"]
            or plan["trimmed"]
            or plan["sound_changed"]
            or (plan["zooms_changed"] and self.zooms_chosen)
        ):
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
        shutil.rmtree(self.folder, ignore_errors=True)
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
