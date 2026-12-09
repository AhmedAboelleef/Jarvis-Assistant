# Installing J.A.R.V.I.S. on Android (PWA + HTTPS + Capacitor Guide)

J.A.R.V.I.S. runs as a responsive **Progressive Web App (PWA)** backed by the exact same FastAPI server and SQLite database as your desktop HUD, and uses a platform abstraction layer ([mobileBridge.ts](frontend/src/platform/mobileBridge.ts)) ready for future **Capacitor** Android native packaging.

---

## 1. Remote HTTPS Requirement

Browsers on Android **require HTTPS** for PWA installation, Service Workers, Web Notifications, Microphone voice input, and secure remote communication. The J.A.R.V.I.S. backend also enforces `MOBILE_REQUIRE_HTTPS_REMOTE=true` by rejecting unencrypted non-loopback requests.

Recommended ways to expose J.A.R.V.I.S. over HTTPS to your Android phone:
1. **Tailscale Serve / Tailscale Funnel** (private encrypted WireGuard mesh with automatic TLS certs).
2. **Cloudflare Tunnel** (`cloudflared tunnel --url http://127.0.0.1:5173` or fronting Nginx/Caddy with `/api` + `/ws` routed to `127.0.0.1:8000`).
3. **Caddy / Nginx Reverse Proxy** with TLS forwarding both `/api/*`, `/ws`, and the built frontend (`dist/`). Ensure the proxy sets `X-Forwarded-Proto: https` and forwards WebSocket `Upgrade` headers on `/ws`.

Optional `.env` setting on Windows:
```env
MOBILE_REQUIRE_HTTPS_REMOTE=true
MOBILE_PAIRING_TTL_SECONDS=300
MOBILE_PUBLIC_BASE_URL=https://jarvis.yourdomain.com
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,https://jarvis.yourdomain.com
```

---

## 2. How to Install the PWA on Android

1. Open **Google Chrome for Android** and navigate to your HTTPS J.A.R.V.I.S. URL (`https://jarvis.yourdomain.com`).
2. Tap the **Install PWA** button in the **Mobile Companion** module (if shown), **or** tap Chrome's **⋮ menu → Add to Home screen → Install**.
3. Launch **J.A.R.V.I.S.** directly from your Android home screen in standalone fullscreen HUD mode.

---

## 3. Secure Device Pairing & Authorization

Never expose PC-control endpoints without device pairing:

1. On your Windows desktop HUD (`http://127.0.0.1:5173`), open **Mobile Companion (09)**.
2. Choose permissions (`Monitor PC`, `Control PC`) and click **Generate One-Time Pairing Code** (valid for 5 minutes, single-use, stored SHA-256 hashed).
3. On your Android PWA, open **Pair** in the bottom dock (or **Mobile Companion** in the drawer), enter the code (e.g. `ABCD-1234`), and tap **Authorize This Device**.
4. Your Android device receives a revocable `X-Jarvis-Device-Token` (`jmob_...`) stored in the device bridge. You can downgrade to Read-Only monitoring, revoke, or delete any device at any time from the desktop host.

---

## 4. Capacitor Android Readiness

All browser storage, runtime server base URL resolution (`resolveApiBaseUrl()`, `resolveWsUrl()`), and notification hooks live cleanly in [frontend/src/platform/mobileBridge.ts](frontend/src/platform/mobileBridge.ts). When wrapping `frontend/dist` with Capacitor in the future:
- Set the host HTTPS URL via **Remote HTTPS Backend URL** in Mobile Companion.
- Swap `localStorage` / Web Notifications cleanly with `@capacitor/preferences` / `@capacitor/local-notifications` inside `mobileBridge.ts` with zero backend API changes.
