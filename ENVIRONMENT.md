# Environment and secrets

## The Setup tab

Every service is optional and is connected on the app's **Setup** tab (2.9.53): press **Add key**, paste the key, then **Test and save**. It works at once, without a restart. A key the service refuses is not saved.

| Service | Used for | Key names |
|---|---|---|
| ChatGPT (OpenAI) | Choosing clips, post text, cover titles. Charged by OpenAI. | `OPENAI_API_KEY` |
| Instagram | **Publish**. The token lasts 60 days; Setup says when to renew it. See [INSTAGRAM_SETUP.md](INSTAGRAM_SETUP.md). | `INSTAGRAM_ACCESS_TOKEN` |

Without ChatGPT, the local AI model chooses the clips, and covers and posts can use your own text.

- **Where keys are kept:** in Windows Credential Manager, encrypted for your Windows account, under names starting with `MWN Marketing AI/`. Never in the app's folder. **Remove** on the Setup tab deletes them from this PC, not from the service.
- **Keys set in Windows:** user environment variables with the names above still work. A key saved in the app is used first.
- **Test** asks the service for its list of models (or the Instagram account name). It is free and creates nothing. It can't show how much credit is left.
- `runtime/settings.json` keeps the last test's result and a short hash that shows whether the key changed since, never the key.
- `INSTAGRAM_USER_ID` and `INSTAGRAM_GRAPH_VERSION` are optional and only read from Windows.

The app does not load `.env` files or plaintext key files; `.env.example` only lists the names. Keep keys out of project files, logs, screenshots and shared archives.

### What runs what, and backups

Setup lists every job, what does it and what steps in **if that fails** (2.9.54). A change applies to the next request. The defaults are what the app used before.

Every current OpenAI model that takes the app's requests can be chosen per job (2.14.0). The list shows what one use is estimated to cost, from its usual length and OpenAI's list prices (read 2026-12-26). A model that thinks longer can cost more.

| Choice | Model | USD per 1M tokens: sent / answered | A talk | A post | A cover |
|---|---|---|---|---|---|
| GPT-6.3 Astra (best quality) | `gpt-6.3-astra` | 8 / 40 | $0.33 | $0.01 | 0.46¢ |
| GPT-6.2 Sol (balanced) | `gpt-6.2-sol` | 2 / 10 | $0.08 | 0.34¢ | 0.12¢ |
| GPT-6.1 Terra (low cost) | `gpt-6.1-terra` | 1 / 5 | $0.04 | 0.17¢ | 0.06¢ |
| GPT-6 Luna | `gpt-6-luna` | 0.1 / 0.5 | 0.41¢ | 0.02¢ | under 0.01¢ |
| GPT-6.2 Astra | `gpt-6.2-astra` | 8 / 40 | $0.33 | $0.01 | 0.46¢ |
| GPT-6.1 Sol | `gpt-6.1-sol` | 2 / 10 | $0.08 | 0.34¢ | 0.12¢ |
| GPT-6 Astra | `gpt-6-astra` | 10 / 50 | $0.41 | $0.02 | 0.58¢ |
| GPT-6 Sol | `gpt-6-sol` | 2 / 10 | $0.08 | 0.34¢ | 0.12¢ |
| GPT-5.6 Sol | `gpt-5.6-sol` | 5 / 30 | $0.24 | 0.91¢ | 0.30¢ |
| GPT-5.6 Terra | `gpt-5.6-terra` | 2 / 12 | $0.09 | 0.36¢ | 0.12¢ |
| GPT-5.6 Luna | `gpt-5.6-luna` | 0.2 / 1.2 | 0.95¢ | 0.04¢ | 0.01¢ |
| GPT-5.5 | `gpt-5.5` | 5 / 30 | $0.24 | 0.91¢ | 0.30¢ |
| GPT-5.4 | `gpt-5.4` | 2.5 / 15 | $0.12 | 0.46¢ | 0.15¢ |
| GPT-5.4 Mini | `gpt-5.4-mini` | 0.75 / 4.5 | $0.04 | 0.14¢ | 0.05¢ |
| GPT-5.2 | `gpt-5.2` | 1.75 / 14 | $0.10 | 0.36¢ | 0.12¢ |
| This PC | Whisper, or the local model in Ollama | Free | Free | - | - |

Not offered: GPT-5.2 Pro and GPT-5.4 Pro (they can't answer in the fixed form the app needs), GPT-5.5 Pro (it can take minutes, so a request could be paid for without an answer), and models OpenAI is retiring.

- A free backup steps in by itself: this PC, for choosing clips.
- A paid backup asks first, once, with the reason and the usual price. A failed request may already have been charged, so the app never sends one again by itself.

### Spending

This month's cost per job, estimated at list prices (read 2026-12-26) from the app's own log, `runtime/openai_usage.log`. Requests of features the app no longer has are under "Other ChatGPT use". Requests that got no answer are not in it, though they may be charged. OpenAI's own page shows the real bill. With a monthly amount set, the app asks before the next paid request once the estimate reaches it. It is a warning, not a block.

## Automatically configured paths

`mwn_app.config` sets these under `runtime/` so model libraries and temporary work remain portable:

- `TEMP`, `TMP`
- `HF_HOME`, `HUGGINGFACE_HUB_CACHE`
- `TORCH_HOME`, `XDG_CACHE_HOME`, `PIP_CACHE_DIR`, `CUDA_CACHE_PATH`
- `OLLAMA_MODELS`, `OLLAMA_HOST`, `MWN_OLLAMA_BASE`

Do not set these manually unless diagnosing an installation. User transcripts and projects are stored separately under `outputs/` and `projects/`, and nasheeds under `nasheeds/`.

## Network and local processing

Transcription, captions, rendering and everything about nasheeds run on this computer. These actions use the internet:

| Action | What is sent, and where |
|---|---|
| Setup | Nothing personal; downloads from python.org, GitHub (Ollama), PyPI, Hugging Face (Whisper) and Ollama's model library |
| Transcribe, or create clips for an audio-only project | The video's address, to YouTube. If the speech model is missing, it is downloaded from Hugging Face first |
| Create clips / Find more clips, with a key (unless set to **This PC**) | The talk's transcript, once, to OpenAI. Sometimes one or two short follow-up requests to confirm who an opening "he" is. Talks over 120,000 characters are sent in parts |
| **Prepare post**, **Write post text** | That clip's transcript, the talk title and the clip's lesson, to OpenAI |
| **Prepare post** or **Make cover only**, without your own cover text | That clip's transcript (at most 6,000 characters), to OpenAI |
| **Update** and **Repair** on the Setup tab | Nothing personal; Update downloads the YouTube downloader from PyPI, and Repair runs the installer again |
| **Test** on the Setup tab | The key, to its own service |
| **Publish** | The finished clip and its caption, to Instagram |

Covers and post text are never requested automatically (since 2.9.6). Without a key, or with **Choose clips** set to **This PC**, clips are chosen by the local Ollama model and nothing is sent to OpenAI for that step. If a clip request to OpenAI fails, the local model takes over, unless that backup is turned off under Setup; then the run stops with a message. Video frames are never sent to OpenAI. Token use is logged to `runtime/openai_usage.log`, without any text.
