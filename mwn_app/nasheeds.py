"""The nasheed library: files, their tone, and which one suits a clip (2.9.57).

Everything here runs on this PC and uses no AI: the tone comes from measuring
the sound (pace, brightness, major or minor) and from words in the title, and
the match comes from word lists applied to the clip's own captions. Both are
rules of thumb, so the user can change a nasheed's tone and pick another one.

The files live in ``nasheeds/`` next to the app and are never uploaded: most
licences allow using a nasheed in a video but not passing the file on.
"""

from __future__ import annotations

import json
import random
import re
import shutil
import subprocess
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from .config import PROJECT_DIR
from .utilities import write_json_atomic

NASHEED_DIR = PROJECT_DIR / "nasheeds"
INDEX = "library.json"
SOUND_FILES = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".wma")
MAX_FILE_BYTES = 300_000_000
ANALYSIS_VERSION = 2
ANALYSIS_RATE = 11_025
ANALYSIS_SECONDS = 180

# The four corners of "lively or quiet" and "bright or grave".
TONES = {
    "cheerful": "Cheerful",
    "motivating": "Motivating",
    "calm": "Calm",
    "reflective": "Reflective",
}
# When a tone has no nasheed: the nearest ones first.
NEAREST = {
    "cheerful": ("motivating", "calm", "reflective"),
    "motivating": ("cheerful", "reflective", "calm"),
    "calm": ("reflective", "cheerful", "motivating"),
    "reflective": ("calm", "motivating", "cheerful"),
}

# Word beginnings in a nasheed's title.
TITLE_WORDS = {
    "cheerful": "joy happy happi cheer celebrat eid wedding smile fun bright children kids فرح عيد سعاد",
    "motivating": "motivat victor march determin strong strength power epic rise rising courage "
    "brave hero energ focus steady نصر عزم همة",
    "calm": "peace seren calm gentle soft relax tranquil morning sleep quiet ambient dawn sunset breeze dhikr سكين هدوء",
    "reflective": "reflect contemplat sad tear griev sorrow emotion heartfelt farewell death "
    "repent long lonel حزن دموع وداع توبة",
}
# Word beginnings in what the speaker says.
CLIP_WORDS = {
    "cheerful": "joy happy happi celebrat eid smil laugh glad paradise jannah wedding marri gift humor "
    "generos generous beautiful bless reward love الجنة فرح",
    "motivating": "communit unit unif organiz build built striv struggl action change chang "
    "strength strong victor together leader courage effort responsib youth succe progress grow "
    "institution endowment work goal establish",
    "calm": "patien peace tranquil calm trust tawakkul remembr dhikr grateful gratitude content "
    "pray prayer salah mercy merciful ease kind gentle parent mother father neighbor health heal "
    "صبر رحمة سلام",
    "reflective": "death dying died grave hereafter akhirah judgment repent tawbah forgiv sin sins "
    "tear cry crying cried grief griev loss lost hunger hungry oppress hardship suffer sick ill "
    "regret intention soul mortal losing illness pain sad fear hell accountab الموت القبر توبة",
}


def _words(text: str) -> tuple[str, ...]:
    return tuple(text.split())


_TITLE = {tone: _words(words) for tone, words in TITLE_WORDS.items()}
_CLIP = {tone: _words(words) for tone, words in CLIP_WORDS.items()}
# Said in most lectures whatever the subject, so they count for less.
_COMMON = ("communit", "work", "leader", "action", "change", "chang", "pray", "love", "reward")
# Short stems that would match unrelated longer words must match exactly.
_EXACT = {"sin", "sins", "ill", "cry", "sad", "fun", "eid", "love", "work", "goal", "tear", "long"}


def _hits(text: str, stems: dict[str, tuple[str, ...]]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {tone: [] for tone in TONES}
    for word in re.findall(r"[^\W\d_]+", str(text).lower()):
        bare = word[2:] if word.startswith("ال") and len(word) > 4 else word
        for tone, beginnings in stems.items():
            for stem in beginnings:
                match = word == stem if stem in _EXACT else (
                    word.startswith(stem) or bare.startswith(stem)
                )
                if match:
                    found[tone].append(word)
                    break
    return found


# ---------- reading sound ----------
def run_ffmpeg(args: list[str], timeout: int = 180) -> subprocess.CompletedProcess:
    from imageio_ffmpeg import get_ffmpeg_exe

    return subprocess.run(
        [get_ffmpeg_exe(), "-hide_banner", "-nostdin", *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def decode(path, rate: int, channels: int = 1, filters: str = "", seconds: float = 0):
    """The sound of a file as numbers from -1 to 1, one row per moment."""
    import numpy as np

    result = run_ffmpeg(
        [
            "-loglevel", "error", "-i", str(path),
            *(["-t", f"{seconds:.3f}"] if seconds else []),
            "-vn", *(["-af", filters] if filters else []),
            "-ac", str(channels), "-ar", str(rate), "-f", "f32le", "pipe:1",
        ]
    )  # fmt: skip
    sound = np.frombuffer(result.stdout[: len(result.stdout) // 4 * 4], dtype=np.float32)
    if not sound.size:
        raise ValueError("no sound could be read from this file")
    return sound[: sound.size // channels * channels].reshape(-1, channels)


def loudness(path) -> float:
    """How loud a file sounds overall, in LUFS (the broadcast measure)."""
    result = run_ffmpeg(["-i", str(path), "-vn", "-af", "ebur128", "-f", "null", "-"])
    values = re.findall(r"\bI:\s*(-?[0-9.]+) LUFS", result.stderr.decode("utf-8", "replace"))
    if not values:
        raise ValueError(f"The loudness of {Path(path).name} could not be measured.")
    return max(-60.0, float(values[-1]))


# ---------- tone ----------
_MAJOR = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)
_MINOR = (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)


def _note_starts(sound, rate: int) -> int:
    """How many new notes or syllables: rises that stand out from the second around them."""
    import numpy as np

    size, hop = 1024, 256
    window = np.hanning(size).astype(np.float32)
    starts = np.arange(0, sound.size - size, hop)
    flux, previous = [], None
    for first in range(0, len(starts), 1024):
        block = np.stack([sound[s : s + size] for s in starts[first : first + 1024]]) * window
        logs = np.log1p(np.abs(np.fft.rfft(block, axis=1)) * 5)
        joined = logs if previous is None else np.vstack([previous, logs])
        flux.append(np.maximum(0, np.diff(joined, axis=0)).mean(axis=1))
        previous = logs[-1:]
    rises = np.convolve(np.concatenate(flux), np.ones(3) / 3, mode="same")
    second = int(rate / hop) | 1
    around = np.ones(second) / second
    mean = np.convolve(rises, around, mode="same")
    spread = np.sqrt(np.maximum(0, np.convolve(rises**2, around, mode="same") - mean**2))
    enough = np.maximum(mean + 0.8 * spread, 0.04 * rises.max())
    reach = int(rate / hop * 0.1)
    count, last = 0, -reach - 1
    for step in range(1, len(rises) - 1):
        near = rises[max(0, step - reach) : step + reach + 1]
        if step - last > reach and rises[step] > enough[step] and rises[step] >= near.max():
            count, last = count + 1, step
    return count


def measure(sound, rate: int = ANALYSIS_RATE) -> dict[str, float]:
    """Pace, brightness and major/minor of a mono sound.

    ``onsets``: new notes or syllables per second. ``brightness``: centre of the
    spectrum in Hz. ``major``: from about -0.5 (clearly minor) to 0.5 (major).
    """
    import numpy as np

    sound = np.asarray(sound, dtype=np.float32).reshape(-1)
    size, hop = 4096, 512
    if sound.size < size * 2:
        raise ValueError("This sound is too short to use as a nasheed.")
    window = np.hanning(size).astype(np.float32)
    starts = np.arange(0, sound.size - size, hop)
    freqs = np.fft.rfftfreq(size, 1 / rate)
    notes = (freqs > 80) & (freqs < 1500)
    pitch = np.round(12 * np.log2(freqs[notes] / 440.0) + 69).astype(int) % 12
    chroma = np.zeros(12)
    centre, weight = 0.0, 0.0
    for first in range(0, len(starts), 256):
        block = np.stack([sound[s : s + size] for s in starts[first : first + 256]]) * window
        spectrum = np.abs(np.fft.rfft(block, axis=1))
        power = spectrum**2
        total = float(power.sum())
        centre += float((power * freqs).sum())
        weight += total
        for step in range(12):
            chroma[step] += float(spectrum[:, notes][:, pitch == step].sum())
    if weight <= 1e-9:
        raise ValueError("This file is silent.")
    onsets = _note_starts(sound, rate) / (sound.size / rate)

    def best(profile):
        return max(np.corrcoef(np.roll(profile, key), chroma)[0, 1] for key in range(12))

    return {
        "onsets": round(onsets, 2),
        "brightness": round(centre / weight, 0),
        "major": round(float(best(_MAJOR) - best(_MINOR)), 3),
    }


def tone_from(features: dict[str, float], title: str = "") -> str:
    """The tone from the measured sound and the title's words.

    A clear word in the title ("Happy…", "Victory…") decides, as the measurements
    can't hear what a nasheed is about. They settle the rest, and titles that name
    two tones.
    """
    lively = (features.get("onsets", 0) - 2.3) / 0.8 + (features.get("brightness", 0) - 270) / 1800
    bright = features.get("major", 0) * 4 + lively * 0.25
    lively, bright = (max(-1.0, min(1.0, value)) for value in (lively, bright))
    # Centred on 18 real vocals-only nasheeds (2.9.63).
    scores = {
        "cheerful": lively + bright,
        "motivating": lively - bright * 0.6,
        "calm": bright * 0.6 - lively,
        "reflective": -lively - bright,
    }
    named = {tone: len(words) for tone, words in _hits(title, _TITLE).items()}
    most = max(named.values())
    scores = {tone: score for tone, score in scores.items() if named[tone] == most}
    return max(scores, key=lambda tone: scores[tone])


# ---------- the library ----------
def _load() -> dict[str, dict[str, Any]]:
    try:
        saved = json.loads((NASHEED_DIR / INDEX).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    items = saved.get("nasheeds") if isinstance(saved, dict) else None
    return {k: v for k, v in items.items() if isinstance(v, dict)} if isinstance(items, dict) else {}


def _store(name: str, item: dict[str, Any] | None) -> None:
    """Change one entry; the file is read again first, as two editors may be open."""
    items = _load()
    if item is None:
        items.pop(name, None)
    else:
        items[name] = item
    NASHEED_DIR.mkdir(parents=True, exist_ok=True)
    write_json_atomic(NASHEED_DIR / INDEX, {"nasheeds": items})


def title_of(name: str) -> str:
    title = re.sub(r"[_\s]+", " ", Path(name).stem).strip()
    return re.sub(r"^\d{1,3}\s*[-.)]?\s+", "", title) or title


def files() -> list[Path]:
    try:
        found = [
            path
            for path in NASHEED_DIR.iterdir()
            if path.is_file() and path.suffix.lower() in SOUND_FILES
        ]
    except OSError:
        return []
    return sorted(found, key=lambda path: title_of(path.name).lower())


def analyse(path: Path) -> dict[str, Any]:
    sound = decode(path, ANALYSIS_RATE, seconds=ANALYSIS_SECONDS)
    features = measure(sound)
    length = re.search(
        r"Duration: (\d+):(\d+):([\d.]+)",
        run_ffmpeg(["-i", str(path)]).stderr.decode("utf-8", "replace"),
    )
    seconds = (
        int(length[1]) * 3600 + int(length[2]) * 60 + float(length[3])
        if length
        else len(sound) / ANALYSIS_RATE
    )
    title = title_of(path.name)
    return {
        "title": title,
        "tone": tone_from(features, title),
        "tone_by": "app",
        "seconds": round(seconds, 1),
        "lufs": loudness(path),
        "features": features,
        "size": path.stat().st_size,
        "version": ANALYSIS_VERSION,
    }


def library(progress=None) -> list[dict[str, Any]]:
    """Every usable nasheed. Files put in the folder by hand are measured here."""
    known, result = _load(), []
    for path in files():
        item = known.get(path.name)
        try:
            fresh = item and item["size"] == path.stat().st_size and item["tone"] in TONES
            if not fresh or item.get("version") != ANALYSIS_VERSION:
                if progress:
                    progress(f"Listening to {title_of(path.name)}…")
                chosen = item.get("tone") if item and item.get("tone_by") == "you" else None
                source = {k: item[k] for k in ("source", "page") if k in item} if item else {}
                item = {**analyse(path), **source}
                if chosen in TONES:
                    item.update(tone=chosen, tone_by="you")
                _store(path.name, item)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            continue  # not a readable sound file
        result.append({"id": path.name, "path": str(path), **item})
    return result


def find(name: str) -> dict[str, Any] | None:
    return next((item for item in library() if item["id"] == name), None)


def set_tone(name: str, tone: str) -> None:
    item = _load().get(name)
    if item and tone in TONES:
        _store(name, {**item, "tone": tone, "tone_by": "you"})


def remove(name: str) -> None:
    path = NASHEED_DIR / Path(name).name
    path.unlink(missing_ok=True)
    _store(path.name, None)


def _free_name(name: str) -> Path:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", name).strip(" .") or "Nasheed.mp3"
    stem, suffix = Path(clean).stem[:80], Path(clean).suffix.lower()
    target, number = NASHEED_DIR / f"{stem}{suffix}", 2
    while target.exists():
        target, number = NASHEED_DIR / f"{stem} {number}{suffix}", number + 1
    return target


def _sounds(archive: zipfile.ZipFile) -> list[tuple[str, zipfile.ZipInfo]]:
    """The sound files inside a ZIP, with their plain names."""
    found = []
    for entry in archive.infolist():
        inside = PurePosixPath(entry.filename.replace("\\", "/"))
        if (
            not entry.is_dir()
            and inside.suffix.lower() in SOUND_FILES
            and not inside.name.startswith("._")
        ):
            found.append((inside.name, entry))
    return found


def _count(paths) -> int:
    total = 0
    for path in map(Path, paths):
        try:
            if path.suffix.lower() == ".zip":
                with zipfile.ZipFile(path) as archive:
                    total += len(_sounds(archive))
            else:
                total += 1
        except (OSError, zipfile.BadZipFile):
            pass  # reported when it is added
    return total


def add(paths, progress=None) -> dict[str, list[str]]:
    """Copy sound files, or the sound files inside ZIPs, into the library.

    ``progress(done, total)`` counts the files, before each one."""
    total = _count(paths) if progress else 0
    begun = 0
    added: list[str] = []
    failed: list[str] = []
    NASHEED_DIR.mkdir(parents=True, exist_ok=True)

    def take(name, size, open_source):
        nonlocal begun
        if progress:
            progress(begun, total)
        begun += 1
        if size > MAX_FILE_BYTES:
            failed.append(f"{name}: the file is too large")
            return
        if any(
            p.stat().st_size == size and title_of(p.name) == title_of(name) for p in files()
        ):
            failed.append(f"{name}: already in the library")
            return
        target = _free_name(name)
        try:
            with open_source() as source, target.open("wb") as copy:
                shutil.copyfileobj(source, copy)
            _store(target.name, analyse(target))
            added.append(target.name)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            target.unlink(missing_ok=True)
            failed.append(f"{name}: {exc}")

    for path in map(Path, paths):
        try:
            if path.suffix.lower() == ".zip":
                with zipfile.ZipFile(path) as archive:
                    for name, entry in _sounds(archive):
                        take(name, entry.file_size, lambda e=entry: archive.open(e))
            elif path.suffix.lower() in SOUND_FILES:
                take(path.name, path.stat().st_size, lambda p=path: p.open("rb"))
            else:
                failed.append(f"{path.name}: not a sound file")
        except (OSError, zipfile.BadZipFile) as exc:
            failed.append(f"{path.name}: {exc}")
    return {"added": added, "failed": failed}


# ---------- matching ----------
def clip_tone(captions: str, about: str = "", seconds: float = 0) -> dict[str, Any]:
    """The tone that suits a clip, and the words that decided it.

    ``about`` is the clip's summary, title and story; its words count three
    times, because they name the point rather than an example along the way.
    """
    said, point = _hits(captions, _CLIP), _hits(about, _CLIP)
    scores, reasons = {}, {}
    for tone in TONES:
        words = point[tone] * 3 + said[tone]
        # Repeating one word counts less each time.
        worth = {
            word: min(3, words.count(word)) ** 0.7 * (0.5 if word.startswith(_COMMON) else 1)
            for word in set(words)
        }
        scores[tone] = sum(worth.values())
        reasons[tone] = sorted(worth, key=lambda word: (-worth[word], word))[:3]
    pace = len(str(captions).split()) / seconds if seconds > 5 else 0
    if not any(scores.values()):
        pace = 0  # nothing to go on: calm is the safest
    if pace > 3.0:
        scores["motivating"] += 0.6
    elif 0 < pace < 1.9:
        scores["calm"] += 0.3
        scores["reflective"] += 0.3
    best = max(scores, key=lambda tone: scores[tone])
    if scores[best] <= 0:
        best = "calm"
    return {"tone": best, "words": reasons[best], "scores": scores}


def pick(items, tone: str, avoid=(), current: str = "", choose=random.choice):
    """A random nasheed in ``tone``, or in the nearest tone that has any.

    Never the current one when there is another, and one that the project's
    other clips don't use yet when possible.
    """
    others = [item for item in items if item["id"] != current] or list(items)
    for wanted in (tone, *NEAREST.get(tone, ())):
        matching = [item for item in others if item["tone"] == wanted]
        if matching:
            return choose([item for item in matching if item["id"] not in set(avoid)] or matching)
    return None
