# MWN Marketing AI

A portable Windows desktop app that turns YouTube talks into transcripts, captioned Instagram clips, reel covers, post text and "10 Takeaways" carousels. It was built for the Muslim Wellness Network and handles talks that mix English and Arabic.

Transcription, captions and video rendering run on your own computer. ChatGPT chooses the clips and writes the text when you add an OpenAI API key.

## What it does

### Transcripts

- Transcribes public YouTube videos with Whisper Large v3 Turbo, in the original language or translated to English.
- Keeps every caption in the language actually spoken. With Auto-detect, the language is checked again every 30 seconds, and Arabic that comes out in Latin letters or as invented English is transcribed again in Arabic.
- Saves clean, timestamped and SRT transcripts.
- Corrects common mishearings of hadith terms ("synod" → "sanad"). Add your own as `wrong => right` lines in `runtime/glossary.txt`.
- Saves every transcription as a project, with or without clips.

### Clips

- **Choosing clips:** ChatGPT reads the whole talk once and picks complete stories or teaching moments, checked against Islamic-content rules such as complete quotes, translations and the speaker's meaning. Without an OpenAI key, or if the request fails, the local AI model `qwen3.5:4b` chooses them instead.
- **Length and number:** clips are normally 30–60 seconds, or up to 120 with **Allow longer clips**. With ChatGPT, a run keeps every clip that passes the checks, up to 15. Only clips scoring at least 60 are kept, and borderline ones are marked **NEEDS REVIEW**.
- **Stitched clips:** ChatGPT may join the strongest parts of one story, always in the order they were spoken. These are always marked for review.
- **Format:** 9:16 video centred on the speaker, with burned-in captions of at most seven words and two lines. Captions stay below the speaker's face, and Arabic is shaped correctly.
- **Caption styles:** clean, professional styles in 111 tested colour combinations, or one classic white style.
- **Find more clips** looks for moments that aren't clipped yet and adds them. It never deletes the clips you have.
- **Edit clip** opens the video, trim controls and captions in one window, with a caption search.

### Posting

Covers and post text are made only when you ask for them, so you don't pay for clips you won't use.

- **Cover** makes a 1080 × 1920 cover from a video frame and the logo, with your own text or a ChatGPT title. **Save cover** saves the image next to the clip.
- **Post text** writes a caption with 5–10 hashtags based on what is said in the clip. You can also write or edit it yourself.
- **Prepare post** makes the cover and the post text together.
- **Publish** posts the clip to Instagram as a Reel. It needs a one-time setup: see [INSTAGRAM_SETUP.md](INSTAGRAM_SETUP.md).

### 10 Takeaways

Turns a talk into an 11-slide Instagram carousel (1080 × 1080): a title slide, ten key takeaways and a matching caption.

- One ChatGPT request reads the transcript and writes the text. Every slide can be edited, and changes are redrawn on your computer.
- The app draws the designs itself, in the masjid logo's colours. **Shuffle style** gives the whole carousel a new look for free, and **Previous style** goes back.
- **Refine with ChatGPT** is optional. It sends a small picture of the cover slide to ChatGPT, which adds an ornament to the design.
- **Report design** records what you don't like, so later shuffles avoid it.

## Install and run

You need Windows 10 or 11, an internet connection and about 20 GB of free space. An NVIDIA graphics card makes transcription faster but isn't required.

1. Download this repository (**Code → Download ZIP**) and unzip it where you want to keep the app.
2. Run `Install.bat` once. It goes through seven numbered steps, with progress bars for the large downloads:
   1. Python 3.13
   2. Ollama, which runs the local AI model
   3. The app's Python packages and Deno
   4. NVIDIA graphics libraries, on computers with an NVIDIA card
   5. The Whisper model (1.5 GB)
   6. The local AI model `qwen3.5:4b` (about 3 GB)
   7. A final check that everything works
3. The app opens when setup finishes. After that, start it with `MWN.vbs`.
4. To use ChatGPT, add your OpenAI API key as the Windows user environment variable `OPENAI_API_KEY` and restart the app. OpenAI charges for use. See [ENVIRONMENT.md](ENVIRONMENT.md).

Every step is required. If one fails, setup stops with a message; run `Install.bat` again and it skips the parts that are already done.

Everything is installed inside the app's folder. The models aren't in this repository: setup downloads them from their official sources.

### What works without an OpenAI key

Transcription, clips chosen by the local model, captions, the clip editor, covers with your own text, post text you write yourself, and publishing. Post text and cover titles written by ChatGPT, and the 10 Takeaways text, need a key.

## Privacy

- Videos, clips and covers stay on your computer unless you press **Publish**, which uploads that clip and its caption to Instagram.
- With an OpenAI key, transcript text is sent to OpenAI for choosing clips, post text, cover titles and takeaways. The only picture ever sent is the small cover slide for **Refine with ChatGPT**.
- AI-written text and clip choices are suggestions. Check them before you publish, especially religious wording.

## Where your data is

- `projects/`: source videos, clips, captions, covers and takeaways.
- `outputs/transcripts/`: transcript files.
- `design_feedback/`: your design reports, created the first time you use **Report design**.
- `runtime/`: Python, Ollama, the models, settings, temporary files and logs.

None of these folders are uploaded to GitHub. Move or back up the whole app folder to keep everything together. A new installation starts empty and doesn't import projects from another copy.

## More documentation

| Guide | What it covers |
|---|---|
| [ENVIRONMENT.md](ENVIRONMENT.md) | API keys, and what is sent online |
| [INSTAGRAM_SETUP.md](INSTAGRAM_SETUP.md) | Setting up the Publish button |
| [ARCHITECTURE.md](ARCHITECTURE.md) | How the code is organised |
| [SEMANTIC_CLIP_PIPELINE.md](SEMANTIC_CLIP_PIPELINE.md) | How clips are chosen |
| [MODELS_AND_MEDIA.md](MODELS_AND_MEDIA.md) | AI models, speech recognition, captions and video |
| [DEVELOPMENT.md](DEVELOPMENT.md) | Working on the code |
| [TESTING.md](TESTING.md) | Automated and manual checks |
