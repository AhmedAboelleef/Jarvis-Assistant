# J.A.R.V.I.S.

A production-oriented personal AI assistant operating platform for Windows and Android, built with **FastAPI**, **SQLite + SQLAlchemy**, **APScheduler**, **WebSockets**, and a **React + TypeScript + Vite + Tailwind CSS + Framer Motion** holographic HUD.

> **Status:** Phases 1–12 implemented and verified cleanly on Windows (`45/45` backend pytest tests, `23/23` frontend Vitest tests, strict TypeScript build). External cloud services (LLM APIs, Meta WhatsApp Cloud API, Search APIs, Cloud TTS) remain cleanly disabled until you configure your own credentials in `.env`.

---

## Key Features

- **Cinematic Holographic HUD & Reactive AI Core**
  - Deep-navy/cyan interface inspired by Iron Man's J.A.R.V.I.S., featuring a 6-state animated SVG + Canvas AI Core (`IDLE`, `LISTENING`, `THINKING`, `SPEAKING`, `EXECUTING`, `ERROR`) synchronized with live microphone and TTS audio FFT spectra.
- **Provider-Independent AI Brain**
  - Unified orchestration for **Google Gemini**, **Groq**, **OpenRouter**, and local **Ollama** with SSE token streaming, multi-turn SQLite conversation context, automatic provider fallback, retries, key validation, and token usage analytics.
  - Fluent in **English**, **Modern Standard Arabic**, and **Egyptian Arabic**.
- **Persistent Long-Term Memory**
  - SQLite long-term memory for user preferences, approved facts, project context, and conversation recall with deduplication, `SecretGuard` rejection of keys/passwords, optional local SQLite vector semantic search, and HUD inspection/delete controls.
- **Cinematic Voice Engine (STT + TTS)**
  - Local primary **Kokoro v1.0 ONNX** British voices (`bm_george`, `bm_lewis`, `bf_emma`, `bf_isabella`) with an interactive **Voice Audition Studio**, plus **ElevenLabs**, **Google Cloud TTS**, **Edge TTS**, **OpenAI TTS/Whisper**, **faster-whisper**, **Groq Whisper**, **Piper** fallback, prosody/SSML pacing, and DSP loudness/EQ normalization.
- **Secured Windows PC Agent & System Monitoring**
  - Live hardware telemetry (`psutil` + `nvidia-smi` for CPU, RAM, GPU, disks, network, exposed thermal sensors, running processes).
  - Allowlisted app launcher (`notepad`, `calculator`, `paint`, `vscode`, `chrome`, `edge`, `explorer`, `spotify`), configured games, allowlisted HTTPS websites, `pywin32` window switcher, sandboxed file manager, volume control, predefined PowerShell diagnostics, approved scripts ([scripts/approved/](scripts/approved/)), and authorized desktop screenshots.
  - Protected by loopback/device-token authentication, explicit confirmation gates for sensitive actions, **Emergency STOP**, and immutable SQLite audit logs.
- **Official Meta WhatsApp Cloud API**
  - Signed `GET`/`POST /api/v1/whatsapp/webhook` integration with `X-Hub-Signature-256` HMAC-SHA256 verification, approved E.164 phone allowlist, `.env`-only secret storage, continuous AI + PC Agent tool routing, remote `APPROVE <id>`/`REJECT <id>` confirmations, 24-hour customer service window & approved template policy enforcement, and scheduled reminders/notifications. See [WHATSAPP_SETUP.md](WHATSAPP_SETUP.md).
- **Android Mobile Companion (Installable PWA)**
  - Responsive Android **Progressive Web App** (`manifest.webmanifest`, service worker, mobile bottom thumb dock, Web Notifications, and Capacitor-ready [mobileBridge.ts](frontend/src/platform/mobileBridge.ts)) sharing the exact same FastAPI backend and SQLite database.
  - Enforces HTTPS for remote access, uses single-use SHA-256-hashed pairing codes, and issues revocable permission-scoped `X-Jarvis-Device-Token` credentials. See [MOBILE_PWA_INSTALL.md](MOBILE_PWA_INSTALL.md).
- **Persistent Automation Engine (`APScheduler`)**
  - Backed by SQLite to survive application restarts with IANA time zone support: one-time & recurring reminders, cron daily summaries, Windows startup automations, hardware threshold monitors, natural-language AI scheduling, confirmation gates, and execution history.
- **Web Intelligence**
  - Configurable live web search (**Tavily**, **Brave Search**, **Serper**, or self-hosted **SearXNG**), SSRF-safe webpage extraction & summarization, explicit epistemic separation between **Retrieved Facts (with source links)**, **AI-Generated Reasoning**, and **Unverified Information**, plus strict `WEB_SEARCH_UNAVAILABLE` reporting when unconfigured.

---

## Project Structure

```text
├── .env.example                 # Safe environment variable template (copy to .env)
├── .gitignore                   # Blocks .env, DBs, logs, certs, venvs, node_modules, models
├── start.bat                    # Windows Command Prompt launcher
├── start.ps1                    # Windows PowerShell launcher
├── requirements.txt             # Python backend dependencies
├── package.json                 # Root npm workspace scripts
├── INSTALLATION_AND_QA_GUIDE.md # Complete Windows setup, checklist & troubleshooting guide
├── WHATSAPP_SETUP.md            # Official Meta WhatsApp Cloud API setup guide
├── MOBILE_PWA_INSTALL.md        # Android PWA installation, HTTPS & pairing guide
├── PROJECT_STATUS.md            # Phase-by-phase completion log
├── TODO.md                      # Remaining optional configuration & roadmap
├── scripts/
│   └── approved/                # Explicitly approved automation scripts
├── backend/
│   ├── pytest.ini
│   ├── run.py                   # Uvicorn server entrypoint configured from .env
│   ├── app/
│   │   ├── main.py              # FastAPI app factory, lifespan, APScheduler & CORS
│   │   ├── api/                 # REST & WebSocket routers (health, system, ai, memory, voice, pc, whatsapp, mobile, automation, web)
│   │   ├── ai/                  # Provider adapters, personality, streaming & ToolRegistry
│   │   ├── automation/          # APScheduler engine & natural-language task parser
│   │   ├── core/                # Pydantic Settings, logging & structured error handling
│   │   ├── db/                  # SQLAlchemy ORM models & SQLite session factory
│   │   ├── memory/              # Persistent long-term memory & local vector search
│   │   ├── mobile/              # Pairing codes, device auth & HTTPS guard
│   │   ├── pc_agent/            # Telemetry, allowlisted apps/files/automation & safety guard
│   │   ├── services/            # ConnectionManager & system event service
│   │   ├── voice/               # STT, TTS, DSP audio pipeline & prosody
│   │   ├── web_intelligence/    # Search providers, SSRF-safe extractor & research service
│   │   └── whatsapp/            # Meta Cloud API client, webhook security & scheduler
│   └── tests/                   # Comprehensive pytest suite (45 tests)
└── frontend/
    ├── index.html
    ├── package.json
    ├── vite.config.ts
    ├── public/                  # PWA manifest.webmanifest, sw.js & HUD SVG icons
    └── src/
        ├── App.tsx
        ├── components/          # HUD shell, JarvisCore, MetricGauge & 11 feature sections
        ├── hooks/               # useClock, useVoiceEngine, useWebSocket
        ├── platform/            # Capacitor-compatible storage & notifications bridge
        ├── services/            # apiClient & wsClient
        ├── types/               # Shared TypeScript API & HUD contracts
        └── __tests__/           # Vitest + React Testing Library suite (23 tests)
```

---

## Quick Start (Windows 10/11)

### Prerequisites
- **Python 3.11+** (tested on Python 3.15.0)
- **Node.js 20+** and **npm 10+** (tested on Node v24 / npm 11)

### Installation

1. **Create your local `.env` from the template** (never commit `.env`):
   ```cmd
   copy .env.example .env
   ```
2. **Create a Python virtual environment and install backend dependencies**:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
3. **Install Node.js dependencies**:
   ```powershell
   npm.cmd install
   ```

### Running JARVIS

Use the one-click Windows launcher:
```cmd
start.bat
```
Or launch in PowerShell:
```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```
Or manually in two terminals:
- **Backend**: `.\.venv\Scripts\python.exe backend\run.py`
- **Frontend**: `npm.cmd --workspace=frontend run dev`

Open **http://127.0.0.1:5173** in Chrome or Edge. Detailed setup checklists for Gemini, Groq, OpenRouter, Ollama, Voice services, Meta WhatsApp Cloud API, Search providers, and Android HTTPS access are documented in [INSTALLATION_AND_QA_GUIDE.md](INSTALLATION_AND_QA_GUIDE.md).

---

## Configuration & Security Notes

- **Zero Secrets in Source Control**: `.gitignore` excludes `.env`, `.env.*` (except `.env.example`), `*.db` / `*.sqlite*`, `data/`, `logs/`, `models/`, virtual environments (`.venv/`, `node_modules/`), and private keys/certificates (`*.pem`, `*.key`, `*.pfx`, `*.p12`, `*.crt`).
- **PC Control Security**: PC Agent endpoints refuse unauthenticated requests (`401`/`403`), never run arbitrary AI-generated shell strings, require explicit confirmation before sensitive actions (closing apps, deleting/renaming files, predefined PowerShell, scripts, screenshots), support instant **Emergency STOP**, and log every action immutably.
- **Remote Android Security**: Remote pairing and PC endpoints require HTTPS (`MOBILE_REQUIRE_HTTPS_REMOTE=true`) and hashed, revocable `X-Jarvis-Device-Token` credentials.
- **Webhook Security**: Meta WhatsApp webhooks require `WHATSAPP_APP_SECRET` (`X-Hub-Signature-256`) HMAC validation and restrict execution to normalized E.164 phone numbers in the approved allowlist.
- **Memory & Web Hygiene**: `SecretGuard` rejects storing API keys/passwords/tokens in long-term memory, and Web Intelligence blocks SSRF access to localhost/RFC1918/metadata IPs.

---

## Verification & Testing

### Backend (`pytest`)
```powershell
.\.venv\Scripts\python.exe -m pytest backend -c backend\pytest.ini
```

### Frontend (`vitest`, strict `tsc`, production `vite build`)
```powershell
npm.cmd test
npm.cmd run typecheck
npm.cmd run build
```
