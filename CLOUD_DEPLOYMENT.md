# JARVIS Cloud Deployment Guide

This guide describes how to deploy JARVIS in the cloud using:

- **Database**: [Neon](https://neon.tech/) managed PostgreSQL
- **Backend**: [Render](https://render.com/) Python/FastAPI Web Service
- **Frontend**: [Cloudflare Pages](https://pages.cloudflare.com/) static React/Vite build

Meanwhile, the **local Windows installation** (`start.bat`, SQLite, local Windows PC Agent, and local Kokoro TTS) continues to work identically without changes.

---

## Architecture Overview

| Component | Cloud Service | Local Windows Equivalent |
| --- | --- | --- |
| Frontend UI & Mobile PWA | Cloudflare Pages (`frontend/dist`) | Vite dev server (`127.0.0.1:5173`) |
| Backend API & WebSocket | Render (`requirements-cloud.txt`) | FastAPI/Uvicorn (`127.0.0.1:8000`) |
| Primary DB + Memory Vectors | Neon PostgreSQL (`DATABASE_URL`) | SQLite (`data/jarvis.db` + `data/jarvis_vectors.db`) |
| Speech Recognition & TTS | Groq Whisper / OpenAI / Edge TTS / ElevenLabs / Google TTS | Local `faster-whisper` + Kokoro ONNX + Edge TTS |
| Windows PC Control Agent | **Disabled (`503 PC_AGENT_LOCAL_ONLY`)** | Full allowlisted Windows PC control |

---

## 1. Set Up Neon PostgreSQL

1. Create a Neon project and database (for example, `jarvis`).
2. Copy the **pooled** or **direct** connection string from the Neon dashboard:
   ```text
   postgresql://USER:PASSWORD@ep-xxxx.region.aws.neon.tech/jarvis?sslmode=require
   ```
3. You can paste either `postgres://...` or `postgresql://...` into `DATABASE_URL`. JARVIS automatically normalizes both prefixes to `postgresql+psycopg://...` and enables SQLAlchemy `pool_pre_ping=True` and `pool_recycle=300` for serverless connection pooling.
4. **Vector & Scheduler Persistence**: When `DATABASE_URL` points to PostgreSQL (or `DEPLOYMENT_MODE=cloud`), JARVIS automatically uses `DatabaseVectorStore` (storing embeddings in the `memory_vectors` PostgreSQL table instead of ephemeral local disk) and coordinates background loops via `scheduler_leases`.
5. Tables are created automatically on backend startup via `init_db()`.

---

## 2. Deploy Backend to Render

JARVIS includes [`render.yaml`](render.yaml) and [`requirements-cloud.txt`](requirements-cloud.txt) (which omits Windows-only `pywin32` / `pyautogui` and heavy local model weights).

### Option A — Blueprint Deploy (`render.yaml`)
1. Connect your repository in the Render dashboard and select **New + → Blueprint**.
2. Render picks up [`render.yaml`](render.yaml):
   - **Build Command**: `pip install --upgrade pip && pip install -r requirements-cloud.txt`
   - **Start Command**: `uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port $PORT`
   - **Health Check Path**: `/health`
3. Fill in all prompted secret environment variables (see [`render.yaml`](render.yaml) and [`.env.production.example`](.env.production.example)):
   - `DATABASE_URL`: your Neon connection string (`?sslmode=require`)
   - `CORS_ORIGINS`: exact Cloudflare Pages URL(s), e.g. `https://jarvis-app.pages.dev` (do **not** use `*`; wildcard origins with credentials are rejected in production)
   - `MOBILE_PUBLIC_BASE_URL`: your Render HTTPS URL, e.g. `https://jarvis-backend.onrender.com`
   - `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, etc.
   - Optional WhatsApp Cloud API credentials & Web Search API keys (`TAVILY_API_KEY`, `BRAVE_SEARCH_API_KEY`, `SERPER_API_KEY`)

### Multi-Worker / Instance Notes
- Set `ENABLE_BACKGROUND_WORKERS=true` on a single primary web service (or `false` on extra horizontal replicas).
- Even if multiple processes run with workers enabled, `SchedulerLease` (`scheduler_leases` table) grants exclusive execution leases for APScheduler (`automation_scheduler`) and the WhatsApp scheduler loop (`whatsapp_scheduler`) so reminders do not fire twice.

---

## 3. Deploy Frontend to Cloudflare Pages

1. In Cloudflare Dashboard → **Workers & Pages → Create → Pages → Connect to Git**.
2. Configure the build:
   - **Root directory**: `frontend`
   - **Build command**: `npm ci && npm run build`
   - **Build output directory**: `dist`
3. Add **Environment variables** (for Production & Preview as needed):
   - `VITE_API_BASE_URL` = `https://your-jarvis-backend.onrender.com` (no trailing slash)
   - `VITE_WS_URL` = optional (`wss://your-jarvis-backend.onrender.com/ws`); if omitted, the frontend automatically derives `wss://<backend-host>/ws` from `VITE_API_BASE_URL`.
4. Ensure your Cloudflare Pages domain (`https://<project>.pages.dev` and any custom domain) is listed in Render's `CORS_ORIGINS` env var.

---

## 4. Security & Feature Behavior in Cloud Mode

When `DEPLOYMENT_MODE=cloud` (or `RENDER=true` / `APP_ENV=production`):

- **Server Binding & Debug**: `backend/run.py` binds to `0.0.0.0` using hosting `PORT` and forces `DEBUG=false`.
- **Logging**: Default file logging (`logs/jarvis.log`) is disabled in cloud mode unless `LOG_FILE` is explicitly overridden, keeping output clean on Render stdout/stderr without relying on ephemeral disk.
- **CORS Validation**: Exact `http://` or `https://` origins are enforced; `*` wildcard is blocked when credentials are enabled.
- **Windows PC Control Protection**: All PC-control endpoints (`/api/v1/pc/*` mutation/control routes) and `PCAgentService` control methods return `503 PC_AGENT_LOCAL_ONLY`. Cloud instances cannot launch apps, manipulate files, run PowerShell/scripts, or capture screenshots.
- **PC-Dependent Automation**: Creating or starting `pc_automation` / `pc_*` automation actions is disabled in cloud mode; reminders, daily summaries, and WhatsApp notifications remain active.
- **Mobile Companion Pairing**: Remote device pairing continues to enforce HTTPS (`MOBILE_REQUIRE_HTTPS_REMOTE=true` with `X-Forwarded-Proto: https` support behind Render TLS) and SHA-256 hashed device tokens (`X-Jarvis-Device-Token`).
- **Voice in Cloud Mode**: Startup never attempts to load or download local Kokoro ONNX or `faster-whisper` weights. Initial cloud voice settings automatically prefer cloud-compatible engines (`groq_whisper` / `openai_whisper` / `browser_speech` for STT and `edge_tts` for TTS, plus optional `ELEVENLABS_API_KEY` or `GOOGLE_TTS_API_KEY`).

---

## 5. Preserving Local Windows Mode

Your local Windows workflow remains completely intact:

- Keep your local `.env` with `DATABASE_URL=sqlite:///./data/jarvis.db` and `DEPLOYMENT_MODE=local` (or `APP_ENV=development`).
- Launch with `start.bat` or `powershell -ExecutionPolicy Bypass -File start.ps1`.
- Local SQLite, `data/jarvis_vectors.db`, Kokoro ONNX (`bm_george`, `bm_lewis`, etc.), `faster-whisper`, and full Windows PC Agent control remain enabled locally.
