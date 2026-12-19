"""Application services for model setup, downloads, transcription, and job orchestration."""

import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from .config import (
    APP_DIR,
    APP_NAME,
    MODEL_DIR,
    MODEL_EXPECTED_BYTES,
    MODEL_FILES,
    MODEL_MARKER,
    MODEL_REPO,
    OLLAMA_BASE,
    OLLAMA_MODELS_DIR,
    OUT_DIR,
    PROJECT_DIR,
    PROJECTS_DIR,
    TEMP_DIR,
)
from .semantic_boundaries import transcript_payload
from .spoken_language import repair_transliterated_segments
from .utilities import (
    Cancelled,
    caption_cues,
    dir_size,
    hms,
    merge_post_copy,
    safe_name,
    srt_time,
    write_json_atomic,
)


def model_ready() -> bool:
    vocab_exists = any(
        (MODEL_DIR / name).exists() for name in ("vocabulary.txt", "vocabulary.json")
    )
    return MODEL_MARKER.exists() and (MODEL_DIR / "model.bin").exists() and vocab_exists


def setup_cuda_paths():
    """Expose pip-installed NVIDIA cuBLAS/cuDNN DLLs to CTranslate2."""
    import site

    bases = list(site.getsitepackages())
    try:
        bases.append(site.getusersitepackages())
    except Exception:
        pass
    for base in bases:
        nv = Path(base) / "nvidia"
        if nv.is_dir():
            for b in nv.glob("*/bin"):
                try:
                    os.add_dll_directory(str(b))
                except Exception:
                    pass
                os.environ["PATH"] = str(b) + os.pathsep + os.environ["PATH"]


# --------------------------------------------------------------------------
# Model download (Whisper Large v3 Turbo, resumable, anonymous)
# --------------------------------------------------------------------------
def ensure_model(progress_cb=None, cancel: threading.Event | None = None) -> Path:
    if model_ready():
        return MODEL_DIR
    from huggingface_hub import HfApi, snapshot_download

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    total = MODEL_EXPECTED_BYTES
    try:
        info = HfApi().model_info(MODEL_REPO, files_metadata=True)
        t = 0
        for sibling in info.siblings or []:
            if sibling.rfilename in MODEL_FILES and sibling.size is not None:
                t += sibling.size
        if t > 0:
            total = t
    except Exception:
        pass

    stop = threading.Event()

    def poll():
        while not stop.is_set():
            done = dir_size(MODEL_DIR)
            if progress_cb:
                progress_cb(min(done / total, 0.99), done, total)
            stop.wait(1.0)

    threading.Thread(target=poll, daemon=True).start()
    try:
        for attempt in range(1, 6):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            try:
                snapshot_download(
                    repo_id=MODEL_REPO,
                    local_dir=str(MODEL_DIR),
                    allow_patterns=MODEL_FILES,
                    max_workers=4,
                )
                break
            except Exception:
                if attempt == 5:
                    raise
                time.sleep(3 * attempt)
    finally:
        stop.set()

    vocab_exists = any(
        (MODEL_DIR / name).exists() for name in ("vocabulary.txt", "vocabulary.json")
    )
    if not (MODEL_DIR / "model.bin").exists() or not vocab_exists:
        raise RuntimeError("Model download incomplete. Please try again.")
    MODEL_MARKER.write_text("ok")
    if progress_cb:
        progress_cb(1.0, total, total)
    return MODEL_DIR


# --------------------------------------------------------------------------
# YouTube audio download
# --------------------------------------------------------------------------
class QuietLogger:
    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        pass


def download_audio(
    url: str, progress_cb, cancel: threading.Event, include_video=False, status_cb=None
):
    import yt_dlp

    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    ffmpeg_path = None
    if include_video:
        # yt-dlp uses FFmpeg to losslessly mux YouTube's highest-quality
        # separate video and audio streams. The clip renderer uses this same
        # bundled FFmpeg executable later.
        from imageio_ffmpeg import get_ffmpeg_exe

        ffmpeg_path = get_ffmpeg_exe()

    expected: dict[str, int] = {}
    downloaded: dict[str, int] = {}
    finished: set[str] = set()

    def hook(d):
        if cancel.is_set():
            raise Cancelled()
        info = d.get("info_dict") or {}
        format_id = str(info.get("format_id") or d.get("filename") or "stream")
        if d.get("status") == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate")
            if tot:
                expected[format_id] = max(expected.get(format_id, 0), tot)
            downloaded[format_id] = max(downloaded.get(format_id, 0), d.get("downloaded_bytes", 0))
            denom = sum(expected.values())
            if denom:
                progress_cb(min(0.995, sum(downloaded.values()) / denom))
        elif d.get("status") == "finished":
            finished.add(format_id)
            if status_cb and include_video:
                status_cb("Stream received; continuing with remaining video/audio data…")

    opts: dict[str, Any] = {
        # Download the best separate video and audio streams when clips are
        # requested; otherwise avoid the extra video bandwidth.
        "format": ("bestvideo+bestaudio/best" if include_video else "bestaudio/best"),
        "outtmpl": str(TEMP_DIR / "%(id)s.%(ext)s"),
        "cachedir": str(APP_DIR / "cache" / "yt-dlp"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "logger": QuietLogger(),
        "progress_hooks": [hook],
        "retries": 10,
        "fragment_retries": 10,
        # YouTube DASH/HLS formats are fragmented; parallel fragments improve
        # download throughput without changing the selected source quality.
        "concurrent_fragment_downloads": 4,
        "socket_timeout": 30,
    }
    if include_video:
        # MKV can contain YouTube's highest-quality codecs without a lossy
        # conversion step during download-time merging.
        opts["merge_output_format"] = "mkv"
        opts["ffmpeg_location"] = ffmpeg_path

    def postprocessor_hook(event):
        if not status_cb:
            return
        if event.get("status") == "started":
            status_cb("Download complete; combining the original-quality video and audio streams…")
        elif event.get("status") == "finished":
            status_cb("Video and audio streams combined; preparing transcription…")

    if include_video:
        opts["postprocessor_hooks"] = [postprocessor_hook]
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if info.get("is_live"):
            raise RuntimeError("This is a live stream. Please wait until it has ended.")
        formats = info.get("requested_formats") or [info]
        for item in formats:
            fid = str(item.get("format_id") or "")
            size = item.get("filesize") or item.get("filesize_approx")
            if fid and size:
                expected[fid] = size

        # Resolve and download the already-extracted result. Calling
        # extract_info(url, download=True) here fetches the page and formats a
        # second time before the actual media transfer starts.
        info = ydl.process_ie_result(info, download=True)
        path = info.get("filepath") or ydl.prepare_filename(info)
        if not Path(path).exists():
            # yt-dlp versions differ in whether filepath reflects the merged
            # container. Resolve the final muxed output by video id if needed.
            merged = TEMP_DIR / f"{info.get('id') or 'video'}.mkv"
            if merged.exists():
                path = str(merged)
            else:
                downloads = info.get("requested_downloads") or []
                candidates = [item.get("filepath") for item in downloads if item.get("filepath")]
                path = next((item for item in candidates if Path(item).exists()), path)
    return path, info.get("title") or "video", info.get("id") or "video", info.get("duration")


# --------------------------------------------------------------------------
# Whisper engine
# --------------------------------------------------------------------------
def gpu_vram_mb() -> int:
    """Total memory of the first NVIDIA GPU in MB (0 if unknown)."""
    return gpu_memory_mb()[0]


def gpu_memory_mb():
    """Return total and currently free NVIDIA VRAM in MiB, or zeroes if unknown."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout.strip()
        total, free = out.splitlines()[0].split(",")
        return int(total.strip()), int(free.strip())
    except Exception:
        return 0, 0


def available_ram_mb():
    try:
        import ctypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_ulong),
                ("load", ctypes.c_ulong),
                ("total", ctypes.c_ulonglong),
                ("available", ctypes.c_ulonglong),
                ("page_total", ctypes.c_ulonglong),
                ("page_available", ctypes.c_ulonglong),
                ("virtual_total", ctypes.c_ulonglong),
                ("virtual_available", ctypes.c_ulonglong),
                ("extended_available", ctypes.c_ulonglong),
            ]

        state = MemoryStatus()
        state.length = ctypes.sizeof(state)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
            return int(state.available / (1024 * 1024))
    except Exception:
        pass
    return 0


def resource_status():
    ram = available_ram_mb()
    total, free = gpu_memory_mb()
    gpu = (
        f"NVIDIA VRAM {free / 1024:.1f} GB free / {total / 1024:.1f} GB total"
        if total
        else "GPU VRAM unavailable"
    )
    return f"RAM {ram / 1024:.1f} GB free · {gpu}" if ram else gpu


def is_resource_error(ex: Exception) -> bool:
    m = str(ex).lower()
    return any(k in m for k in ("out of memory", "cuda", "cudnn", "cublas", "memory"))


def trim_memory():
    """Ask Windows to take back freed memory (shrinks the process working set)."""
    try:
        import ctypes

        k32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
        psapi.EmptyWorkingSet(k32.GetCurrentProcess())
    except Exception:
        pass


class Engine:
    """Load Large v3 Turbo with constrained CPU threads and single-worker inference."""

    def __init__(self):
        self.model = None
        self.cfg = None
        self._cfgs = None
        self.good_idx = 0

    @property
    def device_label(self):
        return self.cfg["label"] if self.cfg else ""

    def configs(self):
        if self._cfgs is not None:
            return self._cfgs
        setup_cuda_paths()
        cfgs = []
        try:
            import ctranslate2

            if ctranslate2.get_cuda_device_count() > 0:
                vram, free_vram = gpu_memory_mb()
                # 4 GB cards reserve some VRAM for the desktop, so requiring
                # 4 GB free made this path unreachable on a 4 GB device. Keep
                # a 3 GB reserve and let the real model-load probe decide fit.
                if vram >= 4000 and free_vram >= 3000:
                    cfgs.append(
                        dict(
                            device="cuda",
                            compute="int8_float16",
                            beam=3,
                            threads=1,
                            workers=1,
                            label="NVIDIA GPU (int8, balanced beam)",
                        )
                    )
        except Exception:
            pass
        # Use the physical-core estimate, not every logical thread. This leaves
        # room for Windows while avoiding the old two-thread CPU bottleneck.
        logical_cpus = os.cpu_count() or 4
        physical_estimate = max(2, logical_cpus // 2)
        cpu_threads = max(2, min(6, physical_estimate - 1))
        cfgs.append(
            dict(
                device="cpu",
                compute="int8",
                beam=2,
                threads=cpu_threads,
                workers=1,
                label=f"CPU (int8, {cpu_threads} threads, balanced beam)",
            )
        )
        self._cfgs = cfgs
        return cfgs

    def release(self):
        """Unload the model and give the memory back to Windows."""
        self.model = None
        self.cfg = None
        import gc

        gc.collect()
        trim_memory()

    def load(self, cfg, status_cb):
        if self.model is not None and self.cfg is cfg:
            return self.model
        self.release()
        import numpy as np
        from faster_whisper import WhisperModel

        status_cb(f"Loading Whisper Large v3 Turbo on {cfg['label']}...")
        kw = {"cpu_threads": cfg["threads"]}
        kw["num_workers"] = cfg["workers"]
        m = WhisperModel(str(MODEL_DIR), device=cfg["device"], compute_type=cfg["compute"], **kw)
        if cfg["device"] == "cuda":  # quick self-test so GPU problems show up now
            segs, _ = m.transcribe(np.zeros(16000, dtype="float32"), beam_size=1)
            list(segs)
        self.model, self.cfg = m, cfg
        return m


def decode_audio(path: str, cancel: threading.Event | None = None):
    """Decode any audio file to 16 kHz mono float32.

    Uses only the basic PyAV API so it works with every PyAV version
    (faster-whisper's built-in decoder needs a newer PyAV on some machines).
    """
    import av
    import numpy as np
    from av.audio.resampler import AudioResampler

    resampler = AudioResampler(format="s16", layout="mono", rate=16000)
    chunks = []

    def take(frames: Any) -> None:
        if frames is None:
            return
        if not isinstance(frames, (list, tuple)):
            frames = [frames]
        for f in frames:
            chunks.append(f.to_ndarray().reshape(-1))

    container = av.open(path)
    try:
        stream = next(s for s in container.streams if s.type == "audio")
        for frame in container.decode(stream):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            take(resampler.resample(cast(Any, frame)))
        take(resampler.resample(None))
    finally:
        container.close()

    if not chunks:
        raise RuntimeError("No audio could be read from this video.")
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def build_paragraphs(segments):
    paras, cur, last_end = [], [], 0.0
    for s in segments:
        text = s["text"].strip()
        if not text:
            continue
        if cur and (s["start"] - last_end > 1.5 or len(" ".join(cur)) > 700):
            paras.append(" ".join(cur))
            cur = []
        cur.append(text)
        last_end = s["end"]
    if cur:
        paras.append(" ".join(cur))
    return "\n\n".join(paras)


# --------------------------------------------------------------------------
# GUI
# --------------------------------------------------------------------------
# --------------------------------------------------------------------------
# The heavy work runs in a SEPARATE process, so the window never freezes
# ("Not responding") and all memory is returned to Windows when a job ends.
# The worker talks to the window with one JSON message per line on stdout.
# --------------------------------------------------------------------------
UI_TEMP_PREFIXES = ("clip-audio-", "tmp", "mwn-")
SPEECH_SAMPLE_RATE = 16_000
LAST_CFG = APP_DIR / "last_cfg.txt"
GPU_PROBE_MARKER = APP_DIR / "gpu4_probe_v2.txt"


def emit(kind, value=None):
    try:
        sys.stdout.write(json.dumps({"k": kind, "v": value}) + "\n")
        sys.stdout.flush()
    except Exception:
        pass


def friendly_error(ex):
    m = str(ex)
    low = m.lower()
    if "private" in low or "sign in" in low or "login" in low:
        return "This video is private, age-restricted or members-only. Only publicly accessible videos are supported."
    if "unavailable" in low or "not available" in low:
        return "This video is unavailable (removed, or blocked in your region)."
    if "urlopen" in low or "getaddrinfo" in low or "connection" in low or "timed out" in low:
        return "Network problem. Please check your internet connection and try again."
    if "cuda" in low:
        return (
            "Your graphics card ran out of memory, even in low-memory mode. "
            "Close other GPU-heavy programs (games, browsers with video, editors) and try again."
        )
    if "out of memory" in low or "memoryerror" in low:
        return (
            "The computer ran out of available memory while loading Whisper Large v3 Turbo. "
            "Close other apps and try again, or use a smaller model."
        )
    if "no space" in low:
        return "Not enough free disk space."
    return f"Something went wrong: {m}\n\nTip: press 'Update components' and try again."


def correct_transcript(segments) -> int:
    """Apply the glossary's corrections to transcript segments; never fails a job.

    Whisper's own ``hotwords`` option is deliberately not used: measured on a
    real talk it caused repetition loops and lost the Arabic script (see
    ``glossary.py``).
    """
    try:
        from .glossary import apply_corrections

        return apply_corrections(segments)
    except Exception:
        return 0


def multilingual_options() -> dict[str, Any]:
    """``multilingual=True`` when this Faster-Whisper supports per-window detection."""
    try:
        from faster_whisper import WhisperModel

        if "multilingual" in inspect.signature(WhisperModel.transcribe).parameters:
            return {"multilingual": True}
    except Exception:
        pass
    return {}


def extract_speech_wav(source, destination, duration=None, progress_cb=None) -> Path:
    """Extract 16 kHz mono PCM speech audio with FFmpeg, streaming to disk.

    Whisper and the spoken-language repair then read audio from this small
    file (about 115 MB per hour) instead of re-decoding the full video, and the
    repair reads only the few seconds it needs.
    """
    from imageio_ffmpeg import get_ffmpeg_exe

    destination = Path(destination)
    total = max(float(duration or 0), 1.0)
    args = [
        get_ffmpeg_exe(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SPEECH_SAMPLE_RATE),
        "-c:a",
        "pcm_s16le",
        "-f",
        "wav",
        "-progress",
        "pipe:1",
        "-nostats",
        str(destination),
    ]
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8", errors="replace") as error_log:
        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=error_log,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        for line in proc.stdout or ():
            if progress_cb and line.startswith("out_time_us="):
                try:
                    progress_cb(min(1.0, int(line.split("=", 1)[1]) / 1_000_000 / total))
                except ValueError:
                    pass
        if proc.wait():
            error_log.seek(0)
            raise RuntimeError((error_log.read() or "Could not extract the speech audio.")[-1200:])
    if not destination.is_file() or destination.stat().st_size < 1000:
        raise RuntimeError("No usable audio was found in this video.")
    return destination


def read_wav_slice(path, start: float, end: float):
    """Read ``start``-``end`` seconds of a 16 kHz mono PCM WAV as float32 samples."""
    import wave

    import numpy as np

    with wave.open(str(path), "rb") as reader:
        rate = reader.getframerate()
        first = max(0, int(float(start) * rate))
        if first >= reader.getnframes():
            return np.zeros(0, dtype=np.float32)
        reader.setpos(first)
        frames = reader.readframes(max(0, int((float(end) - float(start)) * rate)))
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe_job(model, audio_path, lang, task, cfg, duration):
    """Transcribe one source file with Faster-Whisper's native decoder.

    Calling the model once avoids repeatedly rebuilding decoding state and VAD
    work for hand-sliced 30-second NumPy windows. Word timestamps remain on so
    semantic clip boundaries receive the same source timing data.
    """
    total = max(float(duration or 0), 1.0)
    segments = []
    first_info = None
    t0 = time.time()
    last_pct = [0]
    last_end = [0.0]
    window_started = [time.time()]
    stopped = threading.Event()

    def heartbeat():
        while not stopped.wait(10):
            elapsed = int(time.time() - window_started[0])
            emit(
                "status",
                f"Transcribing... {last_pct[0]}% ({last_end[0]:.0f}s processed; "
                f"{elapsed}s since the last update) · {resource_status()}",
            )

    ticker = threading.Thread(target=heartbeat, daemon=True)
    ticker.start()
    try:
        options = {
            "language": lang,
            "task": task,
            "beam_size": cfg["beam"],
            "word_timestamps": True,
            "vad_filter": True,
            "vad_parameters": {"max_speech_duration_s": 10.0, "min_silence_duration_ms": 500},
            "condition_on_previous_text": True,
        }
        if lang is None and task == "transcribe":
            # Auto-detect re-detects the language every window, so long Arabic
            # stretches (a second khutbah, a du'a) are not forced into the
            # language of the opening and rendered as invented English.
            options.update(multilingual_options())
        try:
            segs_iter, first_info = model.transcribe(str(audio_path), **options)
        except TypeError as ex:
            # Some portable installs include an older PyAV that does not
            # accept Faster-Whisper's metadata_errors argument. Decode with
            # the compatible local helper, then still make one model call.
            if "metadata_errors" not in str(ex):
                raise
            emit("status", "Using the compatible audio decoder…")
            decoded_audio = decode_audio(audio_path)
            segs_iter, first_info = model.transcribe(decoded_audio, **options)
        for s in segs_iter:
            window_started[0] = time.time()
            start, end = float(s.start), float(s.end)
            word_items = [
                {"start": float(word.start), "end": float(word.end), "text": word.word}
                for word in (getattr(s, "words", None) or [])
            ]
            segments.append(
                {
                    "start": start,
                    "end": end,
                    "text": s.text,
                    "words": word_items,
                    # Used by the spoken-language repair; not saved to disk.
                    "avg_logprob": float(getattr(s, "avg_logprob", 0.0) or 0.0),
                }
            )
            emit("append", s.text.strip() + " ")
            last_end[0] = end
            frac = min(end / total, 1.0)
            pct = int(frac * 100)
            if pct > last_pct[0]:
                last_pct[0] = pct
                elapsed = time.time() - t0
                eta = (elapsed / frac - elapsed) if frac > 0.02 else None
                msg = f"Transcribing... {pct}%"
                if eta is not None:
                    msg += f"  (about {int(eta // 60)}m {int(eta % 60)}s left)"
                emit("bar", pct)
                emit("status", msg)
    finally:
        stopped.set()
    if first_info is None:
        raise RuntimeError("No audio windows were available to transcribe.")
    return segments, first_info


def transcribe_clip_window(video_path, start, end, language, progress_cb=None):
    """Transcribe only a saved clip's range and return clip-relative SRT text."""
    from imageio_ffmpeg import get_ffmpeg_exe

    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        prefix="clip-audio-", suffix=".wav", dir=TEMP_DIR, delete=False
    )
    audio_path = Path(handle.name)
    handle.close()
    audio_path.unlink(missing_ok=True)

    def report(percent, message, mode="determinate"):
        if progress_cb:
            progress_cb(percent, message, mode)

    duration = max(0.1, float(end) - float(start))
    ffmpeg = get_ffmpeg_exe()
    args = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{start:.3f}",
        "-i",
        str(video_path),
        "-t",
        f"{duration:.3f}",
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        "-f",
        "wav",
        "-progress",
        "pipe:1",
        "-nostats",
        str(audio_path),
    ]
    try:
        report(2, "Extracting audio from this clip…", "pulse")
        with tempfile.TemporaryFile(mode="w+t", encoding="utf-8", errors="replace") as error_log:
            proc = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=error_log,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for line in proc.stdout:
                if line.startswith("out_time_us="):
                    try:
                        extracted = int(line.split("=", 1)[1]) / 1_000_000
                        report(
                            min(18, 3 + 15 * extracted / duration),
                            "Extracting audio from this clip…",
                        )
                    except (ValueError, ZeroDivisionError):
                        pass
            return_code = proc.wait()
            if return_code:
                error_log.seek(0)
                raise RuntimeError(
                    (error_log.read() or "Could not extract audio from this clip.")[-1200:]
                )
        if not audio_path.exists() or audio_path.stat().st_size < 1000:
            raise RuntimeError("No usable audio was found in this clip.")

        report(20, "Reading the clip audio…", "pulse")
        try:
            from .clip_engine import release_local_model

            release_local_model()
        except Exception:
            pass
        audio = decode_audio(str(audio_path))
        sample_rate = 16000
        window_size = 30 * sample_rate
        window_count = max(1, (len(audio) + window_size - 1) // window_size)
        report(24, "Checking the Whisper device…", "pulse")

        engine = Engine()
        cfgs = engine.configs()
        try:
            preferred = LAST_CFG.read_text(encoding="utf-8").strip()
            first = next((i for i, cfg in enumerate(cfgs) if cfg["label"] == preferred), 0)
        except Exception:
            first = 0
        model = cfg = None
        for index in range(first, len(cfgs)):
            cfg = cfgs[index]
            try:
                report(26, f"Loading Whisper on {cfg['label']}…", "pulse")
                model = engine.load(cfg, lambda message: report(26, message, "pulse"))
                break
            except Exception:
                model = None
                engine.release()
                if cfg["device"] != "cuda" or index + 1 >= len(cfgs):
                    raise
                report(27, "Switching to the low-memory CPU setting…", "pulse")
        if model is None or cfg is None:
            raise RuntimeError("Whisper could not be loaded for this clip.")

        # Do not force the project's language. It is detected once for the whole
        # video, so a talk that opens with an Arabic khutbah is saved as "ar" and
        # forcing that onto an English clip makes Whisper produce garbled text.
        # Detect per segment instead, which also handles mixed Arabic/English.
        # ``language`` is kept in the signature for existing callers.
        lang = None
        language_options = multilingual_options()

        def run_windows(active_model, active_cfg, audio_data, window_count):
            segments = []
            stopped = threading.Event()
            window_state = [0, 28, "Transcribing this clip…"]

            def heartbeat():
                while not stopped.wait(8):
                    report(
                        window_state[1],
                        window_state[2] + " Still working… · " + resource_status(),
                        "status",
                    )

            ticker = threading.Thread(target=heartbeat, daemon=True)
            ticker.start()
            try:
                for window_index, offset in enumerate(range(0, len(audio_data), window_size), 1):
                    clip_audio = audio_data[offset : offset + window_size]
                    window_state[0] = window_index
                    window_state[1] = 28 + 62 * (offset / max(1, len(audio_data)))
                    window_state[2] = f"Transcribing clip audio ({window_index}/{window_count})…"
                    report(window_state[1], window_state[2], "pulse")
                    results, _info = active_model.transcribe(
                        clip_audio,
                        language=lang,
                        task="transcribe",
                        beam_size=active_cfg["beam"],
                        word_timestamps=True,
                        vad_filter=True,
                        vad_parameters={
                            "max_speech_duration_s": 10.0,
                            "min_silence_duration_ms": 500,
                        },
                        condition_on_previous_text=True,
                        **language_options,
                    )
                    for segment in results:
                        text = segment.text.strip()
                        if text:
                            word_items = [
                                {
                                    "start": offset / sample_rate + word.start,
                                    "end": offset / sample_rate + word.end,
                                    "text": word.word,
                                }
                                for word in (getattr(segment, "words", None) or [])
                            ]
                            segments.append(
                                {
                                    "start": offset / sample_rate + segment.start,
                                    "end": offset / sample_rate + segment.end,
                                    "text": text,
                                    "words": word_items,
                                    "avg_logprob": float(
                                        getattr(segment, "avg_logprob", 0.0) or 0.0
                                    ),
                                }
                            )
                    report(
                        28 + 62 * window_index / window_count,
                        f"Transcribing clip audio ({window_index}/{window_count})…",
                    )
            finally:
                stopped.set()
                ticker.join(timeout=1)
            return segments

        try:
            try:
                segments = run_windows(model, cfg, audio, window_count)
            except Exception:
                if cfg["device"] != "cuda":
                    raise
                model = None  # drop our reference so release() really frees the GPU
                engine.release()
                cpu_cfg = next((item for item in cfgs if item["device"] == "cpu"), None)
                if cpu_cfg is None:
                    raise
                report(27, "GPU transcription stalled; retrying this clip on CPU…", "pulse")
                cfg = cpu_cfg
                model = engine.load(cfg, lambda message: report(27, message, "pulse"))
                segments = run_windows(model, cfg, audio, window_count)
            report(91, "Checking that every sentence is in its spoken language…", "pulse")
            repair_transliterated_segments(
                model,
                segments,
                lambda first, last, samples=audio: samples[
                    int(first * sample_rate) : int(last * sample_rate)
                ],
                cfg["beam"],
            )
        finally:
            del audio
            model = None  # drop our reference so release() really frees the GPU
            engine.release()

        if not segments:
            raise RuntimeError("Whisper did not detect speech in this clip.")
        correct_transcript(segments)
        srt = (
            "\n\n".join(
                f"{index}\n{srt_time(item['start'])} --> {srt_time(item['end'])}\n{item['text']}"
                for index, item in enumerate(caption_cues(segments), 1)
            )
            + "\n"
        )
        report(100, "Clip transcription is ready. Review it, then save and re-render.")
        return srt
    finally:
        try:
            audio_path.unlink(missing_ok=True)
        except OSError:
            pass


# --------------------------------------------------------------------------
# Projects and clip creation
# --------------------------------------------------------------------------
# A project's source is either the full video or, for a transcription made
# without clips, YouTube's audio-only stream. Projects saved before
# ``source_kind`` existed were always made with clips, so they hold video.
VIDEO_SOURCE = "video"
AUDIO_SOURCE = "audio"
PROJECT_TRANSCRIPT_NAMES = {
    "txt": "transcript.txt",
    "timestamps": "transcript (timestamps).txt",
    "srt": "transcript.srt",
    "json": "transcript.json",
}
PROJECT_TRANSCRIPT_FIELDS = {
    "txt": "transcript_txt",
    "timestamps": "transcript_timestamps",
    "srt": "transcript_srt",
    "json": "transcript_json",
}


def project_source_kind(manifest) -> str:
    return AUDIO_SOURCE if manifest.get("source_kind") == AUDIO_SOURCE else VIDEO_SOURCE


def create_project(
    title, vid, url, language, language_confidence, media_path, source_kind, transcript_files
):
    """Save a transcription as a project folder and return its path.

    The media file is moved into the project. Transcript files are copied so
    the outputs folder keeps its own copies.
    """
    project_root = PROJECTS_DIR / f"{safe_name(title)} [{vid}] {datetime.now():%Y%m%d-%H%M%S}"
    project_root.mkdir(parents=True, exist_ok=True)
    source_path = project_root / ("source" + Path(media_path).suffix)
    Path(media_path).replace(source_path)
    manifest = {
        "title": title,
        "video_id": vid,
        "url": url,
        "language": language,
        "language_confidence": language_confidence,
        "source_video": str(source_path),
        "source_kind": source_kind,
        "created": datetime.now().isoformat(),
        "clips": [],
    }
    for key, name in PROJECT_TRANSCRIPT_NAMES.items():
        original = transcript_files.get(key)
        if original and Path(original).is_file():
            shutil.copy2(original, project_root / name)
            manifest[PROJECT_TRANSCRIPT_FIELDS[key]] = str(project_root / name)
    write_json_atomic(project_root / "project.json", manifest)
    return project_root


def _read_manifest(project_root):
    return json.loads((Path(project_root) / "project.json").read_text(encoding="utf-8"))


def _project_file(project_root, saved_path, fallback_name):
    """Resolve a manifest path, falling back to the same file in this folder.

    Projects can be moved or renamed in File Explorer; the saved absolute path
    then points at the old location.
    """
    project_root = Path(project_root)
    if saved_path and Path(saved_path).is_file():
        return Path(saved_path)
    if saved_path:
        local = project_root / Path(saved_path).name
        if local.is_file():
            return local
    return project_root / fallback_name


def _attach_video_source(project_root):
    """Download the video for a project that only has the audio stream."""
    project_root = Path(project_root)
    manifest = _read_manifest(project_root)
    url = manifest.get("url")
    if not url:
        raise RuntimeError(
            "This project has no saved video link, so its video cannot be downloaded."
        )
    emit("bar", 0)
    emit("status", "Downloading the video for clip creation...")
    seen = [-1]

    def progress(fraction):
        percent = int(fraction * 100)
        if percent != seen[0]:
            seen[0] = percent
            emit("bar", percent)
            emit("status", f"Downloading video for clips... {percent}%")

    path, _title, _vid, _duration = download_audio(
        url,
        progress,
        threading.Event(),
        include_video=True,
        status_cb=lambda message: emit("status", message),
    )
    old_source = _project_file(project_root, manifest.get("source_video"), "source")
    new_source = project_root / ("source" + Path(path).suffix)
    if old_source.is_file() and old_source.resolve() == new_source.resolve():
        old_source.unlink()
    Path(path).replace(new_source)
    manifest = _read_manifest(project_root)
    manifest["source_video"] = str(new_source)
    manifest["source_kind"] = VIDEO_SOURCE
    write_json_atomic(project_root / "project.json", manifest)
    if old_source.is_file() and old_source.resolve() != new_source.resolve():
        try:
            old_source.unlink()
        except OSError:
            pass
    return new_source


def run_project_clips(project_root, allow_longer, job_started, stage_seconds):
    """Run the full clip pipeline on a saved project's transcript.

    Used right after a transcription and by "Create clips" / "Redo clips" in
    the studio. A failure never deletes the project: its transcript and source
    stay, the error is saved, and clip creation can be retried.
    """
    project_root = Path(project_root)
    manifest_path = project_root / "project.json"
    manifest = _read_manifest(project_root)
    source_path = _project_file(project_root, manifest.get("source_video"), "source")
    project_srt = _project_file(project_root, manifest.get("transcript_srt"), "transcript.srt")
    project_transcript_json = _project_file(
        project_root, manifest.get("transcript_json"), "transcript.json"
    )
    title = manifest.get("title") or "video"
    vid = manifest.get("video_id") or "video"
    language = manifest.get("language") or "en"

    # Every clip the project has is kept (2.9.5): new clips are added after
    # them, and ChatGPT is told which moments they already cover.
    existing_clips = [
        item
        for item in manifest.get("clips", [])
        if isinstance(item, dict) and item.get("path") and Path(item["path"]).is_file()
    ]

    emit("bar", 0)
    emit("status", "Analyzing transcript... 0% (building thought units)")
    clip_started = time.monotonic()
    clips_published = [False]
    early_clip_data = [None]
    clip_data = None

    def save_clips(data):
        """Add this run's clips after the saved ones; return the full list."""
        for item in data.get("clips", []):
            item["project_dir"] = str(project_root)
            item["source_video"] = str(source_path)
            item["language"] = language
        data["project_dir"] = str(project_root)
        try:
            saved = _read_manifest(project_root)
        except (OSError, ValueError):
            saved = dict(manifest)
        new_paths = {item.get("path") for item in data.get("clips", [])}
        # Re-read, not ``existing_clips``: trims and edits made in the gallery
        # meanwhile are kept.
        kept = [
            item
            for item in saved.get("clips", [])
            if isinstance(item, dict) and item.get("path") not in new_paths
        ]
        saved["clips"] = kept + list(data.get("clips", []))
        saved["source_video"] = str(source_path)
        saved.pop("last_clip_error", None)
        write_json_atomic(manifest_path, saved)
        return saved["clips"]

    def publish_clips(data):
        all_clips = save_clips(data)
        early_clip_data[0] = data
        clips_published[0] = True
        stage_seconds["clips_ready"] = round(time.monotonic() - job_started, 1)
        emit("clips_ready", {**data, "clips": all_clips, "new_clips": len(data.get("clips", []))})

    def clip_progress(stage, percent, detail):
        emit("bar", percent)
        if stage == "analysis":
            emit("status", f"Analyzing transcript... {percent:.0f}% · {detail}")
        else:
            emit("status", f"Creating Instagram clips... {percent:.0f}% · {detail}")

    try:
        from .clip_engine import create_instagram_clips

        if not source_path.is_file():
            raise RuntimeError(f"The project's source video is missing: {source_path}")
        clip_data = create_instagram_clips(
            source_path,
            project_srt,
            project_root / "clips",
            title,
            vid,
            allow_longer=allow_longer,
            language=language,
            progress_cb=clip_progress,
            transcript_json_path=(
                project_transcript_json if project_transcript_json.is_file() else None
            ),
            clips_ready_cb=publish_clips,
            existing_clips=existing_clips,
            covers_dir=project_root / "covers",
        )
        for stage, seconds in clip_data.get("timings", {}).items():
            stage_seconds[f"clip_{stage}"] = seconds
        if clips_published[0]:
            # The gallery was already open: apply only the post copy so trims,
            # re-renders, and deletions made meanwhile survive.
            try:
                merge_post_copy(manifest_path, clip_data.get("clips", []))
            except (OSError, ValueError, TypeError):
                save_clips(clip_data)
        else:
            new_count = len(clip_data.get("clips", []))
            clip_data["clips"] = save_clips(clip_data)
            clip_data["new_clips"] = new_count
    except Exception as clip_ex:
        stage_seconds["clip_creation"] = round(time.monotonic() - clip_started, 1)
        if clips_published[0] and early_clip_data[0]:
            if not isinstance(clip_data, dict) or not clip_data.get("clips"):
                clip_data = early_clip_data[0]
            clip_data.setdefault("errors", []).append(str(clip_ex))
            clip_data["post_copy_pending"] = False
        else:
            clip_data = {
                # The project's existing clips stay on screen (2.9.5).
                "clips": list(existing_clips),
                "new_clips": 0,
                "errors": [str(clip_ex)],
                "folder": str(project_root),
                "project_dir": str(project_root),
            }
            # Keep the project (transcript and source) so clips can be retried.
            try:
                saved = _read_manifest(project_root)
                saved["last_clip_error"] = str(clip_ex)
                write_json_atomic(manifest_path, saved)
            except (OSError, ValueError):
                pass
    else:
        stage_seconds["clip_creation"] = round(time.monotonic() - clip_started, 1)
    clip_data.setdefault("project_dir", str(project_root))
    emit("clip_posts_ready" if clips_published[0] else "clips_ready", clip_data)
    return clip_data


def _append_performance_record(record):
    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        with (APP_DIR / "performance.log").open("a", encoding="utf-8") as log:
            log.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


def run_clip_job(project_dir, allow_longer=False, redo=False):
    """Create clips for a saved project, in a worker process without Whisper.

    "Redo" and "Create clips" both keep every clip the project has and add new
    ones (2.9.5); nothing is deleted. ``redo`` is kept for the job record.
    Whisper is never loaded here: clips are cut from the saved transcript.
    The worker that runs this imports neither ``faster_whisper`` nor
    ``ctranslate2``, so their memory is free for the local AI model.
    """
    job_started = time.monotonic()
    stage_seconds = {}
    project_root = Path(project_dir)
    try:
        if not (project_root / "project.json").is_file():
            raise RuntimeError(f"This project no longer exists: {project_root}")
        ensure_local_ollama()
        if project_source_kind(_read_manifest(project_root)) == AUDIO_SOURCE:
            download_started = time.monotonic()
            _attach_video_source(project_root)
            stage_seconds["youtube_download"] = round(time.monotonic() - download_started, 1)
        clip_data = run_project_clips(project_root, allow_longer, job_started, stage_seconds)
        emit(
            "clip_job_done",
            {
                "project_dir": str(project_root),
                "clips": int(clip_data.get("new_clips", len(clip_data.get("clips", [])))),
                "total_clips": len(clip_data.get("clips", [])),
                "errors": clip_data.get("errors", []),
            },
        )
    except Exception as ex:
        try:
            APP_DIR.mkdir(parents=True, exist_ok=True)
            with (APP_DIR / "last_run.log").open("a", encoding="utf-8") as log:
                traceback.print_exc(file=log)
        except Exception:
            pass
        emit("clip_job_error", {"project_dir": str(project_root), "message": str(ex)})
    finally:
        _append_performance_record(
            {
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "job": "redo_clips" if redo else "create_clips",
                "whisper_loaded": "faster_whisper" in sys.modules,
                "stage_seconds": stage_seconds,
                "total_seconds": round(time.monotonic() - job_started, 1),
            }
        )


def run_job(url, lang, task, make_clips=False, allow_longer=False):
    audio_path = None
    speech_wav = None
    job_started = time.monotonic()
    stage_seconds = {}
    device_label = ""
    duration = None
    download_started = None
    transcription_started = None
    try:
        # Clean download leftovers from earlier (cancelled) runs. TEMP_DIR is
        # also the desktop process's TEMP, so keep files it may be using now:
        # clip re-transcription audio and Python tempfile handles.
        if TEMP_DIR.exists():
            for f in TEMP_DIR.iterdir():
                if f.name.startswith(UI_TEMP_PREFIXES):
                    continue
                try:
                    f.unlink()
                except Exception:
                    pass

        # 1) model (first run only)
        if not model_ready():
            model_download_started = time.monotonic()
            emit("status", "Downloading Whisper Large v3 Turbo model (one time, ~1.7 GB)...")

            def mp(frac, done, total):
                emit("bar", frac * 100)
                emit(
                    "status",
                    f"Downloading Whisper Large v3 Turbo: {done / 1e9:.2f} / {total / 1e9:.2f} GB",
                )

            ensure_model(mp)
            stage_seconds["model_download"] = round(time.monotonic() - model_download_started, 1)
            emit("model", True)

        # 2) video audio
        emit("phase", 1)
        emit("status", "Fetching video from YouTube...")
        emit("bar", 0)
        seen = [-1]
        download_stage = ["Connecting to YouTube"]
        last_download_activity = [time.monotonic()]
        stop_download_watch = threading.Event()

        def download_watch():
            while not stop_download_watch.wait(15):
                idle = int(time.monotonic() - last_download_activity[0])
                if idle >= 20:
                    if download_stage[0] == "Merging streams":
                        emit(
                            "status",
                            f"Combining video and audio streams… ({idle}s; no re-encoding)",
                        )
                    else:
                        emit(
                            "status",
                            f"Waiting for YouTube data… ({idle}s without new bytes; the connection may be retrying)",
                        )

        threading.Thread(target=download_watch, daemon=True).start()

        def dl(f):
            last_download_activity[0] = time.monotonic()
            download_stage[0] = "Downloading streams"
            pct = int(f * 100)
            if pct != seen[0]:
                seen[0] = pct
                emit("bar", pct)
                label = "video" if make_clips else "audio"
                emit("status", f"Downloading {label}... {pct}%")

        def download_status(message):
            last_download_activity[0] = time.monotonic()
            if "combining" in message.lower():
                download_stage[0] = "Merging streams"
            emit("status", message)

        download_started = time.monotonic()
        try:
            audio_path, title, vid, duration = download_audio(
                url, dl, threading.Event(), include_video=make_clips, status_cb=download_status
            )
            stage_seconds["youtube_download"] = round(time.monotonic() - download_started, 1)
        finally:
            stop_download_watch.set()
        emit("title", title)

        # 3+4) load model and transcribe (auto-falls back to lower-memory settings)
        emit("phase", 2)
        emit("bar", 0)
        emit("status", "Preparing audio...")
        transcription_started = time.monotonic()
        try:
            speech_wav = extract_speech_wav(
                audio_path,
                TEMP_DIR / f"{safe_name(str(vid))}-speech.wav",
                duration,
                lambda fraction: emit("status", f"Preparing audio... {fraction:.0%}"),
            )
        except Exception as extraction_error:
            # Whisper can still read the downloaded file directly; only the
            # spoken-language repair needs the extracted WAV.
            speech_wav = None
            emit("status", f"Using the downloaded audio directly ({extraction_error})"[:300])
        stage_seconds["audio_extraction"] = round(time.monotonic() - transcription_started, 1)
        transcription_started = time.monotonic()
        try:
            from .clip_engine import release_local_model

            release_local_model()
        except Exception:
            pass
        engine = Engine()
        cfgs = engine.configs()
        start = 0
        try:
            lab = LAST_CFG.read_text(encoding="utf-8").strip()
            # Keep a known-good CPU fallback, but probe the newly supported 4 GB
            # GPU once even when an older install remembered CPU.
            gpu_available = any(c["device"] == "cuda" for c in cfgs)
            if gpu_available and lab.startswith("CPU (int8") and not GPU_PROBE_MARKER.exists():
                start = next(i for i, c in enumerate(cfgs) if c["device"] == "cuda")
            else:
                start = next((i for i, c in enumerate(cfgs) if c["label"] == lab), 0)
        except Exception:
            pass
        segments = info = None
        for idx in range(start, len(cfgs)):
            cfg = cfgs[idx]
            last = idx == len(cfgs) - 1
            try:
                model = engine.load(cfg, lambda m: emit("status", m))
                emit("device", cfg["label"])
                emit("bar", 0)
                emit("status", f'Transcribing "{title}" on {cfg["label"]}...')
                segments, info = transcribe_job(
                    model, speech_wav or audio_path, lang, task, cfg, duration
                )
                try:
                    LAST_CFG.write_text(cfg["label"], encoding="utf-8")
                except Exception:
                    pass
                break
            except Exception as ex:
                model = None  # drop our reference so release() really frees the GPU
                engine.release()
                if cfg["device"] == "cuda":
                    try:
                        GPU_PROBE_MARKER.write_text("attempted", encoding="utf-8")
                    except Exception:
                        pass
                if last or (cfg["device"] != "cuda" and not is_resource_error(ex)):
                    raise
                emit("clear")
                emit(
                    "status",
                    "The current device ran out of memory; retrying on the next low-concurrency setting...",
                )
        if segments is None:
            raise RuntimeError("Transcription failed.")
        device_label = cfg["label"]
        stage_seconds["whisper"] = round(time.monotonic() - transcription_started, 1)

        if task == "transcribe" and speech_wav is not None:
            # Rewrite Arabic sentences that came out as Latin transliteration
            # or invented English; reads only those sentences' audio from disk.
            language_started = time.monotonic()
            try:
                repaired = repair_transliterated_segments(
                    model,
                    segments,
                    lambda first, last: read_wav_slice(speech_wav, first, last),
                    cfg["beam"],
                    lambda done, total: emit(
                        "status", f"Checking spoken language of sentences ({done}/{total})…"
                    ),
                )
                if repaired:
                    emit("status", f"Rewrote {repaired} sentence(s) in their spoken language.")
            except Exception as repair_error:
                # The transcript is still usable; record why the check stopped.
                emit("status", f"Spoken-language check skipped: {repair_error}"[:300])
            stage_seconds["spoken_language_check"] = round(time.monotonic() - language_started, 1)

        corrected = correct_transcript(segments)
        if corrected:
            emit("status", f"Corrected {corrected} glossary term(s) in the transcript.")

        # Release model memory before writing output files and, above all,
        # before clip analysis: the local Qwen3 model needs the GPU memory.
        # ``engine.release()`` only drops the engine's own reference; while this
        # function still held ``model``, Whisper kept ~900 MB of a 4 GB GPU for
        # the whole analysis and pushed part of Qwen3 onto the much slower CPU.
        model = None
        engine.release()
        trim_memory()

        # 5) save
        emit("phase", 3)
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        base = f"{safe_name(title)} [{vid}]"
        header = (
            f"{title}\n{url}\nLanguage: {info.language} "
            f"(confidence {info.language_probability:.0%})\n"
            f"Transcribed with Whisper Large v3 Turbo by {APP_NAME} on "
            f"{datetime.now():%Y-%m-%d %H:%M}\n" + "-" * 60 + "\n\n"
        )
        body = build_paragraphs(segments)
        txt = OUT_DIR / f"{base}.txt"
        txt.write_text(header + body + "\n", encoding="utf-8")

        ts = OUT_DIR / f"{base} (timestamps).txt"
        ts.write_text(
            header + "\n".join(f"[{hms(s['start'])}] {s['text'].strip()}" for s in segments) + "\n",
            encoding="utf-8",
        )

        srt = OUT_DIR / f"{base}.srt"
        srt.write_text(
            "\n".join(
                f"{i}\n{srt_time(s['start'])} --> {srt_time(s['end'])}\n{s['text']}\n"
                for i, s in enumerate(caption_cues(segments), 1)
            ),
            encoding="utf-8",
        )
        structured_transcript = transcript_payload(
            segments, getattr(info, "language", None), getattr(info, "language_probability", None)
        )
        transcript_json = OUT_DIR / f"{base}.transcript.json"
        transcript_json.write_text(
            json.dumps(structured_transcript, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        # Every transcription becomes a project, with or without clips, so it
        # can be reopened in the Clip / Transcription Studio and clipped later.
        # The downloaded media already lives under APP_DIR on the same volume
        # as projects: it is moved into the project, not copied a second time.
        project_root = create_project(
            title=title,
            vid=vid,
            url=url,
            language=info.language or "en",
            language_confidence=float(getattr(info, "language_probability", 0) or 0),
            media_path=audio_path,
            source_kind=VIDEO_SOURCE if make_clips else AUDIO_SOURCE,
            transcript_files={"txt": txt, "timestamps": ts, "srt": srt, "json": transcript_json},
        )
        audio_path = None
        emit("project_saved", str(project_root))

        if make_clips:
            run_project_clips(project_root, allow_longer, job_started, stage_seconds)

        emit(
            "done",
            {
                "txt": str(txt),
                "body": body,
                "folder": str(OUT_DIR),
                "title": title,
                "has_clips": bool(make_clips),
                "project_dir": str(project_root),
            },
        )
    except Exception as ex:
        try:
            APP_DIR.mkdir(parents=True, exist_ok=True)
            with (APP_DIR / "last_run.log").open("a", encoding="utf-8") as log:
                traceback.print_exc(file=log)
        except Exception:
            pass
        emit("error", friendly_error(ex))
    finally:
        for temporary_media in (audio_path, speech_wav):
            if temporary_media:
                try:
                    Path(temporary_media).unlink(missing_ok=True)
                except Exception:
                    pass
        try:
            APP_DIR.mkdir(parents=True, exist_ok=True)
            record = {
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "source_duration_seconds": (
                    round(float(duration), 1) if duration is not None else None
                ),
                "device": device_label or None,
                "stage_seconds": stage_seconds,
                "total_seconds": round(time.monotonic() - job_started, 1),
            }
            with (APP_DIR / "performance.log").open("a", encoding="utf-8") as log:
                log.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception:
            pass


def ensure_local_ollama():
    """Start the project's Ollama server and keep its models beside the app."""
    ollama = APP_DIR / "ollama" / "ollama.exe"
    if not ollama.is_file():
        return
    try:
        with urllib.request.urlopen(OLLAMA_BASE, timeout=1):
            return
    except (OSError, urllib.error.URLError):
        pass
    server_env = os.environ.copy()
    server_env["OLLAMA_HOST"] = "127.0.0.1:11435"
    server_env["OLLAMA_MODELS"] = str(OLLAMA_MODELS_DIR)
    log = open(APP_DIR / "ollama.log", "a", encoding="utf-8")
    try:
        subprocess.Popen(
            [str(ollama), "serve"],
            cwd=str(PROJECT_DIR),
            env=server_env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        log.close()
        return
    log.close()
    for _attempt in range(20):
        time.sleep(0.5)
        try:
            with urllib.request.urlopen(OLLAMA_BASE, timeout=1):
                return
        except (OSError, urllib.error.URLError):
            continue
