# JARVIS — TODO & Roadmap

## Completed Phases
- [x] **Phase 1 — Foundation**: FastAPI backend, SQLite/SQLAlchemy, WebSocket, React/Vite UI, Windows scripts, and tests
- [x] **Phase 2 — Cinematic JARVIS Interface**: Holographic HUD shell, animated SVG+Canvas AI Core, 6 UI states, and responsive sections
- [x] **Phase 3 — AI Brain**: Provider-independent AI layer (Gemini, Groq, OpenRouter, Ollama), SSE streaming, fallback, validation, tools, and token tracking
- [x] **Phase 4 — JARVIS Memory System**: Persistent SQLite memory, deduplication, SecretGuard, local vector semantic search, AI context retrieval, and Memory HUD
- [x] **Phase 5 — JARVIS Cinematic Voice Rebuild**: Kokoro v1.0 ONNX local British TTS, ElevenLabs/Google Cloud/Edge/OpenAI/Piper, prosody/SSML, DSP normalization & EQ, and Voice Audition Studio
- [x] **Phase 6 — Reactive JARVIS AI Core**: Real mic & TTS FFT spectrum visualizer, 6 distinct state machines, multi-ring HUD indicators, glowing particles, and CPU/GPU optimizations
- [x] **Phase 7 — Windows PC Agent**: Live `psutil`/`nvidia-smi` telemetry, allowlisted apps/websites/games/window switcher, sandboxed files, volume/predefined PowerShell/approved scripts/screenshots, confirmation gate, Emergency STOP, local token auth, audit logging & AI tool calling
- [x] **Phase 8 — Official WhatsApp Integration**: Official Meta WhatsApp Cloud API webhook verification & HMAC signature validation, approved E.164 phone allowlist, `.env`-only secret isolation, persistent AI conversation context + PC Agent remote commands & confirmation flow, 24h window & Meta template policy enforcement, reminder/notification scheduler, WhatsApp HUD, and setup guide (`WHATSAPP_SETUP.md`)
- [x] **Phase 9 — Mobile Companion**: Responsive Android PWA (`manifest.webmanifest`, `sw.js`), single-use pairing codes, HTTPS transport guard, revocable scoped device tokens (`can_monitor_pc` / `can_control_pc`), mobile bottom dock, Web Notifications, Capacitor-ready `mobileBridge.ts`, and [MOBILE_PWA_INSTALL.md](MOBILE_PWA_INSTALL.md)
- [x] **Phase 10 — Automation Engine**: Persistent APScheduler scheduler backed by SQLite, one-time/recurring reminders, daily summaries, Windows startup automation, hardware threshold alerts, timezone support, AI/natural-language task parser, sensitive confirmation gate, execution history, and Automation HUD
- [x] **Phase 11 — Web Intelligence**: Configurable search providers (Tavily, Brave, Serper, SearXNG), SSRF-safe webpage summarization, fact vs reasoning vs unverified grounding, AI conversation tools, and Web Intelligence Search Results HUD

## Remaining Operator Configuration (Optional External Services)
- [ ] Configure at least one Web Search provider key/URL in `.env` (`TAVILY_API_KEY`, `BRAVE_SEARCH_API_KEY`, `SERPER_API_KEY`, or `SEARXNG_BASE_URL`) to enable live internet search
- [ ] Supply live Meta WhatsApp Cloud API credentials in `.env` and configure HTTPS webhook URL (see [WHATSAPP_SETUP.md](WHATSAPP_SETUP.md))
- [ ] Configure an HTTPS tunnel or reverse proxy with TLS and install the Android PWA on your mobile device (see [MOBILE_PWA_INSTALL.md](MOBILE_PWA_INSTALL.md))
