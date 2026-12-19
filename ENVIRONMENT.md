# Environment and secrets

## Optional OpenAI API credential

Social post generation and reel-cover headline analysis require an OpenAI API key and may incur API charges. The app reads `OPENAI_API_KEY` from its process environment. It does not load `.env` files or plaintext key files.

For a temporary PowerShell session, set `$env:OPENAI_API_KEY` before launching `MWN.vbs`. For normal desktop use, add `OPENAI_API_KEY` as a Windows user environment variable and restart the app. Keep the value private; do not paste it into project files, logs, screenshots, or shared archives.

`.env.example` documents the variable name only. The former `openai_api_key.txt` was not copied from the source project.

## Automatically configured paths

`mwn_app.config` sets these under `runtime/` so model libraries and temporary work remain portable:

- `TEMP`, `TMP`
- `HF_HOME`, `HUGGINGFACE_HUB_CACHE`
- `TORCH_HOME`, `XDG_CACHE_HOME`, `PIP_CACHE_DIR`, `CUDA_CACHE_PATH`
- `OLLAMA_MODELS`, `OLLAMA_HOST`, `MWN_OLLAMA_BASE`

Do not set these manually unless diagnosing an installation. User transcripts and projects are stored separately under `outputs/` and `projects/`.

## Network and local processing

YouTube media is downloaded for transcription. The Whisper model and software are downloaded by setup. With `OPENAI_API_KEY` set, clip selection sends the talk's transcript text once to OpenAI (ChatGPT), and the same request writes each clip's post copy; without a key, or if that request fails, clip selection uses the local Ollama service. There is no AI caption cleanup (removed in 2.8.20). When a drafted post fails its checks, social post generation sends each selected clip's transcript, talk title, and clip context to OpenAI after the clip renders; regenerating post text sends that clip's transcript and context again. Cover theme/title generation sends transcript text (capped at 6,000 characters). Video frames and rendered media are not uploaded by this app.
