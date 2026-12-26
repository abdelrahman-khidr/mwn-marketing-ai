"""Which clips are next to upload and which are uploaded already (2.15.0).

The mark is kept with the clip in its project's ``project.json``, so it goes
when the clip is deleted and stays when the clip is edited:

* ``upload``: "queued", "uploaded" or "none". A clip without it counts as
  uploaded when the app published it to Instagram.
* ``upload_order``: its place in the queue, lowest first.
* ``uploaded_at``: when it was marked, or published.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .utilities import _rebase_project_path, write_json_atomic

STATES = ("queued", "uploaded", "none")


@dataclass(frozen=True)
class Entry:
    project_dir: str
    project: str  # the talk's title
    saved_path: str  # the clip's path as project.json has it: its name there
    clip: dict[str, Any]  # a copy whose files are where the project is now

    @property
    def state(self) -> str:
        return state(self.clip)

    @property
    def name(self) -> str:
        return Path(self.saved_path).stem


def state(clip: dict[str, Any]) -> str:
    chosen = clip.get("upload")
    if chosen in STATES:
        return chosen
    published = clip.get("instagram_permalink") or clip.get("instagram_media_id")
    return "uploaded" if published else "none"


def when_uploaded(clip: dict[str, Any]) -> str:
    return str(clip.get("uploaded_at") or clip.get("instagram_published_at") or "")


def entries(projects) -> list[Entry]:
    """Every clip of the saved projects (each with its ``_dir``), in their order."""
    found = []
    for project in projects:
        folder = project["_dir"]
        for clip in project.get("clips") or []:
            if not isinstance(clip, dict) or not clip.get("path"):
                continue
            old = clip.get("project_dir") or project.get("project_dir") or folder
            moved = {
                **clip,
                **{
                    field: _rebase_project_path(clip.get(field), old, folder)
                    for field in ("path", "poster", "srt")
                },
                "project_dir": folder,
            }
            title = str(project.get("title") or "Video")
            found.append(Entry(folder, title, str(clip["path"]), moved))
    return found


def _place(clip) -> float:
    value = clip.get("upload_order")
    return float(value) if isinstance(value, (int, float)) else float("inf")


def queue(found: list[Entry]) -> list[Entry]:
    return sorted((item for item in found if item.state == "queued"), key=lambda i: _place(i.clip))


def uploaded(found: list[Entry]) -> list[Entry]:
    """The newest first."""
    done = [item for item in found if item.state == "uploaded"]
    return sorted(done, key=lambda item: when_uploaded(item.clip), reverse=True)


def to_choose(found: list[Entry], search: str = "") -> list[Entry]:
    """The other clips: the newest project first and its best score first."""
    words = search.lower().split()
    places = {folder: n for n, folder in enumerate(dict.fromkeys(i.project_dir for i in found))}
    kept = [
        item
        for item in found
        if item.state == "none"
        and all(
            word in f"{item.project} {item.name} {item.clip.get('title') or ''}".lower()
            for word in words
        )
    ]
    return sorted(
        kept, key=lambda i: (places[i.project_dir], -float(i.clip.get("score") or 0), i.name)
    )


def _change(item: Entry, **changes) -> None:
    """Save marks in the clip's manifest, read fresh so that nothing else is undone."""
    path = Path(item.project_dir) / "project.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    for clip in manifest.get("clips", []):
        # The clip page may have rewritten the path after the project was moved.
        if isinstance(clip, dict) and clip.get("path") in (item.saved_path, item.clip["path"]):
            clip.update(changes)
            for name in [name for name, value in changes.items() if value is None]:
                clip.pop(name, None)
            break
    else:
        raise ValueError("This clip is no longer in its project.")
    write_json_atomic(path, manifest)
    item.clip.update(changes)


def add_to_queue(found: list[Entry], item: Entry) -> None:
    last = max((_place(i.clip) for i in queue(found) if i.clip.get("upload_order") is not None), default=0)
    changes = {"upload": "queued", "upload_order": last + 1}
    if item.state == "uploaded" and when_uploaded(item.clip):
        changes["uploaded_at"] = when_uploaded(item.clip)  # for ``leave_queue``
    _change(item, **changes)


def leave_queue(item: Entry) -> None:
    """Out of the queue. A clip queued to be posted again is uploaded as before."""
    before = "uploaded" if item.clip.get("uploaded_at") else "none"
    _change(item, upload=before, upload_order=None)


def mark_uploaded(item: Entry) -> None:
    _change(
        item,
        upload="uploaded",
        upload_order=None,
        uploaded_at=datetime.now().isoformat(timespec="seconds"),
    )


def unmark(item: Entry) -> None:
    """Neither in the queue nor uploaded."""
    _change(item, upload="none", upload_order=None, uploaded_at=None)


def move(found: list[Entry], item: Entry, to: int) -> None:
    """Put a queued clip at place ``to`` (0 is next)."""
    waiting = queue(found)
    waiting.remove(item)
    waiting.insert(max(0, min(to, len(waiting))), item)
    for place, other in enumerate(waiting, 1):
        if other.clip.get("upload_order") != place:
            _change(other, upload_order=place)


def find(found: list[Entry], project_dir, clip_path) -> Entry | None:
    """The clip of that name in that project."""
    folder, name = Path(project_dir), Path(str(clip_path)).name
    return next(
        (i for i in found if Path(i.project_dir) == folder and Path(i.saved_path).name == name),
        None,
    )


def set_mark(found: list[Entry], item: Entry, mark: str, on: bool) -> None:
    """Switch "queued" or "uploaded" on or off for a clip (the Studio's toggles)."""
    if mark == "queued":
        add_to_queue(found, item) if on else leave_queue(item)
    else:
        mark_uploaded(item) if on else unmark(item)


def published(clip: dict[str, Any]) -> None:
    """The app has just published this clip: it leaves the queue."""
    folder = str(clip.get("project_dir") or Path(clip["path"]).parent)
    mark_uploaded(Entry(folder, "", str(clip["path"]), dict(clip)))
