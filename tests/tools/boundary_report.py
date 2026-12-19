"""Offline clip-boundary report: no AI model, nothing written to the projects.

Builds thought units for every saved project exactly as
``clip_engine.create_instagram_clips`` does (transcript.json plus pauses from
the audio), then reports how many clean starts, clean ends and valid clip
ranges each talk has, and lists every clean edge with the words around it so
a person can read them.

Usage (from the project folder):
    .\\runtime\\python\\python.exe tests\\tools\\boundary_report.py OUT_DIR [PROJECT_DIR ...]

Writes OUT_DIR\\summary.json (numbers per talk) and OUT_DIR\\edges.txt (the
clean starts and ends). Audio pauses are cached in OUT_DIR\\pauses so a
re-run after a rule change takes seconds.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from mwn_app.clip_engine import detect_audio_pauses  # noqa: E402
from mwn_app.semantic_boundaries import (  # noqa: E402
    BOUNDARY_ENGINE_VERSION,
    build_thought_units,
    units_as_entries,
    validate_candidate,
)


def valid_ranges(entries: list[dict[str, Any]], limit: float) -> int:
    """Number of distinct complete 25 s-to-``limit`` ranges in the talk."""
    found = set()
    for first in range(len(entries)):
        for last in range(first, len(entries)):
            if entries[last]["end"] - entries[first]["start"] > limit:
                break
            repaired = validate_candidate(entries, first, last, int(limit))
            if repaired:
                found.add(repaired)
    return len(found)


def longest_without_edges(entries: list[dict[str, Any]]) -> float:
    """Longest stretch of the talk (seconds) with no clean start or end in it."""
    edges = [entries[0]["start"]] if entries else []
    for entry in entries:
        if entry["starts_cleanly"]:
            edges.append(entry["start"])
        if entry["ends_cleanly"]:
            edges.append(entry["end"])
    if entries:
        edges.append(entries[-1]["end"])
    edges.sort()
    return round(max((b - a for a, b in zip(edges, edges[1:])), default=0.0), 1)


def project_pauses(project: Path, cache_dir: Path) -> list[tuple[float, float]]:
    cache = cache_dir / f"{project.name[:60]}.json"
    if cache.is_file():
        return [
            (float(item[0]), float(item[1]))
            for item in json.loads(cache.read_text(encoding="utf-8"))
        ]
    source = next((p for p in project.iterdir() if p.name.startswith("source.")), None)
    pauses = detect_audio_pauses(source) if source else []
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(pauses), encoding="utf-8")
    return pauses


def short(text: str, size: int, tail: bool = False) -> str:
    text = " ".join(str(text).split())
    if len(text) <= size:
        return text
    return "…" + text[-size:] if tail else text[:size] + "…"


def report(projects: list[Path], out: Path) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {"boundary_engine_version": BOUNDARY_ENGINE_VERSION, "talks": {}}
    lines: list[str] = []
    for project in projects:
        transcript = project / "transcript.json"
        if not transcript.is_file():
            continue
        payload = json.loads(transcript.read_text(encoding="utf-8"))
        pauses = project_pauses(project, out / "pauses")
        entries = units_as_entries(build_thought_units(payload, audio_pauses=pauses))
        name = project.name.split(" [")[0][:48]
        stats = {
            "units": len(entries),
            "clean_starts": sum(e["starts_cleanly"] for e in entries),
            "clean_ends": sum(e["ends_cleanly"] for e in entries),
            "valid_25_60": valid_ranges(entries, 60),
            # The longer-clip limit (90 s until 2.8.15).
            "valid_25_120": valid_ranges(entries, 120),
            # No clip can start or end inside this stretch (2.9.1).
            "longest_no_edge_s": longest_without_edges(entries),
        }
        summary["talks"][name] = stats
        lines.append(f"\n##### {name} | " + " | ".join(f"{k} {v}" for k, v in stats.items()))
        for index, entry in enumerate(entries):
            before = entries[index - 1]["text"] if index else ""
            after = entries[index + 1]["text"] if index + 1 < len(entries) else ""
            if entry["starts_cleanly"]:
                lines.append(
                    f"START {entry['start']:7.1f}s  [{short(before, 45, tail=True)}] ▶ {short(entry['text'], 70)}"
                )
            if entry["ends_cleanly"]:
                lines.append(
                    f"END   {entry['end']:7.1f}s  {short(entry['text'], 70, tail=True)} ◀ [{short(after, 45)}]"
                )
    (out / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (out / "edges.txt").write_text("\n".join(lines), encoding="utf-8")
    return summary


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    out = Path(argv[0])
    projects = [Path(p) for p in argv[1:]] or sorted(
        p for p in (ROOT / "projects").iterdir() if p.is_dir()
    )
    summary = report(projects, out)
    print(f"boundary engine {summary['boundary_engine_version']}")
    for name, stats in summary["talks"].items():
        print(f"  {name[:40]:40} " + " | ".join(f"{k} {v:4}" for k, v in stats.items()))
    print(f"edge listing: {out / 'edges.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
