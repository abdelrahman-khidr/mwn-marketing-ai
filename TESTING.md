# Testing

## Automated checks

Run from the project root with the app's own Python (install the check tools once with `.\runtime\python\python.exe -m pip install -r requirements-dev.txt`):

```powershell
$python = ".\runtime\python\python.exe"
& $python -m compileall -q mwn_app tests
& $python -m unittest discover -s tests -v
& $python -m pip check
& $python -m ruff format --check .
& $python -m ruff check .
& $python -m mypy
```

The suite (496 tests) takes about a minute and covers:
- the main window's look (`tests/test_themes.py`): readable colours in both themes, no colour codes in the window code, smooth round shapes, the moon and sun, and long text cut to one line;
- the Setup tab (`tests/test_setup.py`, 2.9.53; services faked, network blocked, keys saved under a test name and removed): saving, replacing and removing keys, keys from Windows, pasted-key mistakes, the free tests, card states, Instagram renewal and the health check;
- cuts, nasheeds and volumes (`tests/test_nasheeds_and_cuts.py`, 2.9.57; synthetic sounds and a small test video): split, cut, put back, undo; captions and source parts after a cut; tone of a sound and of a clip; picking; ZIP import; the level below the speaker; changing and removing a nasheed without mixing twice; where a nasheed starts; a missing nasheed leaving the clip unchanged; the editor not freezing while it waits for the app; the sound file for listening;
- the volume from Setup, measured in the finished file of a new clip at 20, 40 and 80% (2.15.2);
- what runs what (`tests/test_jobs.py`, 2.9.54; no network): defaults, saved choices, no paid backup by itself, every request sent once with the chosen model, failure messages, clips with the backup off, the month's cost and the warning amount. `tests/__init__.py` points settings and usage logs to a temporary folder, so tests never touch yours;
- cutting an opening "And"/"So" (`tests/test_unpunctuated_boundaries.py`, `OpeningAndTests`): split off when the rest opens a thought, also when Whisper made it its own unit; not for "and then…" or after an unfinished sentence; a pick on the lone word starts after it; the unit before may end a clip;
- clip edges in stretches without punctuation (`tests/test_unpunctuated_boundaries.py`, real "Humanity #2" timings): a silence credited to the Whisper phrase edge it touches; phrase edges with a 0.45 s pause before a clause opener; continuous speech breaking only before a pronoun and only far from punctuation; never before "the" or "who"; honorific endings; and the "uh", "why", "and if…" and "أو" checks;
- stitched clips (`tests/test_stitched_clips.py`): parts kept in spoken order and inside their story; touching parts and tiny cuts merged; parts out of order, outside the story, too short or over the limit rejected; part edges moving outward; a cut that drops a "but" or "unless" failing G3; quote checks at every join; the whole route with a mocked answer (selected, flagged for review, reused from the cache); captions moved onto the joined timeline; trimming back to source parts; the FFmpeg cut-and-join filters (with and without audio, closer framing on every second part); join buffers; and "[cut]" lines in the clip transcript;
- saving covers (`tests/test_cover_export.py`): every cover is saved next to its clip as `<clip name> - cover.png`, a new one replaces it, and an image the user edited is kept;
- the choice of cover pictures (`tests/test_cover_frame_rotation.py`, 2.11.7): which looks are left out, every good moment an option without a limit, a sad or angry look never offered while there is another, always one picture;
- the cover layout and chin-to-badge zoom (`tests/test_cover_reframe.py`): the logo badge at the same fixed place whatever the title, titles on at most two lines in the one fixed font size and panel height (never shrunk; too-long titles rejected), no zoom when the chin is 10% of the cover height or less above the logo badge, a top-anchored zoom that lands the chin at exactly 10% otherwise, also when the speaker's eyes are not visible, no zoom cap (a very high face still zooms all the way), no zoom without a face, the face in the middle even at the edge of the video, the top edge kept in frame, no gradient at the top of the cover, and sharpening only when the zoom lost detail;
- no dots at the end of burned-in captions (`tests/test_caption_styles.py`, `tests/test_audit_fixes.py`): full stops, ellipses and Arabic full stops removed, other punctuation kept, dot-only captions dropped, in both the libass and the fallback renderer, while the clip's `.srt` keeps the dots;
- the caption position (`tests/test_caption_styles.py`): every style ending 20% from the bottom (y = 1536), saved seeds keeping their look, and captions limited to two lines and to the lines that fit below the speaker's chin, split into shorter captions otherwise (real chin heights from the Jummah and Humanity #2 clips);
- no AI caption cleanup (`tests/test_captions.py`): clip captions keep Whisper's text without any model request, Arabic and religious wording is still flagged, and the option is gone from settings and screens;
- the clip length limits (`tests/test_clip_length.py`): 60 s, or 120 s with "Allow longer clips" for both new and redone clips, and no screen still saying 90 seconds;
- professional caption styles (2.9.25, `ProfessionalStyleTests`):
  - new clips only get "p3-" professional styles;
  - 2,000 of them pass every readability and colour-blind rule;
  - only Segoe UI or Segoe UI Black, white text (black only on a white box), no size change on the highlight and one kind of emphasis;
  - keyword colour on one word per caption, a number first;
  - older seeds keep their look;
- the wider professional palette (2.9.26, `WiderProfessionalPaletteTests`):
  - 3,000 "p4-" styles pass every rule;
  - at least 6 text colours, 13 box colours, 15 accents and more than 100 colour combinations;
  - every base has at least 2 visible accents;
  - still only clean fonts, no size-changing highlight, no glow;
- one fixed caption size (2.9.27, `tests/test_caption_styles.py`, `ReadableSizeTests`):
  - every generated style (old, classic, 2.9.25 and new) and every new seed at size 72;
  - Segoe UI lowercase about 27 px;
  - no ALL CAPS on new clips;
  - Arabic lines at the same size;
  - long cues never shrunk by the fallback renderer;
- repeated lines, first and last line scores and coloured words (2.15.0, `tests/test_clip_steps.py`);
- the upload queue: order, marks, moved projects, and an edit that must not undo a mark (2.15.0, `tests/test_uploads.py`);
- the first and last line of a new clip (2.13.0, `tests/test_clip_edges.py`): promises, broken-off sentences and warm-ups left out; "but", conditions, Arabic and short clips left alone;
- trims that keep whole words, and captions without the words that were cut (2.12.1, `tests/test_nasheeds_and_cuts.py`);
- the pace of new clips (2.11.0, `tests/test_pacing.py`): which pauses are shortened and which stay, the ending, which lines may open a clip, captions of a clip whose opening line is heard twice, trims of it, and a clip that is still made when one of these steps fails;
- the zooms on key lines (2.10.0, `tests/test_effects.py`): only in real pauses and at joins, 3 to 7 seconds where pauses allow, on repeated phrases and turns, the speaker centred again at every change (2.12.0), no cut inside a short phrase (2.12.1), not beside Arabic, the whole face inside, a smaller step where the full one does not fit, less or none for a soft source, never on top of the join zoom; and no zooms on older clips after saving again;
- the clip end buffer (`tests/test_end_buffer.py`, real "Humanity #2" endings): up to 3 s after the last word, stopping where the audio shows the speaker resuming, falling back to the next word's start, the full buffer at the end of a talk, and the last caption held over the buffer;
- story clips (`tests/test_story_clips.py`, 59 tests, examples from "Stories of the Prophet #8" and "Humanity #2"):
  - the compact talk text: `ID text` lines with 15 s time markers, punctuation-only units left out, and the same system text for every talk;
  - story-map validation: unknown IDs, parts out of order, overlapping stories;
  - clip choice: whole story or beat, clips outside their story, no padding into the next story, edges only moving outward, duplicates;
  - the completeness check: a clip a first-time viewer cannot follow is rejected, a minor gap is kept and recorded, and the prompt asks for a clip per story and every beat of a long story; back-to-back story clips are both kept, and overlapping ones keep the better; a clip opening mid-story on "he" moves back to its story's set-up, or is flagged when that does not fit; the story answer names an opening "he" without extra requests when the name was said before the clip, and falls back to the two-request check otherwise;
  - each deterministic gate: a clip starting on a translation, ending inside a recitation or before its translation, an untranslated closing dua, honorifics allowed;
  - the gate-and-criteria scoring: a ruling cut before its condition, uncertain G3 flagged, borderline scores flagged;
  - the whole route with mocked ChatGPT answers: exactly one request; the "who is he" check only for selected clips, with G5 on failure; fallback to local-only windows; no local model for the whole-talk request;
  - no post copy in the story request or while rendering (2.9.6): post text is requested only for the clip the user chooses;
  - the cheaper model (`gpt-6.2-sol`), and a model change re-running the analysis instead of reusing the cache;
  - OpenAI token logging, without transcript text;
- the analysis backend switch (ChatGPT with a key, local Qwen without one or after a failed request) in `tests/test_analysis_backend.py`;
- naming the person behind a clip's opening "he/she/they" (detection, choice list, two-answer agreement, caption brackets, score cap) in `tests/test_clip_context.py`;
- the 700-character cap on generated community posts;
- glossary corrections in text and word timings, including Whisper's split word pieces, and a check that Whisper is never given hotwords;
- the clip boundary and pick rules, using the real cut points from a reel review (`tests/test_clip_boundaries_and_picks.py`);
- caption fragment joining, comma-aware splitting, and the 1-second minimum on screen;
- every transcription becoming a project (including audio-only ones);
- a failed clip run keeping its project;
- Find more clips keeping every existing clip (with its edits) and appending the new ones (`test_transcript_projects.py`); up to 15 clips asked for and kept, clips already made listed in the request, repeats skipped and new clips numbered after existing ones (`test_keep_all_clips.py`);
- audio-only projects downloading their video before clips;
- the clip worker running in a fresh process without importing Whisper;
- clip transcript ranges.

It also covers portable paths, project path rebasing, atomic manifest writes and post-copy merging, trim/re-render failure safety, clip-length extension, caption grouping (7-word cap, no cross-cue regrouping, no mixed Arabic/Latin captions), libass ASS generation, the spoken-language repair rules, WAV slicing, Qwen3-only model selection (other installed families ignored, including under low graphics memory), settings persistence and post-copy validation and retry. Tests do not call YouTube, Ollama, OpenAI; those are mocked. FFmpeg clip exports are mocked too, except in the cuts and nasheed tests, which use small made-up files.

## Manual integration checks

1. On a new folder, run `Install.bat`: confirm it shows steps 1/7 to 7/7 with progress bars, ends with "Setup is complete" and opens the app. Close it and start it with `MWN.vbs`.
2. Transcribe a public short YouTube video; confirm `.txt`, timestamped `.txt`, and `.srt` output.
3. With `OPENAI_API_KEY` configured, create multiple clips; confirm the gallery opens with no covers or post text. Press **More**, then **Write post text with ChatGPT**, on two clips and confirm each gets a distinct caption and 5–10 relevant hashtags, saved in the project manifest. Read them aloud: each should make one point from its clip, and not go from a question to "Let's…" to another question. Press **Prepare post** on another and confirm it gets a cover and post text.
4. In a saved project, regenerate post text for multiple clips; confirm each gets a distinct caption and 5–10 topic hashtags, then confirm the card's **Copy post text** button includes both.
5. Edit post text (**More → Edit post text**), save it, reopen the project, and confirm the card preview and **Copy post text** contain the saved caption and hashtags.
6. Reopen the saved project, edit a clip's captions and trim it in **Edit**. Under **More**, press **Show clip in folder** and confirm File Explorer selects the right file.
7. With `OPENAI_API_KEY` configured, regenerate a cover; verify it is 1080×1920, that `<clip name> - cover.png` next to the clip is the new cover without any extra step, and that video frames remain local. Make it again several times: each time another moment, more than three, and never a sad, grumpy or odd look.
8. Transcribe a talk that alternates Arabic recitation and English; confirm recited Arabic appears in Arabic script and English stays English.
9. Confirm the Create page has no "AI caption cleanup" option, the Create clips / Find more clips dialog has boxes only for "Longer clips", "Random caption styles", "Zoom effect" and "Add a nasheed from your library", and the Clip editor has no Re-transcribe button.
10. Render a clip with Arabic and mixed captions; confirm Arabic letters are joined, mixed lines read in the right order, and captions sit above the Reel controls.
11. **Transcript-only projects:**
    1. Transcribe with "Create Instagram clips" off. Confirm the project appears on the Projects page as "Transcript · no clips yet", and that the studio shows the transcript with working **Transcript** menu entries.
    2. Press **Create clips**. Confirm the video downloads, clips render and the gallery opens.
    3. While it runs, confirm in Task Manager that no Python process holds Whisper's memory (about 1–2 GB) and that `runtime/performance.log` records `"whisper_loaded": false`.
12. **Story clips (OpenAI key set):** press **Find more clips** on "Humanity of the Prophet PBUH #2". Confirm `story_map.json` appears next to `thought_units.json` with readable stories, that `transcript.highlights.json` shows `"route": "story map"` and `gate_rejections`, and that each clip starts at its story's set-up and ends after its payoff. A clip with "Needs review" on its card gives the reasons on the line below; hover to read them all. The analysis sends the transcript to OpenAI once. Check the real token use in `runtime/openai_usage.log`: label `story_clips` is the analysis, and `clip_social_post` appears only after **Write post text with ChatGPT** or **Prepare post**.
13. **Find more clips:** on a project with clips, press **Find more clips**. Confirm the message says all existing clips are kept, the analysis runs again (not instantly from cache), every old clip, cover and edit is still there afterwards, and new clips are added with higher "Instagram Reel" numbers. The status line says how many new clips were added (or that none were and all were kept).
14. **Edit:** open it on a clip. Check that the highlighted caption follows playback and that double-clicking a caption plays it. Save a trim alone with both boxes unticked, on a clip without zooms (fast, same look), then a caption edit with a trim (re-render). Check that the window reloads the new clip and the gallery card updates. Untick **New random caption style**, edit a caption and save: the clip keeps its colors. Tick it and save a trim: the button reads "Save trim in a new style" and the colors change. With nothing edited and the box ticked, the button reads "Apply a new caption style" and works. Unticked, it's greyed out. Each save ends with a "Clip saved" pop-up, or "Clip not saved" with the reason. After a new-style re-render the clip plays by itself from the start. After a save that keeps the style it does not. Search the captions (Ctrl+F) for a word. Check the "x of y" count, that Enter/Shift+Enter move between matches, and that the video jumps to each one.
15. **Cuts and sound in Edit:** split twice (S), choose the middle part and press **Cut out** (Delete). Play across it: the video jumps over it. Undo and redo, then save. On **Sound**, add a nasheed, tick **Nasheed under this clip**, press **Pick another**, and move both volumes while it plays. Move **Start from**, press **Listen**, and check that the clip then begins with that part, also after saving and opening it again. Listen on a phone too: every word must stay clear. Under **Setup → Nasheeds**, play and stop a nasheed, change a tone and confirm it is still there after a restart, add one with **Add files** and confirm the editor lists it too. Save, open the clip again and turn the nasheed off: the original sound is back. Under **Setup → Nasheeds**, set another **Default volume** and confirm the switch there and **Add a nasheed** on Create change together. Make new clips and confirm each card names its nasheed and the editor shows that volume.
16. **Switch project:** in the studio, open **Switch project ▾**. Type part of another project's title (try it without accents), use ↑/↓ and Enter, and check that project's clips or transcript open. Esc and clicking elsewhere close the list, and pressing the button again while it's open closes it without reopening.
17. **Setup:** press **Test** on each connected service (free). Try **Add key** with a wrong key and confirm nothing is saved. Press **Check again**, and **Check for update** next to YouTube downloader: it says "You have the newest version" and the button goes away (offline it says it could not check). Under **What runs what**, change a job, restart the app and confirm the choice is kept. Set a **Spending** amount below this month's total, press **Prepare post**, leave the cover text empty, and confirm that No sends nothing.
18. **Look:** switch with the moon and sun, and move the mouse over projects, buttons and fields in both themes: no pale corners. On a project with short, long and Arabic posts, review reasons and nasheeds, confirm every card has the same height with its buttons in the same place, also in a narrow and a maximized window, and that the cards don't move when **Prepare post** starts or ends.
19. **Publish:** with Instagram connected, publish a clip you really want to post and confirm the link is saved. Published Reels are public immediately.
20. **Uploads:** press **Choose clips**, search, and add three clips to the queue. Each reel shows its cover (or first picture), number and project name, and the covers reflow when the window is resized. In **Up next**, move one with the arrows, mark one as uploaded and take it back from **Uploaded** under **More**. Edit a queued clip and confirm that it is still in the queue. Restart the app: the order is kept. In the Studio, press **In queue** and **Uploaded** on a clip: only one is on at a time, and the Uploads tab shows the same.

`tests/tools/analysis_runs.py OUT_DIR [--runs N] [--lengths 60,90] [--talk NAME]` runs the real clip analysis on saved talks and records clips, `considered`, gate rejections and OpenAI tokens per run, without writing to `projects/`. It costs tokens: agree the run size with the user first. On 2026-11-25 the full 7-talk × 3 × 2 batch used up the API limit after 29 runs.

Online integrations and model inference require credentials, network, model files, and suitable hardware. Record unavailable checks instead of treating them as passed.

## Setup verification record (2026-12-18)

On the RTX 3050 laptop, `install.ps1` finished all seven steps in a folder where the parts were already present. The Python and Ollama download and unpacking steps were run from scratch against a local web server; a damaged ZIP, an unreachable server and a missing model each stopped setup with a clear message. Not run: a complete first-time setup over the internet with this version of the script, and a connection dropped partway through a download.

## Optimization verification record (2026-11-08)

On this machine (RTX 3050 Laptop 4 GB, 15.3 GB RAM): compileall, 66/66 unit tests, `pip check`, Ruff format, Ruff lint, Mypy, module imports, and GUI startup passed. Measured on real saved projects with local hardware:

- New transcription path (FFmpeg WAV → multilingual Whisper → spoken-language check) on a 12-minute and a 30-minute Arabic/English talk: recited Arabic previously in Latin letters or invented English now appears in Arabic script; English lines unchanged (every changed line listed and reviewed). Check cost 3–10 s.
- Clip selection with local `qwen3:4b` after the model-choice changes: 3 clips selected (scores 85/72/65).
- libass caption render of a real 89-second mixed-language clip: 8.7 s; frames inspected for Arabic shaping, order, size, and position.
- Clip analysis is Qwen3-only (2.2.1). Caption cleanup flags reduced from 47/47 to 2/47 on a real clip.
- Not run: a full YouTube download job and live OpenAI requests.

## Rebuild verification record

Post-generation unit tests mock the Responses API; they do not make a billable request. A live OpenAI post-generation request still requires a configured API key and was not run as part of the local checks.

On the rebuild machine, compileall, all 8 unit tests, `pip check`, Ruff format,
Ruff lint, and Mypy passed. Smoke checks also passed for service imports and
hidden Tk startup, CPU Whisper model loading and silence inference, a local
Ollama structured-response request, and an FFmpeg 9:16 render from synthetic
video. A public YouTube download and an OpenAI request were not run. Setup
used Python's `.exe` installer then, which could not complete on that machine.
Since 2.9.47 setup unpacks python.org's portable ZIP instead.
