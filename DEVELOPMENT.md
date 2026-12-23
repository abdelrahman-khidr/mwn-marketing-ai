# Development

## Requirements

- Windows 10/11 for the full desktop experience and bundled runtime workflow.
- Python 3.13 for the current dependency set. The app also uses tkinter, shipped with the portable Python that setup downloads.
- Internet for initial setup, public YouTube downloads, OpenAI requests, and publishing to Instagram.
- An OpenAI API key for the ChatGPT features (clip analysis, post text, cover titles). Without a key, or when the clip request fails, clips are chosen by the local Qwen3 model that setup installs (unless the user turned that backup off). An NVIDIA card is optional, but on computers that have one setup requires its libraries; CPU fallback is retained.

## Setup

Run `Install.bat` for the portable runtime. It installs Python, Ollama, `requirements.txt`, Deno, the NVIDIA libraries (when there is an NVIDIA card), the Whisper Large v3 Turbo checkpoint and the `qwen3.5:4b` local model under `runtime/`. Every step is numbered and required, and stops setup if it fails. If you add a step to `install.ps1`, update `$StepCount`. It creates fresh project and output folders and does not copy data or models from older installations.

Development uses the same project-local Python as the app (`runtime\python`); there is no separate virtual environment. Install the check tools once with `.\runtime\python\python.exe -m pip install -r requirements-dev.txt` (Ruff, Mypy). Do not commit `runtime/`, `projects/`, `nasheeds/`, `outputs/`, credentials, logs, or generated media; `.gitignore` covers them.

## Change guidelines

- Keep project-owned caches and data beneath `PROJECT_DIR` using `mwn_app.config`.
- Keep Tk work on the UI thread; send long work to the worker or a background thread and report progress through existing callbacks.
- Keep the local clip analysis working as the fallback for ChatGPT. Only `install.ps1` downloads the Ollama model; do not add a model pull to the app, or a heuristic score fallback.
- Take colours from `themes` and controls from `controls`; no colour codes in the window code. Keep every clip card's layout fixed, whatever its text.
- Never add nasheed files to the repository: licences that allow use in a video often forbid passing the file on.
- Preserve the timestamp and transcript evidence when changing clip ranking or captions.
- OpenAI API calls must remain transcript-bounded and never upload video frames or other images. Make covers and post text only when the user asks for them. A social-post API failure must not discard a rendered clip. Never log the API key.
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
