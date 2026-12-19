# Environment and secrets

## Optional OpenAI API credential

ChatGPT clip selection, post text, cover titles and the 10 Takeaways text require an OpenAI API key and incur API charges. Without a key, the local AI model chooses the clips, and covers can still use your own text. The app reads `OPENAI_API_KEY` from its process environment. It does not load `.env` files or plaintext key files.

For a temporary PowerShell session, set `$env:OPENAI_API_KEY` before launching `MWN.vbs`. For normal desktop use, add `OPENAI_API_KEY` as a Windows user environment variable and restart the app. Keep the value private; do not paste it into project files, logs, screenshots, or shared archives.

`.env.example` lists the variable names only; the app does not read it.

## Optional Instagram token

The **Publish** button reads `INSTAGRAM_ACCESS_TOKEN`, set the same way. It lasts 60 days. `INSTAGRAM_USER_ID` and `INSTAGRAM_GRAPH_VERSION` are optional. See [INSTAGRAM_SETUP.md](INSTAGRAM_SETUP.md).

## Automatically configured paths

`mwn_app.config` sets these under `runtime/` so model libraries and temporary work remain portable:

- `TEMP`, `TMP`
- `HF_HOME`, `HUGGINGFACE_HUB_CACHE`
- `TORCH_HOME`, `XDG_CACHE_HOME`, `PIP_CACHE_DIR`, `CUDA_CACHE_PATH`
- `OLLAMA_MODELS`, `OLLAMA_HOST`, `MWN_OLLAMA_BASE`

Do not set these manually unless diagnosing an installation. User transcripts and projects are stored separately under `outputs/` and `projects/`.

## Network and local processing

Transcription, captions, rendering and slide drawing run on this computer. These actions use the internet:

| Action | What is sent, and where |
|---|---|
| Setup | Nothing personal; downloads from python.org, GitHub (Ollama), PyPI, Hugging Face (Whisper) and Ollama's model library |
| Transcribe, or create clips for an audio-only project | The video's address, to YouTube |
| Create clips / Find more clips, with a key | The talk's transcript, once, to OpenAI. Sometimes one or two short follow-up requests to confirm who an opening "he" is. Talks over 120,000 characters are sent in parts |
| **Post text** | That clip's transcript, the talk title and the clip's lesson, to OpenAI |
| **Cover** without your own text | That clip's transcript (at most 6,000 characters), to OpenAI |
| **10 Takeaways** | The talk's transcript (at most 60,000 characters) and title, to OpenAI |
| **Refine with ChatGPT** | A small picture of the cover slide, the talk topic and your direction, to OpenAI |
| **Publish** | The finished clip and its caption, to Instagram |

Covers and post text are never requested automatically (since 2.9.6). Without a key, or if the clip request fails, clips are chosen by the local Ollama model and nothing is sent to OpenAI for that step. Video frames are never sent to OpenAI. Token use is logged to `runtime/openai_usage.log`, without any text.
