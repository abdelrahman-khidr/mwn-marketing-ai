# MWN Marketing AI

A portable Windows desktop app for local YouTube transcription and transcript-based Instagram clip creation.

## Features

- Transcribe public YouTube videos with Faster Whisper Large v3 Turbo. Choose the original language or translation to English.
- Keep every caption in the language actually spoken. With Auto-detect, the language is re-detected every 30 seconds, and Arabic sentences that come out as Latin transliteration or invented English are re-transcribed in Arabic. A caption never mixes Arabic and Latin writing.
- Save clean, timestamped, and SRT transcripts under `outputs/transcripts`.
- Correct Whisper's common mishearings of hadith terms ("synod" → "sanad", "Ibn Hibbani" → "Ibn Hibban") in transcripts and captions. Add your own corrections as `wrong => right` lines in `runtime/glossary.txt`.
- Choose clips with ChatGPT when `OPENAI_API_KEY` is set (whole stories from a story map, checked with Islamic-content gates), or with an installed local Qwen3 model served by project-local Ollama otherwise. `Install.bat` installs that model (`qwen3.5:4b`); the app itself never downloads models. Captions keep Whisper's text; the optional AI caption cleanup was removed in 2.8.20.
- Render up to five non-overlapping 9:16 clips with burned-in captions (libass, with correct Arabic shaping) of at most seven words per cue, poster frames, and ChatGPT-written clip-specific social copy with 5–10 transcript-grounded hashtags. The review gallery opens as soon as the clips render; post text finishes in the background and can be regenerated for saved clips. The default duration is 30–60 seconds; the longer option allows up to 120 seconds (90 until 2.8.15). Only excerpts scored at least 60% are selected. From 2.9.25, new clips get a **professional caption style**: bold Segoe UI text with a thin dark outline or soft shadow, or on a calm box, with one accent colour on the spoken word or on one key word. There's no neon or glow. Since 2.9.26 there are 111 checked colour combinations:
- **Text:** white, ivory, soft gold, ice, blush and mint-white text.
- **Boxes:** 13 boxes, from smoke, charcoal and the logo's navy to burgundy, plum, forest, slate, royal, espresso, white, ivory and gold.
- **Accents:** 16 accent colours, each used only where it passes the contrast and colour-blind checks.

Clips made earlier keep their look.
- Every transcription is saved as a project, with or without clips. The **Clip / Transcription Studio** shows the project's Whisper transcript, links to its transcript files, and opens a transcript of each clip's time range.
- **Create clips** works on any project, including one transcribed without clips; for those, the video is downloaded first. **Find more clips** (formerly Redo clips) keeps every clip the project has and adds new ones: ChatGPT is told which moments are already clipped and looks for others. Each run keeps every clip that passes the checks, up to 15; nothing is ever deleted. Neither runs Whisper: clips are cut from the saved transcript, in a separate process that never loads Whisper, so the local AI model gets the memory.
- Reopen projects, regenerate or edit post copy, watch, trim and edit a clip's captions in one window with **Edit clip** (video and captions side by side, 2.9.9, with a caption search box), jump between projects from the studio with the searchable **Switch project** list, export a clip kit, regenerate reel covers, and save a clip's cover image on its own ("Save cover" puts `<clip> - cover.png` next to the clip and opens File Explorer on it).
- **10 Takeaways** (2.9.20): a studio section that turns a Jumu'ah talk into an 11-slide Instagram carousel in MWN's "10 Takeaway Points" format. Slide 1 names the talk; slides 2–11 give one key takeaway each, and a matching caption is written from the slides. One ChatGPT request reads the transcript once. After that you can edit the text on any slide (it's redrawn locally) or regenerate any slide, which uses one of ChatGPT's saved alternatives without a new request. Slides are 1080 × 1080 PNGs in the project's `takeaways` folder. The app designs the slides' look itself, within the same layout and the masjid logo's colours: **Shuffle style** gives every slide a new look for free, and **Previous style** goes back (2.9.23). ChatGPT only writes the text.
- Compose 1080×1920 covers locally from a saved video frame and the supplied logo. Optional OpenAI cover titles use the clip SRT; the video frame is not uploaded. Covers and post text are never made automatically: press **Cover** or **Post text** on a clip you want to publish (2.9.6), or **Prepare post** to create both at once (2.9.7).

Transcription, captions and video rendering run locally. Initial setup and YouTube downloads need internet access. Clip analysis (with a key), social post and cover-title generation use an OpenAI API key and send transcript text to OpenAI; video frames and rendered media are not uploaded. Cover headlines and social copy are editorial suggestions and need human review.

## Install and run

1. Run `Install.bat` once. Setup downloads project-local Python 3.13, Ollama, Python packages (with Deno and, on NVIDIA computers, the graphics libraries), the Whisper model, and the local AI model `qwen3.5:4b` (about 3 GB). Every part is required: setup stops if one fails, and running `Install.bat` again continues. Allow about 20 GB of free space.
2. Start the app with `MWN.vbs`.
3. Local clip scoring (without an OpenAI key, or when ChatGPT fails) uses `qwen3.5:4b`, which setup installs under `runtime/ollama-models`. See [MODELS_AND_MEDIA.md](MODELS_AND_MEDIA.md).
4. To generate social post text and cover titles, configure the `OPENAI_API_KEY` Windows user environment variable and restart the app. API use may incur charges. See [ENVIRONMENT.md](ENVIRONMENT.md).

The installer creates fresh `projects` and `outputs` folders and does not import project data, transcripts, settings, or models from older installations. Existing data stays in its original location. The former plaintext key file is excluded.

## Data locations

- `outputs/transcripts/`: transcript files.
- `projects/`: source videos, manifests, clips, captions, caches, and covers.
- `runtime/`: project-local Python, Ollama, Whisper model, temporary files, logs, and caches.

Move or back up the whole folder to keep the app and its data together.

## Project structure and development

See [ARCHITECTURE.md](ARCHITECTURE.md), [DEVELOPMENT.md](DEVELOPMENT.md), [TESTING.md](TESTING.md), [ENVIRONMENT.md](ENVIRONMENT.md), and [MODELS_AND_MEDIA.md](MODELS_AND_MEDIA.md).
