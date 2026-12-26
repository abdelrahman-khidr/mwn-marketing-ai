# MWN Marketing AI

A portable Windows desktop app that turns YouTube talks into transcripts, captioned Instagram clips, reel covers and post text. It was built for the Muslim Wellness Network and handles talks that mix English and Arabic.

Transcription, captions and video rendering run on your own computer. ChatGPT chooses the clips and writes the text when you add an OpenAI API key.

## What it does

### Transcripts

- Transcribes public YouTube videos with Whisper Large v3 Turbo, in the original language or translated to English.
- Keeps every caption in the language actually spoken. With Auto-detect, the language is checked again every 30 seconds, and Arabic that comes out in Latin letters or as invented English is transcribed again in Arabic.
- Saves clean, timestamped and SRT transcripts.
- Corrects common mishearings of hadith terms ("synod" → "sanad"). Add your own as `wrong => right` lines in `runtime/glossary.txt`.
- Saves every transcription as a project, with or without clips. The **Projects** page lists them with a picture of the first clip; click one to open it.

### Clips

- **Choosing clips:** ChatGPT reads the whole talk once and picks complete stories or teaching moments, checked against Islamic-content rules such as complete quotes, translations and the speaker's meaning. Without an OpenAI key, or if the request fails, the local AI model `qwen3.5:4b` chooses them instead. On the **Setup** tab you can pick another ChatGPT model, always use the local one, or turn this backup off.
- **Length and number:** clips are normally 30–60 seconds, or up to 120 with **Allow longer clips**. With ChatGPT, a run keeps every clip that passes the checks, up to 15. Only clips scoring at least 60 are kept, and borderline ones are marked **Needs review**, with the reason on the clip's card.
- **Stitched clips:** ChatGPT may join the strongest parts of one story, always in the order they were spoken. These are always marked for review.
- **Format:** 9:16 video centred on the speaker, with burned-in captions of at most seven words and two lines. Captions stay below the speaker's face, and Arabic is shaped correctly.
- **Caption styles:** clean, professional styles in 111 tested colour combinations, or one classic white style.
- **Zooms on key lines:** cuts to a slightly closer picture and back every few seconds, on the strongest lines, always in a pause and never during Arabic. The speaker is centred again at every cut. The **Zoom effect** box is ticked by default on the Create page, in Find more clips and in the Clip editor, where it also adds zooms to older clips.
- **Pace:** new clips get shorter pauses and a clean ending, and open with their strongest line when it is clear by itself. This is automatic, and no clip is left out for lacking one of them.
- **Find more clips** looks for moments that aren't clipped yet and adds them. It never deletes the clips you have.
- **Edit** opens the clip in one window. Split it on the timeline, cut parts out or put them back, trim both ends, and undo or redo. Correct or search the captions, and set the volumes. The changes are made when you save.
- **Nasheeds:** a quiet nasheed can play under the speaker. You fill the library yourself, from **Setup → Nasheeds** or in the editor (**Edit → Sound → Add nasheeds**, sound files or a ZIP). The app sorts each one as Cheerful, Motivating, Calm or Reflective and picks a random one that suits what is said in the clip. This runs on your PC without AI, and you can pick another. Change a nasheed's tone under **Setup → Nasheeds**. New clips get one while **Add a nasheed** is ticked, on the Create page or under **Setup → Nasheeds**, where you also set its default volume.
- **Nasheed library (Setup → Nasheeds):** Listen to each nasheed, change its tone, add files or delete one.
- **Volumes:** the speaker and the nasheed each have their own. **Start from** chooses which part of the nasheed the clip begins with. The nasheed is well below the speaker and stays at the volume you chose all through the clip. New clips use the one from **Setup → Nasheeds**. It also plays under Arabic, including Qur'an recitation, so turn it off for clips where it doesn't belong.

### Posting

Covers and post text are made only when you ask for them, so you don't pay for clips you won't use.

- **Prepare post** makes the cover and the post text together, and shows the cost first. The cover is 1080 × 1920, from a video frame and the logo, zoomed in with the speaker's face in the middle, with your own text or a ChatGPT title, and is saved next to the clip as `<clip name> - cover.png`. The post text is a caption with 5–10 hashtags based on what is said in the clip. The app only picks moments where the speaker looks good (no sad, grumpy, surprised or turned-away look). Make the cover again to see the next one.
- **Copy post text** copies the clip's caption and hashtags.
- **More** has everything else for a clip: edit or write only the post text, make only the cover, open its transcript, show it in its folder, or delete it.
- **Publish** posts the clip to Instagram as a Reel. It needs a one-time setup: see [INSTAGRAM_SETUP.md](INSTAGRAM_SETUP.md).
- **Uploads** tab: see your reels by their covers, line up the ones to upload next, in your order, and mark the ones you already posted. A clip published from the app is marked by itself. Each clip in the Studio has the same marks as toggles, **In queue** and **Uploaded**.

## Install and run

You need Windows 10 or 11, an internet connection and about 20 GB of free space. An NVIDIA graphics card makes transcription faster but isn't required.

1. Download this repository (**Code → Download ZIP**) and unzip it where you want to keep the app.
2. Run `Install.bat` once. It goes through seven numbered steps, with progress bars for the large downloads:
   1. Python 3.13
   2. Ollama, which runs the local AI model
   3. The app's Python packages and Deno
   4. NVIDIA graphics libraries, on computers with an NVIDIA card
   5. The Whisper model (about 1.6 GB)
   6. The local AI model `qwen3.5:4b` (about 3 GB)
   7. A final check that everything works
3. The app opens when setup finishes. After that, start it with `MWN.vbs`. The moon and sun at the top right switch between the dark and light theme.
4. Open the **Setup** tab to manage your nasheeds, connect ChatGPT (OpenAI charges for use) and the other optional services, choose which AI does each job, see this month's estimated cost, and check that everything on the PC works. See [ENVIRONMENT.md](ENVIRONMENT.md).

Every step is required. If one fails, setup stops with a message; run `Install.bat` again and it skips the parts that are already done.

Everything is installed inside the app's folder. The models aren't in this repository: setup downloads them from their official sources.

### What works without an OpenAI key

Transcription, clips chosen by the local model, captions, the clip editor, covers with your own text, post text you write yourself, and publishing. Post text and cover titles written by ChatGPT need a key.

## Privacy

- Videos, clips and covers stay on your computer unless you press **Publish**, which uploads that clip and its caption to Instagram.
- With an OpenAI key, transcript text is sent to OpenAI for choosing clips (unless you set that to **This PC**), post text and cover titles. No pictures or video are sent.
- AI-written text and clip choices are suggestions. Check them before you publish, especially religious wording.

## Where your data is

- `projects/`: source videos, clips, captions and covers.
- `nasheeds/`: your nasheed library. It is empty at first and never uploaded. Only add nasheeds you may use in your videos.
- `outputs/transcripts/`: transcript files.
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
