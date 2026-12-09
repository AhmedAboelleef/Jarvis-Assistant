# J.A.R.V.I.S. — Final Windows Installation, Configuration & QA Guide

This document provides the complete Windows setup instructions, credential configuration checklist, Android PWA usage guide, WhatsApp Cloud API guide, and troubleshooting steps across Phases 1–12.

---

## 1. Windows Prerequisites & Installation

### Requirements
- **Windows 10 / 11** (64-bit)
- **Python 3.11+** (tested on **Python 3.15.0**)
- **Node.js 20+** and **npm 10+** (tested on **Node v24 / npm 11**)
- Optional for local GPU telemetry: NVIDIA drivers with `nvidia-smi` on `PATH`
- Optional for local Kokoro TTS: Python environment (`.venv-kokoro` or `KOKORO_PYTHON_EXECUTABLE`) with `kokoro-onnx`, `onnxruntime`, and downloaded `kokoro-v1.0.onnx` + `voices-v1.0.bin`
- Optional for local STT: `faster-whisper` or `whisper-cli.exe` (`WHISPER_CLI_PATH`)
- Optional for local LLM: **Ollama** (`http://127.0.0.1:11434`)

### Setup Steps
1. **Clone / open project root**: `f:\Jarvis`
2. **Create `.env` from template**:
   ```cmd
   copy .env.example .env
   ```
3. **Create Python virtual environment & install backend packages**:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
4. **Install frontend dependencies**:
   ```powershell
   npm.cmd install
   ```

---

## 2. How to Start J.A.R.V.I.S.

### Option A — One-Click Windows Batch Launcher
Double-click `start.bat` or run:
```cmd
start.bat
```

### Option B — Windows PowerShell Launcher
```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

### Option C — Manual Terminals
- **Terminal 1 (FastAPI Backend)**:
  ```powershell
  .\.venv\Scripts\python.exe backend\run.py
  ```
- **Terminal 2 (React/Vite Frontend)**:
  ```powershell
  npm.cmd --workspace=frontend run dev
  ```

Open **http://127.0.0.1:5173** in Chrome/Edge. Backend health probe: **http://127.0.0.1:8000/api/v1/health**.

---

## 3. Configuration Checklist (Keep Secrets Strictly in `.env`)

### Google Gemini API
- [ ] Set `AI_DEFAULT_PROVIDER=gemini` (or include `gemini` in `AI_FALLBACK_PROVIDERS`)
- [ ] Set `GEMINI_API_KEY=<your_google_ai_studio_key>`
- [ ] Verify default model `GEMINI_DEFAULT_MODEL=gemini-2.5-flash`
- [ ] Click **Validate** inside HUD **Settings (11)**

### Groq API (LLM + Whisper STT)
- [ ] Set `GROQ_API_KEY=<your_groq_api_key>`
- [ ] Set `GROQ_DEFAULT_MODEL=llama-3.3-70b-versatile`
- [ ] For cloud speech recognition, set `VOICE_DEFAULT_STT_ENGINE=groq_whisper` (`GROQ_WHISPER_MODEL=whisper-large-v3-turbo`)

### OpenRouter API
- [ ] Set `OPENROUTER_API_KEY=<your_openrouter_key>`
- [ ] Set `OPENROUTER_DEFAULT_MODEL=meta-llama/llama-3.3-70b-instruct`

### Ollama (Local LLM — No API Key Required)
- [ ] Install and launch Ollama (`ollama serve`)
- [ ] Pull your model (e.g. `ollama pull llama3.2`)
- [ ] Set `OLLAMA_BASE_URL=http://127.0.0.1:11434` and `OLLAMA_DEFAULT_MODEL=llama3.2`

### Official Meta WhatsApp Cloud API (See also [WHATSAPP_SETUP.md](WHATSAPP_SETUP.md))
- [ ] Create Meta Business App + enable **WhatsApp** product
- [ ] Set `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_ACCOUNT_ID`, `WHATSAPP_ACCESS_TOKEN` (permanent System User token)
- [ ] Set `WHATSAPP_APP_SECRET` (App Basic Settings → HMAC webhook validation) & `WHATSAPP_VERIFY_TOKEN`
- [ ] Set `WHATSAPP_ALLOWED_NUMBERS` (E.164 digits without `+`, e.g. `201001234567`)
- [ ] Expose backend via HTTPS and subscribe `https://<your-domain>/api/v1/whatsapp/webhook` to `messages`
- [ ] Approve a Meta Message Template (e.g. `jarvis_notification`) for outside-24h notifications
- [ ] Click **Verify Meta Connection** in **WhatsApp (05)**

### Voice Services
- [ ] **Primary Local Cinematic TTS**: Place `kokoro-v1.0.onnx` & `voices-v1.0.bin` in `models/kokoro/`, set `KOKORO_PYTHON_EXECUTABLE` if using a dedicated `.venv-kokoro`, test `bm_george` / `bm_lewis` / `bf_emma` / `bf_isabella` in **Voice Settings (06)**
- [ ] **Optional Cloud TTS / STT**: Set `ELEVENLABS_API_KEY`, `GOOGLE_TTS_API_KEY`, or `OPENAI_API_KEY`
- [ ] **Optional Arabic / Offline Fallback**: Edge TTS works when internet is available; Piper fallback requires `PIPER_EXECUTABLE` + `PIPER_VOICE_MODEL` + `PIPER_ARABIC_MODEL`

### Web Intelligence (Search Providers)
- [ ] Choose `WEB_SEARCH_PROVIDER` (`tavily`, `brave`, `serper`, or `searxng`)
- [ ] Supply `TAVILY_API_KEY`, `BRAVE_SEARCH_API_KEY`, `SERPER_API_KEY`, or self-hosted `SEARXNG_BASE_URL`

### Secure Remote Access & Android PWA (See also [MOBILE_PWA_INSTALL.md](MOBILE_PWA_INSTALL.md))
- [ ] Keep `MOBILE_REQUIRE_HTTPS_REMOTE=true`
- [ ] Expose JARVIS behind HTTPS TLS (Tailscale Serve, Cloudflare Tunnel, or Caddy/Nginx reverse proxy)
- [ ] Add your HTTPS origin to `CORS_ORIGINS` and `MOBILE_PUBLIC_BASE_URL` in `.env`
- [ ] Open the HTTPS URL on Chrome for Android → **Install App**
- [ ] Generate an 8-char one-time pairing code on desktop (**Mobile Companion → Generate One-Time Pairing Code**) and authorize on Android

---

## 4. Troubleshooting Common Issues

| Symptom | Cause | Resolution |
|---|---|---|
| `npm.ps1 cannot be loaded because running scripts is disabled` | Windows PowerShell execution policy | Use `npm.cmd` instead of `npm`, or use `start.bat` |
| `AI_PROVIDER_UNAVAILABLE` in Chat | No LLM key configured or Ollama daemon stopped | Add Gemini/Groq/OpenRouter key in `.env` or start `ollama serve` |
| `WEB_SEARCH_UNAVAILABLE` in Web Intelligence | No search provider key/URL set | Add `TAVILY_API_KEY`, `BRAVE_SEARCH_API_KEY`, `SERPER_API_KEY`, or `SEARXNG_BASE_URL` |
| `WHATSAPP_OUTSIDE_24H_WINDOW` error | Recipient hasn't messaged within 24 hours | Send an approved Meta template via **Approved Template** mode |
| `PC_EMERGENCY_STOPPED` (`HTTP 423`) | Emergency STOP is armed | Inspect logs in **Automation (07)** and click **Resume Agent** |
| `MOBILE_HTTPS_REQUIRED` (`HTTP 403`) | Remote Android request sent over plain HTTP | Access JARVIS over HTTPS (`https://...` with `X-Forwarded-Proto: https`) |
| `CPU temperature` shows unavailable | Windows WMI/drivers don't expose CPU thermal zone to `psutil` | Expected on systems without OS thermal driver exposure; GPU/CPU%/RAM%/Disk% still operate live |
| Kokoro local TTS unavailable | `.onnx`/`.bin` model weights or `kokoro-onnx` runtime missing | Download Kokoro v1.0 files to `models/kokoro/` or switch engine in Voice Settings |
