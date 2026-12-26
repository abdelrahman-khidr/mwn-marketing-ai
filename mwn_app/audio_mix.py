"""A clip's sound: the speaker, and a nasheed under them (2.9.57).

The speaker's untouched sound is kept beside a mixed clip as
``<clip>.speech.m4a``. Every change of volume or nasheed starts from it, so
nothing is mixed twice and the nasheed can always be taken out again. The
picture is copied, not made again, so saving a sound change takes seconds.

``build_stem`` makes the nasheed ready for one clip: matched to the speaker's
loudness, and a little lower while they speak.
The editor plays that same file, so what is heard there is what is saved.
"""

from __future__ import annotations

import os
import re
import wave
from pathlib import Path
from typing import Any

from . import nasheeds
from .settings import default_nasheed_volume

STEM_RATE = 48_000
SPEECH_RATE = 16_000
FRAME = 0.05  # seconds per volume step
# At the top of the slider a nasheed is still this much quieter than the
# speaker, so it can't drown them. The middle, the recommended level, is 18 dB
# below: heard, but clearly behind the voice.
LOUDEST_DB = -6.0
STEP_DB = 0.24
RECOMMENDED = 50
# In the speaker's pauses the nasheed comes up by this much.
PAUSE_LIFT_DB = 4.0
SOFTER = "highpass=f=110,equalizer=f=2600:t=o:w=1.6:g=-4"  # room for the voice

DEFAULT_SOUND: dict[str, Any] = {
    "speaker": 100,
    "nasheed": "",
    "volume": RECOMMENDED,
    "start": 0,  # the second of the nasheed the clip begins with (2.11.4)
}


def normalized(sound: Any) -> dict[str, Any]:
    """A clip's saved sound choices with every value present and in range."""
    sound = sound if isinstance(sound, dict) else {}

    def number(key, highest):
        try:
            return max(0, min(highest, int(round(float(sound.get(key, DEFAULT_SOUND[key]))))))
        except (TypeError, ValueError):
            return DEFAULT_SOUND[key]

    result = {
        "speaker": number("speaker", 200),
        "nasheed": Path(str(sound.get("nasheed") or "")).name,
        "volume": number("volume", 100),
        "start": number("start", 24 * 3600),
    }
    if not result["nasheed"]:
        # These mean nothing without a nasheed.
        result["volume"], result["start"] = RECOMMENDED, 0
    return result


def speaker_gain(percent: float) -> float:
    return max(0.0, float(percent)) / 100


def nasheed_gain(volume: float) -> float:
    return 0.0 if volume <= 0 else 10 ** ((min(100.0, float(volume)) - 100) * STEP_DB / 20)


def below_speaker_db(sound: dict[str, Any]) -> float | None:
    """How far the nasheed is under the speaker, or None when one is silent."""
    from math import log10

    if not sound["nasheed"] or not sound["volume"] or not sound["speaker"]:
        return None
    return -LOUDEST_DB + (100 - sound["volume"]) * STEP_DB + 20 * log10(sound["speaker"] / 100)


# ---------- files ----------
def speech_path(clip_path) -> Path:
    path = Path(clip_path)
    return path.with_name(path.stem + ".speech.m4a")


def speech_source(clip_path) -> Path:
    """The file with only the speaker: kept beside a mixed clip, else the clip."""
    kept = speech_path(clip_path)
    return kept if kept.is_file() else Path(clip_path)


def forget_speech(clip_path) -> None:
    """After the clip was made again with clean sound."""
    speech_path(clip_path).unlink(missing_ok=True)


def _ffmpeg(args, what: str, timeout: int = 300) -> None:
    result = nasheeds.run_ffmpeg(["-loglevel", "error", "-y", *args], timeout=timeout)
    if result.returncode:
        detail = result.stderr.decode("utf-8", "replace").strip()[-400:]
        raise RuntimeError(f"{what} {detail}".strip())


def clean_media(clip_path, folder) -> Path:
    """The clip with only the speaker's sound, for the editor's player."""
    kept = speech_path(clip_path)
    if not kept.is_file():
        return Path(clip_path)
    target = Path(folder) / "speaker-only.mp4"
    _join(clip_path, kept, target)
    return target


def _join(video, sound, target) -> None:
    _ffmpeg(
        ["-i", str(video), "-i", str(sound), "-map", "0:v:0", "-map", "1:a:0", "-c", "copy",
         "-movflags", "+faststart", str(target)],
        "The clip's sound could not be restored.",
    )  # fmt: skip


# ---------- the nasheed, ready for one clip ----------
def _speaking(speech, frame: int):
    """For every step: is the speaker talking? Short gaps between words count."""
    import numpy as np

    steps = max(1, len(speech) // frame)
    if len(speech) < frame:
        return np.zeros(steps, dtype=bool)
    power = (speech[: steps * frame].reshape(steps, frame) ** 2).mean(axis=1)
    level = 10 * np.log10(power + 1e-10)
    talking = level > np.percentile(level, 85) - 16
    reach = int(0.35 / FRAME)
    return np.convolve(talking, np.ones(2 * reach + 1), mode="same") > 0


def volume_curve(speech, rate: int, length: float = 0):
    """The nasheed's volume at every step: lower under speech, eased in at the start and out at the end."""
    import numpy as np

    frame = int(rate * FRAME)
    talking = _speaking(speech, frame)
    steps = max(len(talking), int(np.ceil(length / FRAME)))
    talking = np.pad(talking, (0, steps - len(talking)))
    target = np.where(talking, 0.0, PAUSE_LIFT_DB)
    curve = np.empty(steps)
    now = 0.0
    for step in range(steps):
        # Down quickly when they speak, up slowly when they stop.
        speed = FRAME / (0.12 if target[step] < now else 0.7)
        now += (target[step] - now) * min(1.0, speed)
        curve[step] = now
    curve = 10 ** (curve / 20)
    times = (np.arange(steps) + 0.5) * FRAME
    total = length or steps * FRAME
    curve *= np.clip(times / 1.0, 0.0, 1.0) * np.clip((total - times) / 1.8, 0.0, 1.0)
    return times, curve


def _looped(sound, length: int, start: int = 0):
    """Repeat a nasheed until it fills the clip, each repeat faded into the last.

    It begins at ``start``, counted in the file; repeats begin at the top.
    """
    import numpy as np

    level = np.abs(sound).max(axis=1)
    heard = np.flatnonzero(level > max(level.max() * 0.02, 1e-5))
    if heard.size:
        sound = sound[heard[0] : heard[-1] + 1]
        start -= int(heard[0])
    # At least the last two seconds are left to play.
    start = max(0, min(start, len(sound) - 2 * STEM_RATE))
    if len(sound) - start >= length:
        return sound[start : start + length]
    fade = min(int(1.5 * STEM_RATE), (len(sound) - start) // 4)
    result = np.zeros((length, sound.shape[1]), dtype=np.float32)
    shape = np.ones(len(sound), dtype=np.float32)
    if fade:
        shape[:fade] = np.sqrt(np.linspace(0, 1, fade))
        shape[-fade:] = np.sqrt(np.linspace(1, 0, fade))
    place, skip = 0, start
    while place < length:
        size = min(len(sound) - skip, length - place)
        piece = sound[skip : skip + size] * shape[skip : skip + size, None]
        if place == 0 and skip < fade:
            piece[: fade - skip] = sound[skip:fade][: len(piece[: fade - skip])]
        result[place : place + size] += piece
        place += max(1, len(sound) - skip - fade)
        skip = 0
    return result


def build_stem(
    speech_media, nasheed: dict[str, Any], target, ranges=None, start: float = 0
) -> Path:
    """Write the nasheed for this clip as a WAV at the slider's highest level.

    ``ranges`` are the parts of ``speech_media`` that stay after cutting.
    ``start`` is the second of the nasheed to begin with.
    """
    import numpy as np

    speech = nasheeds.decode(speech_media, SPEECH_RATE)[:, 0]
    if ranges:
        speech = np.concatenate(
            [speech[int(a * SPEECH_RATE) : int(b * SPEECH_RATE)] for a, b in ranges]
        )
    seconds = len(speech) / SPEECH_RATE
    if seconds < 0.5:
        raise RuntimeError("The clip has no sound to put a nasheed under.")
    count = int(seconds * STEM_RATE)
    sound = _looped(nasheeds.decode(nasheed["path"], STEM_RATE, 2, SOFTER), count, int(start * STEM_RATE))
    times, curve = volume_curve(speech, SPEECH_RATE, seconds)
    gain = 10 ** ((nasheeds.loudness(speech_media) - float(nasheed["lufs"]) + LOUDEST_DB) / 20)
    volume = np.interp(np.arange(count) / STEM_RATE, times, curve).astype(np.float32) * gain
    ready = np.clip(sound[:count] * volume[: len(sound), None], -1.0, 1.0)
    target = Path(target)
    with wave.open(str(target), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(STEM_RATE)
        out.writeframes((ready * 32767).astype("<i2").tobytes())
    return target


# ---------- saving ----------
def apply_sound(clip: dict[str, Any], progress=None) -> dict[str, Any]:
    """Give the clip's file the sound in ``clip["sound"]``; the picture is kept.

    If this fails, the clip file is as it was before.
    """
    import tempfile

    clip_path = Path(clip["path"])
    sound = normalized(clip.get("sound"))
    kept = speech_path(clip_path)
    plain = sound["speaker"] == 100 and not sound["nasheed"]
    if plain and not kept.is_file():
        clip["sound"] = {}
        return clip
    working = clip_path.with_name(clip_path.stem + ".sound-working.mp4")
    made_speech = False
    track = None
    if sound["nasheed"]:
        track = nasheeds.find(sound["nasheed"])
        if track is None:
            raise RuntimeError(
                f"The nasheed “{nasheeds.title_of(sound['nasheed'])}” is no longer in the "
                "library. Pick another one."
            )
    try:
        if plain:
            _join(clip_path, kept, working)
            os.replace(working, clip_path)
            kept.unlink(missing_ok=True)
            clip["sound"] = {}
            return clip
        if not kept.is_file():
            _ffmpeg(
                ["-i", str(clip_path), "-map", "0:a:0", "-vn", "-c:a", "copy", str(kept)],
                "This clip has no sound that can be changed.",
            )
            made_speech = True
        with tempfile.TemporaryDirectory(prefix="mwn-sound-") as folder:
            inputs = ["-i", str(clip_path), "-i", str(kept)]
            filters = f"[1:a]volume={speaker_gain(sound['speaker']):.4f}[speaker];"
            if track:
                if progress:
                    progress(0.1)
                stem = build_stem(
                    kept, track, Path(folder) / "nasheed.wav", start=sound["start"]
                )
                inputs += ["-i", str(stem)]
                filters += (
                    f"[2:a]volume={nasheed_gain(sound['volume']):.4f}[nasheed];"
                    "[speaker][nasheed]amix=inputs=2:duration=first:normalize=0[mix];"
                )
            else:
                filters += "[speaker]anull[mix];"
            if progress:
                progress(0.6)
            _ffmpeg(
                [
                    *inputs,
                    "-filter_complex",
                    filters + "[mix]alimiter=limit=0.95:level=disabled[out]",
                    "-map", "0:v:0", "-map", "[out]", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(working),
                ],
                "The sound could not be mixed.",
            )  # fmt: skip
        os.replace(working, clip_path)
    except BaseException:
        if made_speech:
            kept.unlink(missing_ok=True)
        raise
    finally:
        working.unlink(missing_ok=True)
    clip["sound"] = {**sound, **({"title": track["title"], "tone": track["tone"]} if track else {})}
    if progress:
        progress(1.0)
    return clip


def about_clip(clip: dict[str, Any]) -> str:
    """What the app already knows the clip is about, for matching."""
    return " ".join(
        str(clip.get(key) or "") for key in ("semantic_summary", "semantic_hook", "story")
    )


def auto_nasheed(clip: dict[str, Any], used=()) -> dict[str, Any]:
    """Put a matching nasheed under a new clip. Nothing happens without a library."""
    from .srt_edit import parse_cues

    items = nasheeds.library()
    if not items:
        return clip
    cues = parse_cues(Path(clip["srt"]).read_text(encoding="utf-8-sig", errors="replace"))
    match = nasheeds.clip_tone(
        " ".join(cue["text"] for cue in cues), about_clip(clip), float(clip.get("duration") or 0)
    )
    chosen = nasheeds.pick(items, match["tone"], used)
    clip["sound"] = {
        **DEFAULT_SOUND,
        "nasheed": chosen["id"],
        "volume": default_nasheed_volume(),
    }
    try:
        return apply_sound(clip)
    except Exception:
        clip["sound"] = {}
        raise


def peaks(media, count: int = 900) -> list[float]:
    """The shape of the speaker's sound for the timeline, each value 0 to 1."""
    import numpy as np

    sound = np.abs(nasheeds.decode(media, 8000)[:, 0])
    size = max(1, len(sound) // count)
    rows = sound[: len(sound) // size * size].reshape(-1, size).max(axis=1)
    top = float(np.percentile(rows, 98)) or 1.0
    return [round(float(min(1.0, value / top)), 3) for value in rows]


def recognised_title(sound: Any) -> str:
    """'Rising Hope · Motivating' for a clip card, or ''."""
    sound = sound if isinstance(sound, dict) else {}
    if not sound.get("nasheed"):
        return ""
    title = str(sound.get("title") or nasheeds.title_of(sound["nasheed"]))
    tone = nasheeds.TONES.get(str(sound.get("tone")), "")
    return re.sub(r"\s+", " ", f"{title} · {tone}" if tone else title)
