"""Command-line entry points for desktop startup, worker jobs, and model setup.

Imports happen inside each branch so a worker loads only what its job needs.
The clip-creation worker (``--extract-clips``) never imports the desktop UI or
Whisper (``faster_whisper`` / ``ctranslate2``), leaving their memory free for
the local AI model.
"""

from __future__ import annotations

import json
import sys


def _job_payload(arguments: list[str], flag: str) -> dict:
    index = arguments.index(flag)
    if index + 1 >= len(arguments):
        raise SystemExit(f"{flag} requires a JSON job payload")
    return json.loads(arguments[index + 1])


def main(argv: list[str] | None = None) -> int:
    from . import keys

    keys.load()  # the ones saved on the Setup tab
    arguments = list(sys.argv[1:] if argv is None else argv)
    if "--extract-clips" in arguments:
        from .transcription import run_clip_job

        job = _job_payload(arguments, "--extract-clips")
        run_clip_job(
            job["project_dir"],
            job.get("allow_longer", False),
            job.get("redo", False),
        )
        return 0
    if "--worker" in arguments:
        from .transcription import run_job

        job = _job_payload(arguments, "--worker")
        run_job(
            job["url"],
            job["lang"],
            job["task"],
            job.get("make_clips", False),
            job.get("allow_longer", False),
        )
        return 0
    if "--download-model" in arguments:
        from .transcription import ensure_model

        def progress(fraction, done, total):
            print(
                f"\r  Whisper Large v3 Turbo: {fraction * 100:5.1f}%   "
                f"({done / 1e9:.2f} / {total / 1e9:.2f} GB)   ",
                end="",
                flush=True,
            )

        ensure_model(progress)
        print("\n  Model ready.")
        return 0
    from .ui import run_gui

    run_gui()
    return 0


if __name__ == "__main__":
    if sys.stdout is None:
        sys.stdout = open("NUL", "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open("NUL", "w", encoding="utf-8")
    raise SystemExit(main())
