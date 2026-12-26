"""The Setup tab's health check: is everything the app needs on this PC? (2.9.53)

Every check reads files on this computer; nothing is sent, downloaded or
changed. Repairs and ``update_downloader`` are started by the user from the
Setup tab.
"""

from __future__ import annotations

import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from datetime import date
from importlib import metadata
from pathlib import Path

from .config import APP_DIR, OLLAMA_MODELS_DIR, PROJECT_DIR, PROJECTS_DIR

LOW_DISK_GB = 15  # a long talk's video, clips and temporary files need several
FULL_DISK_GB = 5
OLD_DOWNLOADER_DAYS = 45  # YouTube changes often; older versions start to fail


@dataclass(frozen=True)
class Check:
    id: str
    title: str
    state: str  # "ok", "warn" or "bad"
    text: str
    fix: str = ""  # "repair", "update", "storage" or "browser"
    fix_label: str = ""


def _speech() -> Check:
    from .transcription import model_ready

    title = "Speech to text"
    if model_ready():
        return Check("speech", title, "ok", "Ready. Talks are transcribed on this PC, for free.")
    return Check(
        "speech",
        title,
        "bad",
        "The speech model is missing. It downloads by itself with the first talk (1.7 GB), or "
        "now with Repair.",
        "repair",
        "Repair",
    )


def _model_files_complete(manifest: Path) -> bool:
    """Is every file named in one local model's list there, at its full size?"""
    try:
        listed = json.loads(manifest.read_text(encoding="utf-8"))
        parts = [listed["config"], *listed["layers"]]
        blobs = OLLAMA_MODELS_DIR / "blobs"
        return all(
            (blobs / part["digest"].replace(":", "-")).stat().st_size == part["size"]
            for part in parts
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def _local_ai() -> Check:
    title = "Free AI on this PC"
    library = OLLAMA_MODELS_DIR / "manifests" / "registry.ollama.ai" / "library"
    program = (APP_DIR / "ollama" / "ollama.exe").is_file()
    models = [path for path in library.glob("qwen3*/*") if path.is_file()]
    if program and any(_model_files_complete(path) for path in models):
        return Check("local_ai", title, "ok", "Ready. It chooses clips when ChatGPT can't be used.")
    return Check(
        "local_ai",
        title,
        "warn",
        "Not complete. Without it there is no backup when ChatGPT can't choose the clips.",
        "repair",
        "Repair",
    )


def _video_tools() -> Check:
    title = "Video tools"
    try:
        from imageio_ffmpeg import get_ffmpeg_exe

        found = Path(get_ffmpeg_exe()).is_file() or bool(shutil.which(get_ffmpeg_exe()))
    except Exception:  # the package itself may be damaged
        found = False
    if found:
        return Check("video", title, "ok", "Ready. Clips and captions are made on this PC.")
    return Check("video", title, "bad", "Missing, so no clips can be made.", "repair", "Repair")


def _downloader(today: date | None = None) -> Check:
    title = "YouTube downloader"
    try:
        version = metadata.version("yt-dlp")
    except metadata.PackageNotFoundError:
        return Check(
            "youtube", title, "bad", "Missing, so no talk can be fetched.", "repair", "Repair"
        )
    match = re.match(r"(\d{4})\.(\d{1,2})\.(\d{1,2})", version)
    try:
        made = date(*map(int, match.groups())) if match else None
    except ValueError:
        made = None
    if made is None:
        return Check("youtube", title, "ok", f"Version {version}.", "update", "Check for update")
    shown = f"{made.day} {made:%b %Y}"
    if ((today or date.today()) - made).days > OLD_DOWNLOADER_DAYS:
        return Check(
            "youtube",
            title,
            "warn",
            f"The version from {shown} is getting old. YouTube changes often, so update it if "
            "downloads fail.",
            "update",
            "Update",
        )
    return Check(
        "youtube", title, "ok", f"Ready (version from {shown}).", "update", "Check for update"
    )


def update_downloader() -> Check:
    """Install the newest YouTube downloader and say what came of it.

    pip also reports success when it could not look for a newer version, so
    "newest" is only said when the download site could be reached.
    """
    title = "YouTube downloader"
    try:
        before = metadata.version("yt-dlp")
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-U", "yt-dlp[default]"],
            check=True,
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        importlib.invalidate_caches()
        after = metadata.version("yt-dlp")
        if after == before:
            with urllib.request.urlopen("https://pypi.org/simple/yt-dlp/", timeout=15):
                pass
    except Exception as exc:
        print(f"[health] The YouTube downloader was not updated: {exc}")
        return Check(
            "youtube",
            title,
            "warn",
            "Could not check for an update. Check your internet connection and try again.",
            "update",
            "Try again",
        )
    if after != before:
        text = f"Updated to version {after}. Restart the app to use it."
    else:
        text = f"You have the newest version ({after})."
    return Check("youtube", title, "ok", text)


def _graphics_card() -> str:
    """The NVIDIA card's name, or "" when there is none."""
    program = shutil.which("nvidia-smi")
    if not program:
        return ""
    try:
        answer = subprocess.run(
            [program, "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    lines = answer.stdout.strip().splitlines() if answer.returncode == 0 else []
    return lines[0].strip() if lines else ""


def _graphics() -> Check:
    title = "Graphics card"
    name = _graphics_card()
    if not name:
        return Check(
            "graphics", title, "ok", "No NVIDIA card found. Everything works, only slower."
        )
    try:
        metadata.version("nvidia-cublas-cu12")
        metadata.version("nvidia-cudnn-cu12")
    except metadata.PackageNotFoundError:
        return Check(
            "graphics",
            title,
            "warn",
            f"{name} found, but the files that use it are missing, so transcribing is slow.",
            "repair",
            "Repair",
        )
    return Check("graphics", title, "ok", f"{name} speeds up transcribing.")


def _folder_size(folder: Path) -> int:
    total, waiting = 0, [str(folder)]
    while waiting:
        try:
            with os.scandir(waiting.pop()) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            waiting.append(entry.path)
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def _disk() -> Check:
    title = "Disk space"
    free = shutil.disk_usage(PROJECT_DIR).free / 1e9
    projects = _folder_size(PROJECTS_DIR) / 1e9
    text = f"{free:.0f} GB free. Your projects use {projects:.1f} GB."
    if free < FULL_DISK_GB:
        return Check("disk", title, "bad", f"Almost full: {text}", "storage", "Free up space")
    if free < LOW_DISK_GB:
        return Check("disk", title, "warn", f"Getting low: {text}", "storage", "Free up space")
    return Check("disk", title, "ok", text)


CHECKS = (
    ("Speech to text", _speech),
    ("Free AI on this PC", _local_ai),
    ("Video tools", _video_tools),
    ("YouTube downloader", _downloader),
    ("Graphics card", _graphics),
    ("Disk space", _disk),
)


def run(progress=None) -> list[Check]:
    """Every check. One that fails itself is reported, and the rest still run.

    ``progress(done, total)`` is called after each one."""
    results: list[Check] = []
    for title, check in CHECKS:
        if progress:
            progress(len(results), len(CHECKS))
        try:
            results.append(check())
        except Exception as exc:
            results.append(
                Check(title, title, "warn", f"Could not be checked ({type(exc).__name__}).")
            )
    return results
