# AI Models and Media Processing

How the local AI model, speech recognition, and media pipeline are configured, and what each needs.

## Processing sequence

```text
YouTube download (yt-dlp, original quality)
  → FFmpeg: 16 kHz mono PCM speech WAV (streamed to runtime/temp, deleted after the job)
  → faster-whisper Large v3 Turbo (CTranslate2): word timestamps, Silero VAD,
    per-window language detection when the language is Auto-detect
  → spoken-language check (mwn_app/spoken_language.py)
  → transcript files + transcript.json + semantic thought units
  → clip analysis: ChatGPT story map (with a key), or local AI model (Ollama: Qwen3) on windows
  → boundary validation against thought units (25 s minimum, 60 s maximum, or 120 s with "Allow longer clips"; 90 s until 2.8.15)
  → FFmpeg render: speaker-centred 9:16 crop + libass captions (ASS written with pysubs2)
  → poster frame and clip SRT; OpenAI social copy and cover title only when the user presses Prepare post, Write post text or Make cover only on a clip (transcript text only; 2.9.6)
```

## Local AI model (Ollama)

The app runs its own Ollama on `127.0.0.1:11435` with models in `runtime/ollama-models`. The app never downloads a model; `Install.bat` does. The server starts when the app window opens. If it has stopped by the time clips are created, the app starts it again before clip analysis. This happens, for example, when the separately installed Ollama desktop app auto-updates and its installer closes every `ollama.exe`. Logs: `runtime/ollama.log`.

The local clip analysis (without an OpenAI key, when **Choose clips** is set to **This PC**, or when ChatGPT fails and that backup is on) uses **`qwen3.5:4b`** (since 2.8.5), with thinking switched off per request. It is the only model installed. `Install.bat` downloads it (required since 2.9.48), through a temporary Ollama server on a free port so it always lands in this folder. Run `Install.bat` again if it is missing.

- Any installed Qwen3-family model of at most 8B is accepted (names starting with `qwen3`, which includes `qwen3.5`). Models are ranked by fit to free RAM/VRAM, then the newer Qwen generation, then size. If none fits, the smallest is still used and Ollama places part of it in system memory. Models of other families are ignored even if installed.
- `qwen3:4b`, the earlier model, was deleted on 2026-11-14 from both the app's Ollama and the system Ollama (about 2.3 GB each).
- **`qwen3.5:4b` compared with `qwen3:4b` (2026-11-14).** Same 3 saved projects, same plain-line input, 4 GB RTX 3050. First judged not worth switching; adopted the same day because its picks read better:
  - **Clips found:** Stories of the Prophet #8: 3 vs 0. Sheikh Adnan: 2 vs 2. Mortality #5: 0 vs 0.
  - **Quality:** on Sheikh Adnan, `qwen3.5:4b`'s two picks were complete explanations, while `qwen3:4b`'s first pick started mid-thought and ended on a question.
  - **Speed and fit:** total analysis time 166 s vs 203 s. `qwen3.5:4b` is 3.3 GB (it includes image support), so only about 50% of it stayed on the GPU, against 66% for `qwen3:4b`. It used about 10% fewer prompt tokens for the same text.
  - **Consistency:** `qwen3:4b` picked partly different clips for the same project on two runs, so one run per model is only a rough guide.
  - Decision: switch to `qwen3.5:4b` for better picks, accepting the slower analysis. `qwen3:4b` was then deleted.
  - After the switch, 3 of 5 talks got no clips. `qwen3.5:4b` marks whole 80–180 s passages, flags its own endings "not clean" honestly, and writes a weakness into every reason. 2.8.6 adapted the checks to that (too-long picks keep their best 30–60 s parts; the model's flags are advice only; "minor" weaknesses are not capped). All 5 talks now give clips: 11 in total, against 4 before.
- Long transcripts are split into windows of at most 8,500 characters or 300 seconds. Every proposed range is validated against the real thought-unit timestamps before rendering.
- Since 2.8.2, pass one gets each window as plain lines, `ID | length in seconds | text`, instead of a JSON list. The model returns unit IDs and never needs absolute timestamps, so they and the repeated JSON keys are left out. On the saved projects this makes a window 20–55% shorter, which keeps dense (especially Arabic) windows well inside the 4,096-token context (`OLLAMA_CONTEXT`). The context stays at 4,096 to keep as much of the model on a 4 GB GPU as possible (about half of `qwen3.5:4b` fits there).
- Every local-model request appends a line to `runtime/analysis_tokens.log`: label (pass-one window, pass-two ranking), model, `num_ctx`, output allowance, prompt and output tokens, time, `headroom_tokens` / `near_limit`, and `likely_truncated`. No transcript text is written. A prompt longer than `num_ctx` is not rejected: Ollama keeps about half the context and says so only in `runtime/ollama.log` ("truncating input prompt"). Before 2.8.2 this happened to most 5-minute windows. Ollama may count only the new part of a prompt when consecutive requests share the same system prompt, so the first request of a run gives the most complete figure.

### Where a clip may start and end (since 2.7.0)

Whisper often leaves out punctuation: one 14-minute talk had 23 sentence marks in 2,454 words. So a clip boundary is judged from the pause **and** the words around it:

- **Sentence punctuation plus a pause** is a certain ending.
- **A pause of 0.7 s or more without punctuation** is a likely ending. It counts only if the words agree:
  - the unit does not end on a comma or a dangling word ("the", "to", "very", "he"…);
  - the next unit does not start with a continuation ("and", "so", "because", "I mean", an attached Arabic و/ف, "حتى" ("until"), or an honorific such as "صلى الله عليه وسلم"). "I mean" and "حتى" were added in 2.8.4, after both "Mortality #5" reels started on them.
- **A shorter pause without punctuation** is a breath, not an ending.
- **Pauses come from the audio too (since 2.8.3).** Whisper often times words back to back, so a real pause can be invisible in the word timings. "Mortality #5" had 40 pauses in its word timings but 202 in the audio. That left only 6 possible 25–60 s clips in 11 minutes, and no clip was ever found. Silences detected in the recording now count as pauses (see [SEMANTIC_CLIP_PIPELINE.md](SEMANTIC_CLIP_PIPELINE.md)). The word rules above still decide whether a pause is a clean place to cut.
- **Since 2.8.7 (`semantic-boundaries-v5`)**, each rule taken from a real clip edge in the saved talks:
  - Without sentence punctuation, a unit doesn't end on a contraction (it's, that's, they're, I'm, I'll…), a dangling verb or adverb (have, need, want, get, figure, probably, basically, actually, literally) or "where".
  - A short opening clause (10 words or fewer, starting with when/if/because/as/although/unless/while/since/once, no sentence punctuation) waits for its main clause.
  - No ending on a question when another question follows (a chain of questions is one thought).
  - No start on a full repeat of the previous unit, and no end just before one.
  - A statement opening on is/are/was/will/can/did… continues the previous sentence, unless a subject follows ("are you…" is an unpunctuated question).
  - until, meaning, of, than are continuations ("Of course" is exempt). Units of bare punctuation are never edges.
  - In a mostly English talk, a clip needs at least 30% English letters.
  - Check rules with `tests/tools/boundary_report.py OUT_DIR`, which lists every clean edge per talk without a model.
- **Since 2.9.1 (`semantic-boundaries-v6`): stretches without punctuation.** Whisper sometimes writes minutes without a single sentence mark. In "Humanity #2", 229–445 s (the whole hunger reflection) had no clean start or end, so no clip could use it. Five fixes:
  - **Silences go to Whisper's phrase edge.** Whisper stretches the first word of a phrase over the pause before it ("he" 294.17–294.85 s over the silence 294.24–294.83 s), so the pause landed one word late and units ended on "he" or "you". When both word boundaries next to a silence are close enough to it, the one where a Whisper segment ends now gets the pause.
  - **A phrase edge with a pause of 0.45 s or more ends a thought** (confidence 0.75). This applies only when the next phrase opens like a new clause: a pronoun, "there's", "the", a question word, "Alhamdulillah"… (`PHRASE_OPENERS`). A phrase starting on a noun or verb ("a pleasant" ◀ "experience on the day of judgment") is not a boundary.
  - **Continuous speech.** Only where Whisper wrote no sentence punctuation for 20 s either side, a phrase edge counts even without a pause (confidence 0.72). The next phrase must then open on a subject pronoun or an interjection (`STREAM_OPENERS`: I, he, they, it's, there's, Alhamdulillah…), never on "the", "who" or "where" ("you could see" ◀ "the whiteness of his armpit").
  - **Honorifics.** An ending on an honorific ("…hungry عليه الصلاة والسلام", "رضي الله عنه") needs no translation after it.
  - **After a long break.** A unit that follows 3 s or more of silence or untranscribed audio may start a clip whatever the unit before it ended on, if its own words open a thought ("you left the house in hunger…" after 16 s Whisper missed).
  - **An opening "And"/"So" is cut (`semantic-boundaries-v7`).** When the rest of the unit opens a thought and the unit before it ended one (or lies 3 s back), the word becomes its own `opener` unit, never a clip edge. The clip starts at the next word, so the "And" is neither heard nor captioned. Editors do the same: "And the example of this hadith…" starts at "the example…". "and then…" and an "And" after an unfinished sentence stay together.
  - **More word checks:** "uh", "um", "why" and "how" endings hang; "أو" ("or") continues; "and if he asks me" waits for its main clause like "if he asks me".
  - **Measured offline on the 15 saved talks** (`boundary_report.py`):
    - The longest stretch with no clean edge fell from 196 s to 46 s in Humanity #2, from 190 s to 158 s in Mortality #5, and to under 50 s in most talks.
    - Possible 25–60 s clips went up in 13 of 15 talks (Humanity #2: 146 → 303).
    - A sample of the new edges was read by hand. Most are real sentence breaks ("there's no food ◀ they don't know where to go"). A few are still off ("the more patient ▶ he becomes").
- **Inside Arabic speech**, a clip may only start at a quote opener (قال, فقال, يقول, يا, أشهد…) or where the speaker switches from English into Arabic.
- **A clip does not end on an Arabic line that the speaker translates next**, since English viewers would miss the payoff.
- **End buffer (since 2.8.13).** After the boundary is chosen, the clip runs on past its last word so the speaker finishes saying it; Whisper often times a word's end early. The buffer is at most 3 s and stops 0.05 s before the speaker resumes, found from the audio silence that starts up to 0.3 s before or 1.5 s after the last word's end (`end_buffer_seconds`). Without such a silence, the next word's Whisper start is used; at the end of the talk the full 3 s applies.
  - Why not a fixed 3 s: measured on the 10 saved talks, the next sentence starts 0.5–1.1 s (median) after a clean ending, and only 6 of about 550 endings have 3 s of silence. A fixed 3 s would add part of the next sentence to almost every clip. Real "Humanity #2" endings got 0.37–0.77 s.
  - Captions are built up to the last word only (`speech_end`), and the last caption stays on screen until the clip ends.
  - A clip can therefore run up to 3 s over the 60/120 s limit.
  - The project manifest stores `speech_end` and `end_buffer` for each clip.

These rules came from reviewing five reels where every one started or ended mid-thought. They catch 6 of the 7 bad cut points; the seventh was a content problem for the ranking step.

### How picks are ranked (since 2.7.0)

**With ChatGPT (since 2.8.10; one request per analysis since 2.8.11, with no post copy since 2.9.6; model `gpt-6.2-sol` by default since 2.8.12, chosen under Setup since 2.9.54; tokens logged to `runtime/openai_usage.log`)** clips come from a whole-talk story map: a whole story, a complete beat, or the strongest parts of one story stitched together (2.9.0), each with its own set-up and payoff, within the same 60/120 s limit. They are ranked by seven Islamic-content gates (complete quote, translation present, faithful to the speaker, rulings in context, right person, respect, sensitive topics) and then by five criteria the code adds up (story complete 35, clear teaching 25, stands alone 20, engagement 15, clean audio 5). The cut-off stays 60. Clips scoring 60–64, or where the model was unsure about the speaker's meaning, a ruling or a sensitive topic, show "Needs review" on their card. The clip-length limits and the boundary rules above are unchanged. Details are in [SEMANTIC_CLIP_PIPELINE.md](SEMANTIC_CLIP_PIPELINE.md).

The rest of this section describes the window-based route, used without an OpenAI key, with **This PC** chosen, when a ChatGPT request fails, or (with ChatGPT) for talks over 120,000 characters:

- Both model passes are told what a good reel is: a stranger scrolling should understand it without the rest of the talk, ideally a story moment with its payoff or a clear lesson.
- Introductions, plans for the talk, which books record a hadith, its grading or chain of narration, and side remarks score low. So do clips that end just before their payoff.
- The ranking pass sees the text said just before and just after each candidate.
- After the model scores, three deterministic checks apply:
  - a reason that names a weakness ("unclear", "incomplete", "intro", "source", "cuts off"…) caps the score at 55, below the 60 cut-off;
  - a clip with more than 4 s of untranscribed speech in one place, or more than 6 s in total, loses 15 points;
  - selected reels must be at least 10 s apart, so one scene is never split across two reels.
- Post copy uses the pass-one summary of the clip as context, not the ranking reason.

## Speech recognition

- Model: Whisper Large v3 Turbo via faster-whisper / CTranslate2, downloaded once by `Install.bat` (about 1.6 GB). If it is missing, the app downloads it with the first talk.
- Device: NVIDIA GPU (`int8_float16`, beam 3) when at least 4 GB total and 3 GB free; otherwise CPU `int8` with 2–6 threads (beam 2). A failed GPU load falls back to CPU automatically.
- Audio: FFmpeg extracts a 16 kHz mono WAV (~115 MB per hour) so long videos are not re-decoded, and the language check reads only the seconds it needs.
- **Term corrections** (2.7.1): after transcription and the spoken-language check, `glossary.py` replaces known mishearings ("synod" → "sanad") in segment text and word timings. Users add `wrong => right` lines in `runtime/glossary.txt`.
  - Whisper's `hotwords` option was tested on 2.5 minutes of a real talk and rejected. It caused repetition loops, lost the Arabic script, merged 57 segments into 11, and appended the term list as invented speech.
  - Do not pass `hotwords` or `initial_prompt` to Whisper without measuring on mixed Arabic/English speech first.

### Keeping captions in the spoken language

Whisper chooses one language per 30-second window. Two measured problems on Arabic/English talks, and their fixes:

1. **Long stretches** (a second khutbah, a du'a) were forced into the opening's language and came out as invented English. Fix: with Auto-detect, the language is re-detected per window (`multilingual`).
2. **Short recited sentences inside English** came out as Latin transliteration ("Qala fa waqaftu…") or invented English. Fix: Latin lines of 3+ words with almost no common English words, or that Whisper scored as a failed decode (average log-probability below −1.0), are re-transcribed in Arabic. The Arabic version is kept only when language identification is confident, or when its decode is clearly more confident than the original and itself confident (≥ −0.5).

Arabic-script text is never rewritten to English: language identification misreads short Arabic quotations in an English speaker's voice. Cost measured on an RTX 3050: about 8 s for a 30-minute talk.

If you choose a specific language instead of Auto-detect, that choice is respected for the main transcription.

## Captions

- New captions come from Whisper word timings: at most 7 words, starting a new caption at every Whisper phrase, pause, sentence end, and switch between Arabic and Latin writing.
- Since 2.7.0, three changes make captions easier to read:
  - **Fragments join up:** Whisper segments of three words or under a second that continue the same phrase join the next segment, unless it starts with a capital (other than "I").
  - **Better line breaks:** a phrase over 7 words is split at the best-reading points (after a comma, before "and/so/because", at a Whisper phrase boundary) instead of into equal parts.
  - **Longer on screen:** each caption stays on screen for at least 1 s where there is room, extending into the silence after it or borrowing up to 0.5 s from a long neighbour. It never runs past the clip end.
- Measured on the 20 clips in this library, captions under 0.8 s fell from 22% to 8%. A few remain in very fast speech.
- Saved or edited captions are never regrouped across cues; only a cue longer than 7 words is split within itself.
- **No AI caption cleanup (removed in 2.8.20).** Clip captions keep Whisper's text; Arabic and religious wording is flagged for review. The removed option (checkbox "AI caption cleanup (slower)", setting `"caption_cleanup"`) ran a local punctuation pass that rarely changed anything and took about 5 minutes per 5 clips. A saved setting is ignored. The notes below describe what it did.
- (2.8.18–2.8.19) The cleanup ran after the clip analysis in batches of 12 captions, about 20–26 s each on the 4 GB GPU. Its progress first showed as "Analyzing transcript… 99% · Ollama qwen3.5:4b", which looked as if ChatGPT's analysis had fallen back to the local model.
- (Until 2.8.19) When on, local caption cleanup only applied punctuation/capitalization edits that pass a word-for-word safety check. A cue is flagged for review only when it contains Arabic or religious wording, or when the model proposed an unsafe or uncertain edit; unchanged cues keep the Whisper text without a flag. Measured with `qwen3:4b`: 47 cues, 0 edits, 2 flags (religious wording), about 1 minute — with today's small models this step rarely changes text.
- **No dots at the end of a burned-in caption (since 2.8.21).** A full stop, an ellipsis ("..." or "…") or an Arabic full stop at the end of a caption is not burned into the clip (`caption_styles.without_end_dots`), also when a closing quote or bracket follows. Question marks, exclamation marks, commas and dots inside a caption stay, and a caption that is only dots is not shown. This applies to every new clip and caption-editor re-render. The clip's `.srt` file keeps Whisper's punctuation.
- **Fixed position, never over the speaker's face (since 2.8.19).**
  - Every caption ends 20% from the bottom of the video: its bottom edge is at y = 1536 of 1920, in every style and in the fallback renderer (`caption_styles.CAPTION_BOTTOM_Y`). Text grows upward from there, so 1-line and 3-line captions end at the same height.
  - Before, the bottom edge was drawn per clip from 1448–1488 (23–25% from the bottom).
  - The face detection that centres the crop also records the bottom of the speaker's face (chin; `speaker_face_bottom` in the manifest). A caption may only use as many lines as fit between the chin (plus 24 px) and the 20% line (`max_caption_lines`), and never more than two lines (`MAX_CAPTION_LINES`, 2.9.2). A caption that would need more is shown as two or more shorter captions over the same time (`split_cues_to_fit`), split as evenly as possible, at the same size and position.
  - Line breaks are decided once per caption (`caption_lines`) and burned in as fixed `\N` breaks with `\q2`, leaving room for the enlarged highlighted word, so the lines never change while the highlight moves (2.9.3).
  - Measured on the Jummah clip in the user's screenshot (chin at 1168 px): 2 lines at most, so a 7-word caption became two captions. Humanity #2 (chin at 640 px) keeps whole captions.
  - If even one line would reach the face, the clip is flagged "Needs review". Without a detected face there is no limit.
  - Earlier measurement: a bottom edge at 1580 overlapped Instagram's open-Reel description, and 1536 is 44 px above that. Check a posted Reel.
- **Zooms on key lines (2.10.0).** `effects.plan_zooms` alternates the normal crop and a closer one, aiming at 3 to 5.5 seconds each (4 to 7 before 2.12.0), with the closer one on the stronger lines.
  - `cut_moments` looks for quiet in the sound, 12 dB below the speaker's average: 0.12 s at a sentence break, 0.2 s between two words inside a sentence. Where neither is found for over 5 seconds, 0.1 s at 8 dB counts too, or 0.06 s at 5 dB at the end of a sentence, because in an echoing hall it never gets quieter. Over 7 seconds, 0.06 s at 8 dB between two words counts. Only the picture changes there, so no sound is lost. Nothing within 1 s of Arabic is used; Arabic words in a row count as one passage.
  - What is said (2.12.0): `line_strengths` adds to the strong words a turn ("but the problem") and a phrase said three times within a few lines ("we defend"). The clip may open with the closer picture when its first line is strong. A pause that was shortened gets a change of framing where possible, which hides the small jump.
  - Phrases stay whole (2.12.1): `between_phrases` allows a change only before a word that can begin a phrase. In a shot over 7 seconds other places count too, but never right after a small word such as "of" or "the". `spoken_lines` splits a long sentence, so its strength counts where the strong words are, and people and places ("schools", "parents") count more than ideas.
  - The speaker is centred again at every change (2.12.0). `normal_stretches` gives each stretch of the normal crop its own middle, saved as `normal`; before, the whole clip had one. The middle only moves at a change, so the picture never drifts.
  - The face is looked for twice a second (`track_faces`), with the YuNet model that also checks the covers. From the side, the middle moves towards the back of the head, so the whole turban fits. `best_framing` takes the first of 1.15, 1.12, 1.10 and 1.08 that keeps the face whole, and 1.08 where the face was not seen for over 2 seconds. The chin keeps its height where it can; captions stay below it.
  - Measured on 10 saved clips of 36 to 108 seconds: a change about every 5 seconds. The longest hold was 6 to 8.4 seconds, where it was up to 10.4 before 2.12.0. Clips with longer Arabic passages hold longer: 13 and 33 seconds in two of them.
  - A 1080p source is enlarged 1.78 times for a 9:16 clip and 2.04 times when zoomed. `MAX_ENLARGEMENT` is 2.05, so 720p gets no zoom.
  - The zoom is applied inside each part of a stitched clip. Applied after the join, its framing changed one frame before the picture did.
  - `project.json` keeps `zooms` and `face_track` per clip, in seconds of the clip since 2.11.0 (`shown`) and of the talk before (`closer`). The same plan is used again until the clip is cut or gets a new caption style. Plans from before 2.12.0 have no `plan` number and keep their look.
- **First and last line (2.13.0).** `set_edges` runs after the clips are chosen and before their captions are made. `clip_edges` decides from the thought units and the silences, without a model.
  - At the end it leaves out a promise the clip does not keep ("I'm gonna explain to you what I mean"), a list that is only announced, and the khutbah's closing words. A sentence that breaks off is finished (up to 8 seconds more) or left out.
  - In front it leaves out a warm-up ("I talked about four methods") or a heading the next line names ("Finally, marriage."), up to 12 seconds.
  - It never leaves out a "but", a condition, a source or Arabic (closing words aside), never goes below 25 seconds, and only cuts in a real silence. When in doubt the clip stays as chosen.
  - Measured on 150 saved clips: 9 got another ending and 3 another start. All 12 were read and were better.
- **Lines said twice (2.15.0).** `cut_repeats` runs after `set_edges`; `pacing.repeated_lines` finds them. Only the very same 2-14 words twice in a row, each after a real pause of 0.25 s, are cut: the first one goes, and the clip gets one part more. A changed word ("lose hope, lose momentum"), a line said three times, short sentences, questions, prayers, sacred names and Arabic stay. At most three cuts a clip, 1-6 s each. The silence must lie between the two words by their sound, because Whisper stretches words into silences; `move_words_to_sound` corrects the caption times the same way. On 150 saved clips: 7 cuts, each read with its timings.
- **Coloured words (2.15.0).** Looks that colour one word per caption choose a number, then a word that names something to feel or picture ("rights", "parents": `effects.word_strength`), then another long word that isn't in `_PLAIN_WORDS`. A caption may have none. A clip that keeps its look on a re-render keeps the old choice (`key_words` = 1). Looks that colour each word as it is spoken are unchanged.
- **Pace (2.11.0).** `pacing.py` only changes the clip's parts (`segments`), so trims, cuts and re-renders work as for stitched clips.
  - `long_pauses` uses the silences from `detect_audio_pauses`. On 140 saved clips it removes about 5% of the time. The cuts are saved as `pauses_cut`; a join listed there does not force a change of framing.
  - Parts begin and end between two pictures (`on_frames`). Measured after 12 parts, the sound is 3 ms off.
  - `opening_lines` chooses by rules: 9 of the 140 clips have a line. qwen3.5:4b was tried as the judge, but it accepted weak lines and never answered "none".
  - The opening line is read from a second input of the same video. From one input, everything before it would wait in memory. Peak memory was about 1 GB.
- **Professional styles (2.9.25, wider in 2.9.26): what new clips get.** Bold Segoe UI with a thin outline or soft shadow, or on a calm box, with one accent colour on the spoken word or on one key word. There are 19 text and box bases and 18 accents, which make 111 combinations that pass the contrast and colour-blind checks. New seeds start with `p4-` (`p3-` in 2.9.25). The rules below for not repeating colours still apply.
- **Caption colors (2.9.8, saved clips only since 2.9.25).** There are 43 palettes in `caption_styles.CONFIG["palettes"]`: 11 original ones and 32 added in 2.9.8 (colored text such as cyan, mint, lime, sky, lavender, pink, coral, peach, aqua, gold, orange and lemon, and colored boxes). Every palette passes the contrast and color-blind rules. Seeds from 2.9.8 to 2.9.24 (`p2-…`) pick evenly from all of them; seeds saved before 2.9.8 keep their original palette. A re-render never repeats the palette or main caption color (text, or box for a box look; CIEDE2000 ≥ 15) of the clip's last 4 looks (`caption_style_history`). New clips in a run also differ from the 6 clips rendered before them. This needs "Random caption styles" on; with it off, every clip uses the classic white look.
- **One fixed caption size, 72 (since 2.9.27, user decision).** Every caption is drawn at ASS font size 72 (`caption_styles.CAPTION_FONT_SIZE`) on the 1080×1920 video, in every font, style, colour, case and language (Arabic too), on every render: first renders, trims, re-renders, Redo and the fallback renderer.
  - The letter-height sizing below made captions too big on a phone (Segoe UI at 107). Size 72 gives Segoe UI Bold lowercase letters about 27 px tall, roughly 18 CSS px text on a 360 px-wide phone.
  - 72 is the app's original size, and it sits inside the 55–75 range caption guides give for 1080×1920.
  - New clips have no ALL CAPS, which would read larger at the same size.
  - Smaller text fits more per line, so a 7-word cue usually takes 2 lines.
  - Saved clips get size 72 on their next render; their colours don't change.
- **Until 2.9.27: one large caption size by letter height (2.8.14).** Every caption style was sized by measured letter height, not by a font size drawn from a range (`caption_styles.readable_fontsize`).
  - Mixed-case captions show 40 px lowercase letters on the 1080×1920 video (`CAPTION_X_HEIGHT`). ALL CAPS captions show 56 px capitals (`CAPTION_CAP_HEIGHT`), the same as the capitals of mixed-case captions.
  - This gives size 107 for Segoe UI and Segoe UI Black, 110 for Arial Black, 75 for Impact (87 in ALL CAPS), 79 for Bahnschrift and 89 for Trebuchet MS.
  - Arabic captions use Arial Bold in every style (2.9.80): its vowel marks are slanted as in print, where Segoe UI draws flat dashes. Lines with vowel marks get 20% more space between them, and punctuation is kept on the left side of an Arabic line. An English caption with only a sign such as ﷺ keeps Segoe UI.
  - Before: lowercase letters ranged from 21 px (Arial Black at 58) to 47 px (Impact at 88) between clips.
  - Why 40 px: on the narrowest common phone (360 CSS px wide, so 3 video pixels per CSS pixel), it matches about 27 px text, above WCAG's 24 px (18 pt) "large text".
  - The fallback renderer used without libass uses the same size and no longer shrinks long cues to 30 px.
  - Larger text wraps onto more lines: a 7-word cue takes 2–3 lines, and up to 4 in a box style. The block grows upward from the bottom edge, so it stays clear of Instagram's controls.
  - Saved clips keep their look (same seed, same colors) and get the new size on their next re-render or Redo.
- Rendering: one ASS file per clip (pysubs2) burned in by FFmpeg's libass `subtitles` filter, which shapes Arabic (HarfBuzz) and orders mixed Arabic/English lines (FriBidi). Style lives in `CAPTION_STYLE` in `mwn_app/clip_engine.py` (font, size, outline, shadow, vertical centre, side margins).
- If an FFmpeg build lacks libass, the previous Pillow image overlay renderer is used automatically.

## FFmpeg

The bundled `imageio-ffmpeg` binary is used for audio extraction, frame sampling, rendering, trimming, and posters. NVENC is used when a working NVIDIA encoder is detected; otherwise libx264. Caption files and working files go to short temporary folders under `runtime/temp` so Windows path limits are never reached.

## Cover pictures (2.11.7)

- `mwn_app/assets/faces` holds two models from the OpenCV Zoo, with their licenses: `face_detection_yunet_2023mar.onnx` (MIT, 0.2 MB) and `facial_expression_recognition_mobilefacenet_2022july.onnx` (Apache 2.0, 4.8 MB; its authors report 88% on the RAF-DB test set). They run on the processor with OpenCV; no picture leaves the PC.
- The limits in `face_look.py` were set by eye on 144 moments of 12 real clips. A wide-open mouth is read as "happy" with some surprise, so more than 8% surprise is left out.
- It can miss a blink behind glasses, and one speaker's plain look can be read as sad. Look at the cover before you publish it.

## Nasheeds and volumes (2.9.57)

No AI and no network. `nasheeds.py` and `audio_mix.py` use FFmpeg and numpy.

- **Tone of a nasheed.** Note starts per second and brightness say lively or quiet; major or minor says bright or grave. That gives Cheerful, Motivating, Calm or Reflective. A clear word in the title ("Happy", "Victory") decides (2.9.63); the sound only settles the rest. The user's own choice, made under Setup, Nasheeds, is kept.
- **Tone of a clip.** Word lists for each tone are counted in the captions, and three times in the clip's summary. Words that nearly every lecture has ("community", "work") count half. No known word means Calm. A random nasheed of that tone is picked, first one that no other clip in the project uses; if there is none, the nearest tone.
- **These are rules of thumb.** The middle point for lively or quiet comes from 18 real nasheeds (2.9.63); nobody has labelled them by ear, and pace alone separates the tones poorly. The clip words were tuned on the saved clips' captions.
- **Volume.** Both are measured in LUFS. At the recommended 50% the nasheed is 18 dB below the speaker, at 100% 6 dB below. The part of the nasheed that is heard is measured, not the whole file, and it stays at one level all through (since 2.15.2; before, it rose 4 dB in pauses). Each 10 points are 2.4 dB. It loops with a crossfade (a chosen start applies to the first round only), and fades in and out. A small dip around 2.6 kHz leaves room for the voice, and a limiter prevents clipping.
- **Arabic.** The nasheed plays under Arabic too, including Qur'an, hadith and du'a (the option to silence it was removed in 2.9.65).

## Memory guidance (8 GB RAM systems)

- Whisper and the local AI model never run at the same time: Ollama models are unloaded before Whisper loads, and Whisper is released before clip analysis.
- **Clips per run (2.9.5):** the story request asks for up to 15 clips (`MAX_STORY_CLIPS`) and every one that passes the gates and the score cut-off is kept (`MAX_CLIPS_PER_RUN`); until 2.9.5 it was 6 asked, 5 kept. Later runs keep all existing clips and only add new ones.
- **Create clips** and **Find more clips** (formerly Redo clips) in the studio run in their own worker process (`--extract-clips`), which never imports Whisper (`faster_whisper` or `ctranslate2`). They cannot start while a transcription is running. Each run is logged to `runtime/performance.log` with `"job": "create_clips"` or `"redo_clips"` and `"whisper_loaded"`.
- `qwen3.5:4b` is the tested model (3.3 GB). On a 4 GB GPU about half of it runs in system memory, so clip analysis is somewhat slower than with the earlier `qwen3:4b`.
- Close browsers and other heavy apps during transcription of long videos.
