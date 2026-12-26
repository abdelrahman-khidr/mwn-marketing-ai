"""Shared text, path, and transcript helpers."""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import threading
from pathlib import Path


class Cancelled(Exception):
    pass


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def dir_size(path: Path) -> int:
    total = 0
    if path.exists():
        for f in path.rglob("*"):
            try:
                if f.is_file():
                    total += f.stat().st_size
            except OSError:
                pass
    return total


def safe_name(text: str, limit: int = 90) -> str:
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", text).strip(" .")
    return (text[:limit].strip(" .")) or "transcript"


def _rebase_project_path(value, old_project_dir, new_project_dir):
    """Resolve a saved project path after its complete folder has moved."""
    if not value:
        return value
    old_project_dir = Path(old_project_dir)
    new_project_dir = Path(new_project_dir)
    try:
        saved_path = Path(value)
        if saved_path.is_absolute():
            return str(new_project_dir / saved_path.relative_to(old_project_dir))
        return str(new_project_dir / saved_path)
    except (OSError, ValueError):
        return value


def clean_post_text(text: str) -> str:
    """Remove internal hook markers from ready-to-publish copy.

    Only a "Hook:" label at the start of a line and the #hook hashtag are
    removed. The ordinary word ("off the hook") is kept (audit F10).
    """
    text = re.sub(r"(?im)^\s*(?:hook|الخطّاف|الخطاف)\s*[:：]\s*", "", str(text))
    text = re.sub(r"(?i)#hook\b", "", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    # Removing a marker can leave a space at the start or end of a line.
    text = re.sub(r"(?m)^[ \t]+|[ \t]+$", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def post_error_message(error, limit: int = 320) -> str:
    """Card text for a failed post: shortened at a word, with one retry hint."""
    error = str(error or "").strip()
    if len(error) > limit:
        error = error[:limit].rsplit(" ", 1)[0].rstrip(" .,;:") + "…"
    hint = "" if "to try again" in error.lower() else " To try again: More, then Write post text."
    return "Post text could not be generated: " + error + hint


def post_text_preview(text: str, caption_limit: int = 220, hashtag_limit: int | None = None) -> str:
    """Show a readable caption preview without cutting hashtags in half.

    Every paragraph of the caption is kept: only a last paragraph made of
    hashtags alone is treated as the hashtag line. (Until 2.9.6 everything
    after the first blank line was dropped except its hashtags, so a post
    edited into several paragraphs showed only its first one.)
    """
    cleaned = clean_post_text(text)
    paragraphs = cleaned.split("\n\n")
    if len(paragraphs) > 1 and re.fullmatch(r"\s*(?:#[^\s#]+\s*)+", paragraphs[-1]):
        caption = "\n\n".join(paragraphs[:-1])
        tags = " ".join(re.findall(r"#[^\s#]+", paragraphs[-1]))
    else:
        caption, tags = cleaned, ""
    if len(caption) > caption_limit:
        caption = caption[:caption_limit].rstrip() + "…"
    if hashtag_limit is not None and len(tags) > hashtag_limit:
        tags = tags[:hashtag_limit].rsplit(" ", 1)[0].rstrip() + "…"
    return caption + (("\n" + tags) if tags else "")


def reveal_in_explorer(path) -> bool:
    """Open File Explorer on ``path``'s folder with exactly that file selected.

    ``explorer /select,<path>`` misreads long paths with characters such as a
    curly apostrophe and can select a different file, so this uses the shell
    API (SHOpenFolderAndSelectItems) directly. Falls back to opening the folder.
    Returns True when the file was selected.
    """
    target = Path(path).resolve()
    if os.name == "nt":
        try:
            import ctypes

            shell32 = ctypes.windll.shell32
            ole32 = ctypes.windll.ole32
            ole32.CoInitializeEx(None, 0x2)  # apartment-threaded; harmless if already set
            shell32.ILCreateFromPathW.restype = ctypes.c_void_p
            shell32.ILCreateFromPathW.argtypes = [ctypes.c_wchar_p]
            shell32.SHOpenFolderAndSelectItems.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint,
                ctypes.c_void_p,
                ctypes.c_ulong,
            ]
            shell32.ILFree.argtypes = [ctypes.c_void_p]
            item = shell32.ILCreateFromPathW(str(target))
            if item:
                try:
                    if shell32.SHOpenFolderAndSelectItems(item, 0, None, 0) == 0:
                        return True
                finally:
                    shell32.ILFree(item)
        except (AttributeError, OSError):
            pass
        os.startfile(str(target.parent))
    return False


def kill_process_tree(proc) -> None:
    """Stop a child process and everything it started (FFmpeg, yt-dlp merges).

    ``Popen.terminate`` on Windows ends only the direct child, leaving FFmpeg
    renders running and holding project files open.
    """
    if proc is None or proc.poll() is not None:
        return
    try:
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        pass
    if proc.poll() is None:
        try:
            proc.terminate()
        except OSError:
            pass


def write_json_atomic(path, data) -> None:
    """Write JSON through a sibling temporary file so readers never see a partial file."""
    path = Path(path)
    temporary_path = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temporary_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


POST_COPY_FIELDS = ("post_text", "post_text_error", "title", "hook")


# The Uploads tab's marks (2.15.0): changed there and by publishing only, so an
# older copy of the clip never undoes them.
UPLOAD_FIELDS = ("upload", "upload_order", "uploaded_at")


def merge_post_copy(manifest_path, generated_clips) -> dict:
    """Apply background post copy to a saved manifest without undoing gallery edits.

    The gallery opens before social copy finishes, so the saved manifest may
    already contain trims, re-renders, or deleted clips. Only post-copy fields
    are applied, deleted clips stay deleted, and copy the user edited or
    regenerated meanwhile wins over the background result.
    """
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    generated = {item.get("path"): item for item in generated_clips or [] if isinstance(item, dict)}
    for saved in manifest.get("clips", []):
        if not isinstance(saved, dict):
            continue
        fresh = generated.get(saved.get("path"))
        if fresh is None:
            continue
        if saved.get("post_text"):
            fresh["post_text"] = saved["post_text"]
            fresh["post_text_error"] = saved.get("post_text_error", "")
            continue
        for field in POST_COPY_FIELDS:
            if field in fresh:
                saved[field] = fresh[field]
    write_json_atomic(manifest_path, manifest)
    return manifest


DELETED_MARKER = ".mwn-deleted"


def _force_remove(function, path, _error) -> None:
    """rmtree error hook: clear read-only flags and retry once."""
    try:
        os.chmod(path, 0o700)
        function(path)
    except OSError:
        pass


def delete_project_folder(path, attempts: int = 6, wait: float = 0.25) -> list[str]:
    """Delete a project folder completely; return files that could not be removed.

    Windows often keeps a just-deleted file "pending" for a moment (antivirus,
    Explorer thumbnails, a closing video player), so removing the now-empty
    folder fails once and used to leave an empty folder behind. This retries,
    and if something stays locked it marks the folder so the app hides it and
    finishes the job later (``sweep_deleted_projects``).
    """
    import shutil
    import time

    path = Path(path)
    for attempt in range(attempts):
        if not path.exists():
            return []
        shutil.rmtree(path, onexc=_force_remove)
        if not path.exists():
            return []
        time.sleep(wait * (attempt + 1))
    try:
        (path / DELETED_MARKER).write_text("deleted in MWN\n", encoding="utf-8")
    except OSError:
        pass
    return sorted(
        str(item.relative_to(path))
        for item in path.rglob("*")
        if item.is_file() and item.name != DELETED_MARKER
    )


def sweep_deleted_projects(projects_dir, empty_age_seconds: float = 600) -> int:
    """Finish deleting leftovers in the projects folder; return folders removed.

    Removes folders marked deleted by the app, and folders with no files at
    all that are older than ``empty_age_seconds`` (a new project is only empty
    for a moment while its job starts, so recent empty folders are left).
    """
    import shutil
    import time

    projects_dir = Path(projects_dir)
    if not projects_dir.is_dir():
        return 0
    removed = 0
    now = time.time()
    for folder in projects_dir.iterdir():
        try:
            if (
                not folder.is_dir()
                or (folder / "project.json").exists()
                and not (folder / DELETED_MARKER).exists()
            ):
                continue
            marked = (folder / DELETED_MARKER).exists()
            empty = not any(item.is_file() for item in folder.rglob("*"))
            old = now - folder.stat().st_mtime > empty_age_seconds
            if marked or (empty and old):
                shutil.rmtree(folder, onexc=_force_remove)
                removed += not folder.exists()
        except OSError:
            continue
    return removed


def update_saved_clip(project_dir, clip_path, changes) -> dict:
    """Save a re-rendered/trimmed clip's fields into the project manifest.

    Reads the manifest fresh and never writes post-copy fields from ``changes``:
    the background job may have saved post text while the clip was rendering,
    and an older in-memory copy of the clip must not erase it.
    """
    manifest_path = Path(project_dir) / "project.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    target = str(clip_path)
    for item in manifest.get("clips", []):
        if isinstance(item, dict) and item.get("path") == target:
            item.update(
                {
                    key: value
                    for key, value in changes.items()
                    if key not in (*POST_COPY_FIELDS, *UPLOAD_FIELDS)
                }
            )
    write_json_atomic(manifest_path, manifest)
    return manifest


def save_clip_post_text(project_dir, clip_path, text: str) -> str:
    """Save edited post copy to the matching clip entry in its project manifest."""
    project_dir = Path(project_dir)
    manifest_path = project_dir / "project.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    target_path = str(clip_path)
    clip = next(
        (item for item in manifest.get("clips", []) if item.get("path") == target_path), None
    )
    if clip is None:
        raise ValueError("This clip was not found in its saved project.")
    cleaned = clean_post_text(text)
    if not cleaned:
        raise ValueError("Post text can't be empty.")
    if re.search(r"\bspeaker\b", cleaned, flags=re.IGNORECASE):
        raise ValueError("Post text can't contain the word 'speaker'.")
    clip["post_text"] = cleaned
    clip.pop("post_text_error", None)
    write_json_atomic(manifest_path, manifest)
    return cleaned


def srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def _split_timed_text(text, start, end):
    """Split untimed text into word records across its known interval."""
    tokens = str(text or "").split()
    if not tokens:
        return []
    start, end = float(start), max(float(start), float(end))
    weights = [max(1, len(token)) for token in tokens]
    total_weight = sum(weights)
    elapsed_weight = 0
    duration = end - start
    result = []
    for index, (token, weight) in enumerate(zip(tokens, weights)):
        word_start = start + duration * elapsed_weight / total_weight
        elapsed_weight += weight
        word_end = (
            end if index == len(tokens) - 1 else start + duration * elapsed_weight / total_weight
        )
        result.append(
            {
                "start": word_start,
                "end": word_end,
                # Every token keeps its separating space, including the first:
                # cues are regrouped across their boundaries, and a bare first
                # token would fuse with the previous cue's last word.
                # Cue text is stripped when grouped, so no leading space leaks.
                "text": " " + token,
            }
        )
    return result


def _caption_words(segments):
    """Timed words; the first word of each Whisper segment is marked ``segment_start``."""
    words = []
    for segment in segments:
        segment_words = []
        timed = segment.get("words") or []
        if timed:
            for word in timed:
                text = str(word.get("text", ""))
                tokens = text.split()
                if not tokens:
                    continue
                if len(tokens) == 1:
                    segment_words.append(
                        {
                            "start": float(word["start"]),
                            "end": float(word["end"]),
                            "text": text,
                        }
                    )
                else:
                    segment_words.extend(_split_timed_text(text, word["start"], word["end"]))
        else:
            segment_words = _split_timed_text(
                segment.get("text", ""), segment["start"], segment["end"]
            )
        if segment_words:
            segment_words[0]["segment_start"] = True
        words.extend(segment_words)
    return words


_ARABIC_SCRIPT = re.compile(r"[؀-ۿݐ-ݿ]")
_LATIN_SCRIPT = re.compile(r"[A-Za-z]")


def _word_script(text):
    """``"arabic"``, ``"latin"``, or ``None`` for numbers and symbols such as ﷺ."""
    if _ARABIC_SCRIPT.search(text):
        return "arabic"
    if _LATIN_SCRIPT.search(text):
        return "latin"
    return None


# Captions shorter than this flash past unread ("it at the end." for 0.44 s).
MIN_CAPTION_SECONDS = 1.0
# A Whisper segment this short is a fragment of a phrase, not a phrase.
_FRAGMENT_WORDS = 3
_FRAGMENT_SECONDS = 1.0
_PHRASE_START = re.compile(r"^[A-Z](?!['’])")
_MAX_BORROW = 0.5


def _continues_fragment(run, word, script, run_script):
    """True when a new Whisper segment should join the short caption before it.

    Whisper often cuts one spoken phrase into tiny segments ("It's a long
    hadith, so" | "I'll tell the story,"), each of which became a caption of
    well under a second. A capitalised phrase start ("Than I will ever be")
    still begins a new caption; "I", "I'm" and "I'll" are not phrase starts.
    """
    if not run or (script and run_script and script != run_script):
        return False
    if word["start"] - run[-1]["end"] > 0.35:
        return False
    short = len(run) <= _FRAGMENT_WORDS or run[-1]["end"] - run[0]["start"] < _FRAGMENT_SECONDS
    text = word["text"].strip()
    is_phrase_start = bool(_PHRASE_START.match(text)) and not re.match(r"^I\b|^I['’]", text)
    return short and not is_phrase_start


def _caption_runs(words):
    """Split timed words where a caption must end: each new Whisper segment (a
    spoken phrase, usually starting with a capital), a pause over 0.8 s, a
    sentence end, or a switch between Arabic and Latin writing.

    Filling captions to seven words across Whisper segments used to produce
    "They're more alive than most Than I" — a capitalised phrase start in the
    middle of a caption. Segments of a few words that continue the same phrase
    are joined, so they do not flash past as separate captions.
    """
    runs, run = [], []
    run_script = None
    for word in words:
        script = _word_script(word["text"])
        if run and (
            (word.get("segment_start") and not _continues_fragment(run, word, script, run_script))
            or word["start"] - run[-1]["end"] > 0.8
            or (script and run_script and script != run_script)
        ):
            runs.append(run)
            run, run_script = [], None
        run.append(word)
        run_script = run_script or script
        if re.search(r"[.!?؟؛:]$", word["text"].rstrip()):
            runs.append(run)
            run, run_script = [], None
    if run:
        runs.append(run)
    return runs


_BREAK_BEFORE = {
    "and",
    "but",
    "so",
    "because",
    "or",
    "which",
    "that",
    "then",
    "when",
    "if",
    "و",
    "ف",
    "ثم",
    "لكن",
}


def _break_cost(run, index):
    """Cost of ending a caption after ``run[index]`` (lower reads better)."""
    text = run[index]["text"].rstrip()
    if re.search(r"[,،;؛]$", text):
        return 0.0
    following = run[index + 1]
    first = re.sub(r"[^\w؀-ۿ]", "", following["text"].strip().casefold())
    if following.get("segment_start") or first in _BREAK_BEFORE:
        return 0.5
    # Mid-phrase: worth an extra caption to avoid.
    return 2.5


def _split_run(run, max_words, max_seconds):
    """Split one caption run into captions at the best-reading break points.

    Each caption keeps the word and time limits. Among the valid splits, the
    one with the fewest awkward breaks wins: after a comma or before "and" /
    "so" is good, mid-phrase is bad, and captions under a second (which flash
    past) cost extra. Near-ties go to the most even split.
    """
    count = len(run)
    if count == 0:
        return []
    parts_needed = max(
        math.ceil(count / max_words),
        math.ceil((run[-1]["end"] - run[0]["start"]) / max_seconds)
        if max_seconds != float("inf")
        else 1,
        1,
    )
    target = count / min(parts_needed, count)
    best: list[tuple[float, int]] = [(0.0, -1)] + [(math.inf, -1)] * count
    for end in range(1, count + 1):
        for start in range(max(0, end - max_words), end):
            if best[start][0] == math.inf:
                continue
            group = run[start:end]
            duration = group[-1]["end"] - group[0]["start"]
            if len(group) > 1 and duration > max_seconds:
                continue
            cost = 1.0 + 0.1 * abs(len(group) - target)
            if duration < 0.8:
                cost += 2.0
            elif duration < MIN_CAPTION_SECONDS:
                cost += 1.0
            if len(group) == 1 and count > 1:
                cost += 1.5
            if end < count:
                cost += _break_cost(run, end - 1)
            total = best[start][0] + cost
            if total < best[end][0]:
                best[end] = (total, start)
    if best[count][0] == math.inf:
        # No split satisfies the time limit (very slow speech): fall back to
        # word-count limits only.
        return [run[i : i + max_words] for i in range(0, count, max_words)]
    groups, end = [], count
    while end > 0:
        start = best[end][1]
        groups.append(run[start:end])
        end = start
    return list(reversed(groups))


def _hold_short_captions(cues, end_limit=None, minimum=MIN_CAPTION_SECONDS):
    """Keep each caption on screen for ``minimum`` seconds where the next allows.

    A caption is extended into the silence after it, never into the next
    caption and never past ``end_limit`` (the end of a clip).
    """
    for index, cue in enumerate(cues):
        if cue["end"] - cue["start"] >= minimum:
            continue
        limit = cue["start"] + minimum
        if index + 1 < len(cues):
            limit = min(limit, cues[index + 1]["start"])
        if end_limit is not None:
            limit = min(limit, float(end_limit))
        cue["end"] = max(cue["end"], limit)
    # In fast speech there is no silence to extend into. Borrow up to
    # ``_MAX_BORROW`` seconds from a long neighbour instead; the neighbour keeps
    # at least ``minimum`` seconds, so the text lags or leads speech slightly.
    for index, cue in enumerate(cues):
        missing = minimum - (cue["end"] - cue["start"])
        if missing <= 0:
            continue
        if index + 1 < len(cues):
            following = cues[index + 1]
            if abs(following["start"] - cue["end"]) < 0.01:
                spare = (following["end"] - following["start"]) - minimum
                shift = max(0.0, min(missing, spare, _MAX_BORROW))
                if shift:
                    cue["end"] += shift
                    following["start"] += shift
                    missing -= shift
        if missing > 0 and index > 0:
            previous = cues[index - 1]
            if abs(cue["start"] - previous["end"]) < 0.01:
                spare = (previous["end"] - previous["start"]) - minimum
                shift = max(0.0, min(missing, spare, _MAX_BORROW))
                if shift:
                    previous["end"] -= shift
                    cue["start"] -= shift
    return cues


def _group_caption_words(words, max_words, max_seconds, end_limit=None, hold=True):
    """Turn timed words into captions of at most ``max_words`` words.

    A run longer than the limit (in words or seconds) is split into even
    parts — nine words become 5 + 4 rather than 7 + 2 — so no caption is left
    holding a stray word or two.
    """
    max_words = min(7, max(1, int(max_words)))
    words = sorted(words, key=lambda item: (item["start"], item["end"]))
    cues = []
    for run in _caption_runs(words):
        for group in _split_run(run, max_words, max_seconds):
            cues.append(
                {
                    "start": group[0]["start"],
                    "end": group[-1]["end"],
                    "text": "".join(item["text"] for item in group).strip(),
                }
            )
    cues = _sequential_cues(cues)
    return _hold_short_captions(cues, end_limit) if hold else cues


def _sequential_cues(cues):
    fixed = []
    previous_end = None
    for cue in cues:
        if not cue["text"]:
            continue
        if cue["end"] <= cue["start"]:
            # Zero-length word timestamps from Whisper: give a short display time.
            cue["end"] = cue["start"] + 0.2
        if previous_end is not None and cue["start"] < previous_end:
            cue_duration = max(0.2, cue["end"] - cue["start"])
            cue["start"] = previous_end
            cue["end"] = cue["start"] + cue_duration
        fixed.append(cue)
        previous_end = cue["end"]
    return fixed


def caption_cues(segments, max_words=7, max_seconds=3.8):
    """Group timed words into readable cues of no more than seven words."""
    return _group_caption_words(_caption_words(segments), max_words, max_seconds)


def limit_cue_words(cues, max_words=7):
    """Enforce the word cap on existing cues without regrouping across them.

    Saved and user-edited cues are kept exactly as written; only a cue longer
    than ``max_words`` is split, within itself. Regrouping words across cue
    boundaries used to re-cut good captions mid-sentence and mix Arabic and
    English from neighbouring cues into one caption.
    """
    max_words = min(7, max(1, int(max_words)))
    result = []
    for cue in sorted(cues, key=lambda item: (float(item["start"]), float(item["end"]))):
        # An editor's bracket ("He [the Prophet ﷺ] left …", see clip_context)
        # counts as one word and is never split: "He [the" alone on screen for
        # 0.2 s was unreadable.
        text = _join_brackets(str(cue.get("text", "")).strip())
        if not text:
            continue
        start, end = float(cue["start"]), float(cue["end"])
        if len(text.split()) <= max_words:
            result.append({**cue, "start": start, "end": end, "text": _unjoin_brackets(text)})
        else:
            words = _split_timed_text(text, start, end)
            # Saved and edited cues keep their timing; only the split is new.
            for part in _group_caption_words(
                words, max_words, max_seconds=float("inf"), hold=False
            ):
                result.append({**part, "text": _unjoin_brackets(part["text"])})
    return _sequential_cues(result)


_BRACKET_JOIN = "⁠"  # word joiner: not whitespace, so split() keeps it


def _join_brackets(text):
    return re.sub(r"\[[^\]]*\]", lambda m: m.group(0).replace(" ", _BRACKET_JOIN), text)


def _unjoin_brackets(text):
    return str(text).replace(_BRACKET_JOIN, " ")


def caption_cues_for_range(segments, start, end, max_words=7, max_seconds=3.8):
    """Build caption cues from words inside a clip range, preserving word timing."""
    left_bound, right_bound = float(start), float(end)
    words = []
    for word in _caption_words(segments):
        left = max(left_bound, float(word["start"]))
        right = min(right_bound, float(word["end"]))
        if right > left:
            words.append({**word, "start": left, "end": right})
        elif (
            float(word["end"]) <= float(word["start"])
            and left_bound <= float(word["start"]) < right_bound
        ):
            words.append({**word, "start": left, "end": left})
    return _group_caption_words(words, max_words, max_seconds, end_limit=right_bound)


def hms(t: float) -> str:
    t = int(t)
    return f"{t // 3600:02}:{(t % 3600) // 60:02}:{t % 60:02}"


# Transcript files saved in every project folder, in the order they are offered.
PROJECT_TRANSCRIPT_FILES = (
    ("Transcript", "transcript.txt"),
    ("With timestamps", "transcript (timestamps).txt"),
    ("Subtitles (.srt)", "transcript.srt"),
)


def project_summary(project) -> str:
    """'5 clips · 2026-11-25' or 'Transcript · no clips yet · …' for lists."""
    count = len(project.get("clips") or [])
    created = str(project.get("created") or "")[:10]
    text = f"{count} clip{'s' if count != 1 else ''}" if count else "Transcript · no clips yet"
    return text + (f"  ·  {created}" if created else "")


def _search_fold(text: str) -> str:
    """Lowercase without accents, so "khatirah" finds "Khāṭirah"."""
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", str(text or "").casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def search_matches(text: str, query: str) -> bool:
    """True when every word of ``query`` appears in ``text`` (any order, any case)."""
    folded = _search_fold(text)
    return all(word in folded for word in _search_fold(query).split())


def filter_projects(projects, query: str) -> list:
    """Projects whose title or summary contain every word of ``query`` (order kept)."""
    return [
        project
        for project in projects
        if search_matches(f"{project.get('title', '')} {project_summary(project)}", query)
    ]


def project_transcript_files(project_dir) -> list[tuple[str, Path]]:
    """Return (label, path) for each Whisper transcript file the project has."""
    project_dir = Path(project_dir)
    return [
        (label, project_dir / name)
        for label, name in PROJECT_TRANSCRIPT_FILES
        if (project_dir / name).is_file()
    ]


def clip_transcript_text(segments, start: float, end: float, title: str = "", parts=None) -> str:
    """Whisper's transcript for one clip's time range, with source timestamps.

    Uses the original Whisper segments, not the clip's edited captions. A
    segment is included when it overlaps the clip by at least half a second
    (or at all, for very short segments). ``parts`` are a stitched clip's
    kept ranges (2.9.0); a "[cut]" line marks where speech was left out.
    """
    start, end = float(start), float(end)
    ranges = [(float(p["start"]), float(p["end"])) for p in parts or []] or [(start, end)]
    lines = []
    for number, (part_start, part_end) in enumerate(ranges):
        if number:
            lines.append(f"[cut: {hms(ranges[number - 1][1])} – {hms(part_start)} left out]")
        for segment in segments or []:
            try:
                seg_start, seg_end = float(segment["start"]), float(segment["end"])
            except (KeyError, TypeError, ValueError):
                continue
            text = str(segment.get("text", "")).strip()
            if not text:
                continue
            overlap = min(seg_end, part_end) - max(seg_start, part_start)
            if overlap >= min(0.5, max(0.0, seg_end - seg_start) / 2) and overlap > 0:
                lines.append(f"[{hms(seg_start)}] {text}")
    header = f"{title}\n" if title else ""
    joined = f" · {len(ranges)} parts joined" if len(ranges) > 1 else ""
    header += f"Clip {hms(start)} – {hms(end)}{joined} · Whisper transcript\n" + "-" * 60 + "\n\n"
    return header + ("\n".join(lines) if lines else "(No transcript text in this range.)") + "\n"
