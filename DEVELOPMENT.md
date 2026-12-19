# Development

## Requirements

- Windows 10/11 for the full desktop experience and bundled runtime workflow.
- Python 3.13 for the current dependency set. The app also uses tkinter, shipped with the portable Python that setup downloads.
- Internet for initial setup, public YouTube downloads, and OpenAI social post or cover-title generation.
- An OpenAI API key for the clip analysis (ChatGPT), and a locally installed Qwen3 Ollama model for the analysis without a key or when ChatGPT fails. NVIDIA acceleration is optional; CPU fallback is retained.

## Setup

Run `Install.bat` for the portable runtime. It installs Python, Ollama, `requirements.txt`, and the Whisper Large v3 Turbo checkpoint under `runtime/`. It creates fresh project and output folders and does not copy data or models from older installations.

Development uses the same project-local Python as the app (`runtime\python`); there is no separate virtual environment. Install the check tools once with `.\runtime\python\python.exe -m pip install -r requirements-dev.txt` (Ruff, Mypy). Do not commit `runtime/`, `projects/`, `outputs/`, credentials, logs, or generated media.

## Change guidelines

- Keep project-owned caches and data beneath `PROJECT_DIR` using `mwn_app.config`.
- Keep Tk work on the UI thread; send long work to the worker or a background thread and report progress through existing callbacks.
- Keep clip analysis local. Do not add an automatic Ollama model pull or heuristic score fallback.
- Preserve the timestamp and transcript evidence when changing clip ranking or captions.
- OpenAI API calls must remain transcript-bounded and free of image uploads; a social-post API failure must not discard a rendered clip. Never log the API key.
- Keep legacy manifest fields and relative project path handling stable.
- Update the focused unit tests and `CHANGELOG.md` (kept locally, not in the repository) when changing user workflows.

## Useful commands

```powershell
$python = ".\runtime\python\python.exe"
& $python -m compileall -q mwn_app tests
& $python -m unittest discover -s tests -v
& $python -m pip check
& $python -m ruff format --check .
& $python -m ruff check .
& $python -m mypy
```

All tests live in `tests/`.
