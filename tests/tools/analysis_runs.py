"""Repeated end-to-end clip-analysis runs, with OpenAI token counts.

Runs the app's clip analysis on saved talks several times per length setting
and records each run's clips (range, score, reason, first and last 150
characters), every ranked candidate (``considered``) and the tokens each
model request used. Nothing is written to ``projects/`` or ``runtime/``: the
analysis cache goes to OUT_DIR and ``APP_DIR`` is redirected there too.

This sends each transcript to the analysis model (ChatGPT when
``OPENAI_API_KEY`` is set), so every run costs tokens: a 9.5-minute talk uses
about 12,000 per run. Ask the user before a batch, and start small (one talk,
``--runs 1``). On 2026-11-25 the full 7-talk × 3 × 2 batch used up the API
limit after 29 runs. Don't run it while the app is creating clips.

Usage (from the project folder):
    .\\runtime\\python\\python.exe tests\\tools\\analysis_runs.py OUT_DIR [--runs 3]
        [--lengths 60,120] [--talk SUBSTRING ...]

Writes OUT_DIR\\runs.json and prints a per-talk summary.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from boundary_report import project_pauses  # noqa: E402

from mwn_app import clip_engine  # noqa: E402
from mwn_app.semantic_boundaries import build_thought_units, units_as_entries  # noqa: E402

_LOCAL = threading.local()
_original_response_text = clip_engine._response_text


def _recording_response_text(payload):
    """Record each OpenAI response's token use for the run on this thread."""
    usage = payload.get("usage") if isinstance(payload, dict) else None
    calls = getattr(_LOCAL, "calls", None)
    if calls is not None and isinstance(usage, dict):
        calls.append(
            {
                "input": int(usage.get("input_tokens") or 0),
                "output": int(usage.get("output_tokens") or 0),
                "total": int(usage.get("total_tokens") or 0),
            }
        )
    return _original_response_text(payload)


def short(text: str, size: int, tail: bool = False) -> str:
    text = " ".join(str(text).split())
    if len(text) <= size:
        return text
    return "…" + text[-size:] if tail else text[:size] + "…"


def talk_entries(project: Path, pause_cache: Path) -> list[dict[str, Any]]:
    payload = json.loads((project / "transcript.json").read_text(encoding="utf-8"))
    pauses = project_pauses(project, pause_cache)
    return units_as_entries(build_thought_units(payload, audio_pauses=pauses))


def one_run(name, entries, max_seconds, run_no, out: Path) -> dict[str, Any]:
    _LOCAL.calls = []
    cache = out / "caches" / f"{name[:40]}-{max_seconds}-{run_no}.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.unlink(missing_ok=True)
    started = time.monotonic()
    error = ""
    try:
        clips = clip_engine._two_pass_highlight_scores(entries, max_seconds, cache_path=cache)
    except Exception as exc:  # noqa: BLE001 - a failed run is a result too
        clips, error = [], f"{type(exc).__name__}: {exc}"
    saved = json.loads(cache.read_text(encoding="utf-8")) if cache.is_file() else {}
    calls = _LOCAL.calls
    return {
        "talk": name,
        "max_seconds": max_seconds,
        "run": run_no,
        "seconds": round(time.monotonic() - started, 1),
        "error": error,
        "tokens": sum(call["total"] for call in calls),
        "calls": len(calls),
        "clips": [
            {
                "start": round(clip["start"], 2),
                "end": round(clip["end"], 2),
                # The parts added up for a stitched clip (2.9.0).
                "duration": round(clip.get("duration", clip["end"] - clip["start"]), 1),
                "segments": clip.get("segments", []),
                "cut_out": clip.get("cut_out", ""),
                "score": clip.get("score"),
                "reason": clip.get("reason", ""),
                "context_label": clip.get("context_label", ""),
                "part": clip.get("part", ""),
                "first": short(clip.get("text", ""), 150),
                "last": short(clip.get("text", ""), 150, tail=True),
            }
            for clip in clips
        ],
        "considered": saved.get("considered", []),
        "story_map": saved.get("story_map"),
        "route": saved.get("route", ""),
        "gate_rejections": saved.get("gate_rejections", {}),
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--lengths", default="60,120")
    parser.add_argument("--talk", action="append", default=[])
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    clip_engine.APP_DIR = out
    clip_engine._response_text = _recording_response_text
    projects = [
        p
        for p in sorted((ROOT / "projects").iterdir())
        if (p / "transcript.json").is_file()
        and (not args.talk or any(t.lower() in p.name.lower() for t in args.talk))
    ]
    lengths = [int(value) for value in args.lengths.split(",")]
    talks = {p.name.split(" [")[0][:48]: talk_entries(p, out / "pauses") for p in projects}
    jobs = [
        (name, entries, length, run)
        for name, entries in talks.items()
        for length in lengths
        for run in range(1, args.runs + 1)
    ]

    progress_lock = threading.Lock()

    def run_talk(name):
        done = []
        for job in jobs:
            if job[0] != name:
                continue
            done.append(one_run(*job, out))
            # Saved after every run, so a stopped batch still shows its tokens.
            with progress_lock, (out / "runs.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps(done[-1], ensure_ascii=False) + "\n")
        return done

    with ThreadPoolExecutor(max_workers=len(talks)) as pool:
        results = [run for runs in pool.map(run_talk, talks) for run in runs]
    (out / "runs.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    total = 0
    for run in results:
        total += run["tokens"]
        picks = ", ".join(f"{c['start']:.0f}-{c['end']:.0f}s ({c['score']})" for c in run["clips"])
        print(
            f"{run['talk'][:38]:38} {run['max_seconds']:>3}s #{run['run']} "
            f"{len(run['clips'])} clips  {run['tokens']:>6} tok  {picks} {run['error'][:80]}"
        )
    print(f"total OpenAI tokens: {total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
