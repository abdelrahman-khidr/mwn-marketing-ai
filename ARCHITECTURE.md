# Architecture

## Overview

The app keeps its portable Windows runtime and project data beside the source tree. The package divides the previous application by responsibility while retaining the JSON worker protocol and project manifest shape for compatibility.

```text
Install.bat, install.ps1   first-time setup: Python, Ollama, packages, Whisper, local AI model
MWN.vbs                    starts the app without a console window
mwn_marketing_ai.py        entry point for the app, its worker process and the model download
mwn_app/
  config.py                project paths, model constants, process environment
  settings.py              persisted user choices (runtime/settings.json): random caption styles, adding nasheeds, theme, last connection tests
  utilities.py             path rebasing, safe names, caption grouping, atomic JSON writes
  transcription.py         Whisper setup, downloads, speech WAV extraction, job flow
  spoken_language.py       re-transcribes Arabic sentences rendered in Latin letters
  glossary.py              corrects misheard hadith terms after transcription
                           (built-ins + runtime/glossary.txt)
  semantic_boundaries.py   speech-thought units from Whisper word timestamps and pauses
  story_clips.py           clip selection with ChatGPT: story map, content gates, stitched clips
  clip_context.py          names the person behind a clip's opening "he/she/they"
  clip_engine.py           runs clip selection (ChatGPT route, or local Ollama windows),
                           captions (pysubs2 + libass), post copy, and FFmpeg work
  caption_styles.py        random caption styles, caption size, position and line breaks
  face_look.py             does the speaker look good in a picture: the choice of cover pictures (2.11.7)
  clip_edges.py            start a clip on a strong line and finish it on the point (2.13.0)
  effects.py               the zooms on key lines: when, how close, and the face to keep in frame (2.10.0)
  pacing.py                shorter pauses, clean endings and the opening line, as parts of the clip's timeline (2.11.0); always on, never a reason to drop a clip
  cover_generator.py       OpenAI title request and local cover rendering
  controls.py              the main window's own buttons, tabs, fields, menus and messages (2.9.70)
  shapes.py                smooth rounded shapes and the ttk styles made from them (2.9.70)
  setup_page.py            the Setup tab (2.9.53); ui.py passes it widgets, colours and actions
  setup_nasheeds.py        its Nasheeds tab: the library, tones, default volume, the switch for new clips (2.9.67)
  setup_jobs.py            Setup's "What runs what" and "Spending" sections (2.9.54)
  uploads.py               the upload queue and the "uploaded" marks, kept in each project.json (2.15.0);
                           the Uploads tab and the toggles on the Studio's clips both use it
  uploads_page.py          the Uploads tab, built like setup_page.py (2.15.0)
  jobs.py                  which model does each job, backups and prices (2.9.54)
  chatgpt.py               the one function that sends ChatGPT requests (2.9.54)
  progress.py              the percentage of a job: counted steps, or an estimate by time (2.9.77)
  spending.py              this month's estimated cost, and the warning amount (2.9.54)
  keys.py                  saved service keys (Windows Credential Manager), copied to the environment at start
  connections.py           the two services (ChatGPT, Instagram): texts, free tests, card status
  health.py                the health check: read-only checks of this PC
  instagram.py             publishes a clip as a Reel through Instagram's API
  openai_usage.py          logs the token use of every OpenAI response
  media_preview.py         Qt Clip editor window: video, cuts, captions and sound
  editor_widgets.py        the editor's timeline and icons (2.9.57)
  cuts.py                  split, cut, trim and undo decisions, without Qt (2.9.57)
  nasheeds.py              nasheed library: import, tone, match with a clip; no AI (2.9.57)
  audio_mix.py             speaker and nasheed volumes, mixing, the kept speaker sound (2.9.57)
  srt_edit.py              Clip editor helpers: SRT cue positions, save plan, pipe protocol
  themes.py                Dark and Light palettes
  ui.py                    Tkinter desktop UI and project/gallery workflows
  cli.py                   GUI, transcription worker (--worker), clip worker
                           (--extract-clips), and model-download dispatch
media_preview.py           launcher the UI starts for the Qt preview process
tests/                     unit tests (run with unittest from the project root)
```

## Boundaries and data flow

The model, speech, caption, and FFmpeg details (and the measurements behind them) are in [MODELS_AND_MEDIA.md](MODELS_AND_MEDIA.md). In short: the worker extracts a 16 kHz mono WAV with FFmpeg, transcribes it with per-window language detection, runs the spoken-language check, then hands the transcript to clip selection; clips are rendered with one libass caption pass. `settings.py` is the only place user preferences are stored (random caption styles, the zoom switch, the theme and the Setup choices; the AI caption cleanup switch was removed in 2.8.20); `clip_engine` reads it directly, so the worker protocol is unchanged.

- `config` owns all portable paths, shared model constants, and temporary/cache locations before model libraries load. OpenAI credentials are read from the process environment by API-backed services.
- `utilities` contains deterministic text and path helpers shared by the UI and services.
- `ui` validates the form, starts a worker process, consumes line-delimited JSON events, and manages project/gallery actions. Long model and render jobs do not run on Tk's event loop. The **Clip / Transcription Studio** tab shows one project at a time:
  - Project with clips: the clip gallery, with a **Find more clips** button in the header (2.9.5; it was **Redo clips**). Clip runs never delete clips: `run_project_clips` passes the saved clips to `create_instagram_clips(existing_clips=…)`, which lists their unit ranges in the ChatGPT request (`story_clips.existing_unit_ranges`), skips new clips at least half inside an existing one (`repeats_existing_clip`), and numbers new clips after every existing clip, file and cover (`next_clip_number`). The new clips are appended to `project.json`.
  - Project without clips: the Whisper transcript, with a **Create clips** button.
  - Clip cards all have the same fixed layout (2.9.72): a title line, one line for the review reason and the nasheed, the picture and post text, then the buttons. `controls.OneLine` cuts long text to its line and shows it in full under the mouse. Progress and notices have a fixed strip above the cards, so nothing on a card may add or remove a line.
  - The Create page's steps follow the worker's `phase` event: 1 fetch, 2 transcribe, 3 make clips (left out when clips are off), 4 save files (2.9.76). Only `done` or `clip_job_done` ticks the last one. `done` carries `new_clips`; with none, **Make clips** shows "!".
  - Every studio view: a **Switch project ▾** button (2.9.11). It opens a borderless popup with a search box and a list of all saved projects (`_saved_projects`, newest first), filtered with `utilities.filter_projects`: every query word must match the title or `project_summary`, ignoring case and accents. Choosing one calls `_open_project`.
  - Every project: a **Transcript** menu for its `.txt`, timestamped `.txt` and `.srt` files. Each clip card also has **More → Open transcript**, which writes and opens `<clip> transcript.txt` from the saved Whisper segments in the clip's time range.
- **Create clips** and **Find more clips** start `cli.py --extract-clips` in the same single worker slot as a transcription, so the two never run at once.
- `transcription` extracts YouTube metadata once, then downloads the resolved result with four concurrent DASH/HLS fragments where supported; it preserves the selected media quality. After transcription, it moves the downloaded source into the project instead of copying the full file. Faster-Whisper transcribes the extracted 16 kHz WAV in one model call. If the extraction fails, it reads the downloaded file directly and the spoken-language check is skipped. NVIDIA GPUs with at least 4 GB total and 3 GB free are probed for `int8_float16` with beam 3; the previous 4 GB-free gate excluded typical 4 GB laptops. Failed GPU loads retain the CPU `int8`, beam-2 fallback. Word timestamps and VAD remain enabled. It emits transcript events, writes text/timestamp/SRT output, saves word timing in `transcript.json`, and creates compatible project manifests.
- `transcription.create_project` saves **every** transcription as a project, with or without clips. It moves the source in, copies the four transcript files, and records `source_kind`. That is `"audio"` when "Create Instagram clips" was off, since only the audio stream is downloaded then.
- `run_project_clips` runs the clip pipeline on a saved project. It is used both right after a transcription and by the clip worker. If it fails, the project stays and the error is saved as `last_clip_error`; earlier versions deleted the folder.
- `run_clip_job` is the clip worker. It downloads the video for audio-only projects, then calls `run_project_clips`. It never deletes clips (2.9.5); its `redo` flag only labels the performance record.
- The clip worker never imports `faster_whisper` or `ctranslate2`: `cli.py` imports each job's code only inside its branch. A unit test runs the worker in a fresh process and checks this.
- `semantic_boundaries` converts Whisper words into timed thought units using punctuation, pauses, and continuation-word detection. Since 2.7.0 (now `semantic-boundaries-v7`), a pause alone is never a certain ending. The words decide whether a cut is clean: commas, dangling final words, continuations in the next unit, and Arabic quote openers. See [MODELS_AND_MEDIA.md](MODELS_AND_MEDIA.md). It records boundary confidence, clean-start and clean-end flags, and nearby context in `thought_units.json`. Caption cues never determine clip timing.
- `utilities.caption_cues` creates transcript and clip SRT cues with a hard seven-word maximum. It uses Whisper word timings when present and divides untimed segment durations among their words as a compatibility fallback. Clip selection still uses semantic thought units, not these display cues.
- `clip_engine` checks that the project's Ollama answers before clip analysis. If it doesn't, it restarts it once through `transcription.ensure_local_ollama()`, which `ui` also calls at startup. The local route, used without an OpenAI key, when **Choose clips** is set to **This PC**, or after a failed request, gives Qwen3/Ollama only consecutive thought-unit IDs for semantic selection, then deterministically expands or rejects incomplete boundaries before rendering. Ollama uses a safe dynamic CPU thread count of 2–6; transcript windows are bounded to 8,500 characters or 300 seconds, return up to three candidates, and stream model output into progress. A second pass still ranks the shortlist against whole-talk context, and incomplete JSON gets one larger-output retry at the same context. Candidate acceptance thresholds, semantic boundary validation, and caption safety checks remain in place. Pass one receives each window as plain `ID | length in seconds | text` lines (`_analysis_units_text`, 2.8.2), not JSON, and picks shorter than 30 seconds are extended with neighbouring units before validation, because small local models often return one or two units. After ranking, `adjusted_highlight_score` caps picks whose own reason names a weakness and demotes long untranscribed gaps. `select_separated` keeps reels at least 10 s apart. The cache key (`two-pass-v12` plus the story-map version) includes the transcript digest, boundary-engine version, duration setting, and source mode. The gallery opens once the clips are rendered. No cover or post text is requested then (2.9.6): **Prepare post**, or **Write post text** and **Make cover only** under **More**, on a clip card do that for one clip at a time.
- `story_clips` (2.8.10, one request since 2.8.11) is the ChatGPT clip route, used when `jobs.uses_chatgpt("clips")` is true (a key is set and the job is not set to **This PC**) and the talk is at most 120,000 characters. One request sends the whole talk as compact `ID text` lines and returns:
  - a **story map**, saved as `story_map.json` next to `thought_units.json`;
  - up to 15 clips (2.9.5), as whole stories, complete beats or stitched parts of one story (2.9.0) within the 60/120 s limit, each with what a first-time viewer would still miss (only a clip that viewers could not follow is rejected);
  - each clip's failed or uncertain Islamic-content gates and its points for five weighted criteria.

  Post copy was part of this request from 2.8.12 until 2.9.6. The code validates the IDs, applies the G1/G2 checks and adds up the score. The "who is he" check runs only for clips about to be selected, and only when the story answer did not already name the person. The request never falls back to local Qwen (`_analysis_chat_json(..., allow_local=False)`). If it fails, `clip_engine` runs the window-based analysis above with the local model only (`use_openai=False`), or stops with a message when the user turned that backup off. Clips with a borderline score or an uncertain G3/G4/G7 judgement carry `needs_review`, shown as "Needs review" on the clip card. See [SEMANTIC_CLIP_PIPELINE.md](SEMANTIC_CLIP_PIPELINE.md).
- `jobs` (2.9.54) is the only place that decides which model does a job: `jobs.model("posts")`, never a constant from `config`. Defaults: `gpt-6.2-sol` for clips, posts and covers. Choices are in `runtime/settings.json` (`job_levels`, `job_backups`). A model is offered for every ChatGPT job once it has a price in `jobs.PRICES` (2.14.0); first check on its page that it takes a JSON schema and `low` and `medium` reasoning; a new request label must be listed in its job's `labels`, or Spending shows it as "Other ChatGPT use".
- `chatgpt.request` sends every ChatGPT request, once. It raises `ChatGPTError`; `another_model_may_help` is false for a missing key, no credit and no connection. The window then asks (`ui._backup_level`) and repeats the work inside `jobs.trying(job, level)`, which changes the level for that thread only. Clip selection falls back to Ollama inside `clip_engine`, because it runs in the worker process and is free.
- `ui._spending_ok` runs before each paid action and asks once the month's estimate has reached the user's amount.
- `openai_usage` (2.8.11) logs every OpenAI response's token use (analysis, post copy, cover title) to `runtime/openai_usage.log`, without text, and keeps the worker process's running total.
- `clip_engine._log_ollama_usage` appends one JSON line per local-model request to `runtime/analysis_tokens.log` (prompt/output tokens against `num_ctx`, `near_limit`); it never writes transcript text.
- `transcription` appends `runtime/performance.log` records containing time until clips are review-ready, source duration, chosen transcription device, total time, and the time each stage took (download, audio extraction, Whisper, spoken-language check, clip work). The log omits the URL and transcript content.
- `cover_generator` reads a clip SRT, sends bounded transcript text to OpenAI for a theme/title, selects a local source frame, then composes the logo and title locally. Frames are not uploaded.
  - Frame choice (2.11.7): it looks at a frame about every 1.5 seconds of the clip (12 to 40, and the clip-poster moment). `face_look` reads each one with two small OpenCV models in `assets/faces`: expression, turned away, looking down, unclear or cut off, and how open the eyes are compared with the rest of the clip. `rank_speaker_frames` makes every good moment an option, the best look first; the limit of 3 is gone. Without a good moment it uses ones where the speaker only looks aside or down, then the single best frame, and the app says so. If the models can't run, the older order (eyes visible, sharpness) is used.
  - A new cover uses option 1. Making the cover again (**Prepare post** or **Make cover only**) moves to the next good moment (`choose_speaker_frame`), found from `source_frame_seconds` in the previous `cover.json`, and wraps around. `cover.json` records `speaker_frame_rank`, `speaker_frame_options` and `speaker_look_problem`.
  - Saved copy (2.9.77): the working files stay in `covers/<clip>/`; `ui.save_cover_beside_clip` copies the finished cover next to the clip as `<clip name> - cover.png`, right after it is made. Opening a project does the same for older covers. Deleting the clip deletes the copy.
  - Custom cover text (2.9.4): **Prepare post** and **Make cover only** first ask for optional cover text. `generate_reel_cover(custom_text=…)` puts non-empty text on the cover exactly as typed and makes no OpenAI call (no API key needed). Empty text keeps the ChatGPT title. `cover.json` stores it as `custom_text` (`""` for a ChatGPT title), and the dialog prefills it next time.
- `media_preview` runs in its own process so Qt's multimedia loop remains separate from Tk. It sets the same taskbar identity (`MWN.MarketingAI`) and logo as the main window.
  - **Clip editor** (2.9.9, `--media <clip> --srt <srt>`; `--edit` is still accepted): video, trim and captions in one window. It is the only Qt window since 2.9.10, which removed the separate Preview & trim window (`MediaPreview`, `--result`) and the Edit captions tab. It talks to the main app with one JSON message per line on stdin/stdout, each prefixed `MWN-EDITOR ` (`srt_edit.encode_message`/`decode_message`; other output on the pipe is ignored). The window sends `save` (srt, `ranges` to keep, duration, new_style, sound) and `closed`. The app sends `clip` once at the start (saved sound, what the clip is about, nasheeds its neighbours use); without it the window refuses to save, because the app is older than the window. The app answers `progress`, `done` (with the saved SRT) or `error`. On stdin EOF (the app quit) the window closes. The caption search box (2.9.11) uses `srt_edit.find_in_captions`, which searches only the caption lines of each cue (between its timing line and the end of its block).
  - **Whole words** (2.12.1): on save, `whole_word_ranges` moves a trim or cut edge that is inside a word to that word's nearer end, and `cut_caption_srt` removes the words that were cut from the captions. Both use the word times in the project's `transcript.json`.
  - **Cuts** (2.9.57): `cuts.CutList` keeps the parts; the window plays only what is kept. `cut_clip` turns a clip with a part cut out into a stitched clip (`segments`), so later renders and edits need nothing special. `trim_rendered_clip(ranges=…)` cuts the finished video and `cut_caption_srt` moves the captions.
  - **Sound** (2.9.57): saved per clip as `sound` (speaker 0–200, nasheed file, volume 0–100, and `start`, the second of the nasheed it begins with, 2.11.4). A mixed clip keeps its untouched speaker sound beside it as `<clip>.speech.m4a`, and every mix and cut starts from that file. Anything that makes the clip file again calls `forget_speech`, then the caller mixes again. A sound-only save (`"action": "sound"`) copies the picture and never changes the caption look. If mixing fails after a cut or render, the edit is kept without the nasheed and the window says so.
  - `ui._open_clip_editor` does all the work on worker threads. On save it decides again with `srt_edit.plan_clip_edit` against the SRT on disk. A trim or cut alone uses `trim_rendered_clip`. Edited captions, or a trim with the **New random caption style** checkbox ticked (the default, 2.9.15), use `rerender_clip(new_style=…)` from the source, after `cut_clip` and `cut_caption_srt` when trimmed or cut. Ticked draws a new look; unticked keeps the clip's `caption_style_seed`. Ticked with nothing edited re-renders the clip in a new look (2.9.16). Ticking or unticking **Zoom effect**, or trimming a clip that has zooms, also uses `rerender_clip` (2.10.0); if the talk's video is gone, a trim uses the fast way. The window shows a non-blocking pop-up when the app answers a save with `done` or `error` (2.9.17). After a `done` for a new-style re-render, it plays the reloaded clip from the start once it has loaded (2.9.18). The window releases the clip file before it sends `save`, because Windows can't replace a file being played. One editor per clip (`self.clip_editors`). A Dark/Light switch waits until every Clip editor window is closed, because it rebuilds the main window.
- `controls.build` makes the main window's controls for one theme and `shapes` draws their round corners, so `ui` and the Setup files hold no colour codes; a test checks this. The Projects page loads its pictures on a background thread.
- `themes` holds both palettes. The switch at the top right is a moon and a sun (2.9.73). Dark is neutral grey with the teal accent since 2.9.19; Light is white with the logo blue. `ui.run_gui` rebuilds the whole Tk window on a Dark/Light switch and restores the page, project and inputs. If that restore raises, the traceback is appended to `runtime/crash.log` and a plain window opens in the new theme; the app no longer exits silently under `pythonw`.

## Compatibility decisions

Two root Python files remain because other parts start them by path: `mwn_marketing_ai.py` (MWN.vbs, Install.bat, and the worker process) and `media_preview.py` (the Clip editor window). Both delegate to `mwn_app`; the older `instagram_clips.py` and `cover_generator.py` shims were removed on 2026-11-08. Existing project fields, transcript filenames, clip sidecars, output folders, local model locations, and worker event names remain stable; new projects add `transcript_json`, language confidence, semantic clip metadata, and `thought_units.json`.

Since 2.6.0, projects also record:
- `source_kind`: missing means video, because older projects were only made with clips;
- `transcript_txt` and `transcript_timestamps`;
- `last_clip_error`, when clip creation failed.

New worker events: `project_saved`, `clip_job_done` and `clip_job_error`. Older events keep their names. Project path helpers rebase saved paths when a project folder is moved. Older projects without word-level transcript JSON continue through the legacy SRT route, while new transcriptions always use semantic boundaries.

The old plaintext `openai_api_key.txt` is intentionally not migrated or read. Connect ChatGPT on the Setup tab. The previous patch batch files were not carried forward because they overwrite files in the legacy `%LOCALAPPDATA%` installation; component updates remain available in the app.

## Main tradeoffs

With an OpenAI key, clip analysis sends the transcript to ChatGPT; without one, when set to **This PC**, or if that request fails (unless that backup is off), it runs on the local Qwen3 model that setup installs. The local route's requests run one at a time, so its analysis time depends on model size and hardware; streamed responses keep progress visible during each request. Whisper punctuation and timing can be imperfect, especially in mixed-language speech, so boundary validation combines punctuation, pauses, and model judgment; human review remains appropriate before publishing. Social post and cover-title generation use a separately billed API credential. Post text and covers are requested per clip and run in the background, so a slow request never blocks clip review. If post generation fails, the clip remains available and the gallery shows an error with retry and manual-edit options. FFmpeg rendering and local model inference can use substantial RAM, VRAM, disk, and time; the app keeps its CPU fallback and bounded inference settings.
