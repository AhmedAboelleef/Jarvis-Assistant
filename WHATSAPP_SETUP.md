# Official Meta WhatsApp Cloud API Setup Guide for J.A.R.V.I.S.

This guide explains how to connect **J.A.R.V.I.S.** to the **official Meta WhatsApp Cloud API** (Graph API). Unofficial WhatsApp Web automation is **not** used.

> **Important:** Until you supply your real Meta credentials in `.env`, configure an HTTPS webhook endpoint, and verify a live probe, JARVIS explicitly reports the WhatsApp integration as **Not Operational**.

---

## 1. Prerequisites
- A Meta Business portfolio and **Meta for Developers** account (`https://developers.facebook.com`).
- A phone number registered with WhatsApp Business Cloud API (or Meta's sandbox test number during initial testing).
- A public HTTPS URL forwarding to `http://127.0.0.1:8000` (e.g. Cloudflare Tunnel, ngrok, or Caddy/Nginx reverse proxy) so Meta can reach `/api/v1/whatsapp/webhook`.

---

## 2. Create & Configure the Meta App

1. Go to **Meta for Developers → My Apps → Create App**.
2. Choose **Other → Business**, link your Business portfolio, and add the **WhatsApp** product.
3. Open **WhatsApp → API Setup**:
   - Copy **Phone number ID** → `WHATSAPP_PHONE_NUMBER_ID`
   - Copy **WhatsApp Business Account ID** → `WHATSAPP_BUSINESS_ACCOUNT_ID`
4. Generate a **Permanent System User Access Token** (recommended over temporary 24h tokens):
   - Open **Meta Business Settings → Users → System Users** → Create an Admin system user.
   - Assign your WhatsApp App and WhatsApp Business Account with `whatsapp_business_messaging` and `whatsapp_business_management` permissions.
   - Generate the permanent token and copy it into `WHATSAPP_ACCESS_TOKEN` in `.env`.
5. Open **App Settings → Basic**:
   - Reveal and copy **App Secret** → `WHATSAPP_APP_SECRET` (used by JARVIS to validate `X-Hub-Signature-256` HMAC-SHA256 signatures on every webhook event).

---

## 3. Configure `.env`

Add or update the following keys in `f:\Jarvis\.env` (never commit `.env`):

```env
WHATSAPP_ENABLED=true
WHATSAPP_GRAPH_VERSION=v21.0
WHATSAPP_PHONE_NUMBER_ID=your_phone_number_id
WHATSAPP_BUSINESS_ACCOUNT_ID=your_waba_id
WHATSAPP_ACCESS_TOKEN=your_permanent_system_user_token
WHATSAPP_VERIFY_TOKEN=choose_a_long_random_verify_secret
WHATSAPP_APP_SECRET=your_meta_app_secret
WHATSAPP_ALLOWED_NUMBERS=201001234567
WHATSAPP_DEFAULT_TEMPLATE_NAME=jarvis_notification
WHATSAPP_DEFAULT_TEMPLATE_LANGUAGE=en_US
```

- **`WHATSAPP_ALLOWED_NUMBERS`**: Comma-separated E.164 phone numbers **without `+` or spaces** (e.g. `201001234567`). Any inbound webhook from an unapproved phone number is rejected and logged without reaching the AI engine or PC Agent.

---

## 4. Register & Verify the Meta Webhook

1. Start JARVIS locally (`start.bat` or `.\.venv\Scripts\python.exe backend\run.py`).
2. Start your HTTPS tunnel targeting `http://127.0.0.1:8000` (for example: `cloudflared tunnel --url http://127.0.0.1:8000` or `ngrok http 8000`).
3. In Meta App Dashboard → **WhatsApp → Configuration → Webhook → Edit**:
   - **Callback URL**: `https://<your-public-https-domain>/api/v1/whatsapp/webhook`
   - **Verify token**: exact value of `WHATSAPP_VERIFY_TOKEN` in `.env`
4. Click **Verify and save**. Meta sends a `GET` challenge to `/api/v1/whatsapp/webhook`, which JARVIS verifies in constant time.
5. Under **Webhook fields**, subscribe to **`messages`**.

---

## 5. Meta Messaging Policies & Approved Templates

1. **24-Hour Customer Service Window**:
   - Meta permits free-form text replies (`type: "text"`) only within **24 hours** of the user's most recent inbound message (`last_inbound_at`).
   - JARVIS tracks this window per approved contact and rejects free-form proactive sends outside the 24-hour window (`WHATSAPP_OUTSIDE_24H_WINDOW`).
2. **Approved Message Templates (Proactive Reminders / Notifications)**:
   - Outside the 24-hour window, Meta requires a pre-approved **Utility** or **Marketing** template (`type: "template"`).
   - Create an approved template in **WhatsApp Manager → Account tools → Message templates**, e.g. named `jarvis_notification` (`en_US`) with body variables such as `{{1}}` / `{{2}}`.
   - Enable **"Always use approved Meta template"** when scheduling proactive reminders or recurring notifications.
3. **Opt-Out Respect**:
   - Approved contacts can reply `STOP` / `UNSUBSCRIBE` at any time to pause proactive notifications (`opted_in=false`), and `START` / `SUBSCRIBE` to re-enable them.

---

## 6. Remote AI & PC Control Workflow

- Send **"JARVIS, check my computer."** from an approved WhatsApp number → JARVIS queries live `psutil` / `nvidia-smi` telemetry via the PC Agent tools and replies with actual hardware metrics.
- Send **"Open Notepad on my computer."** → JARVIS opens allowlisted Notepad cleanly and reports the result.
- Send a sensitive PC command (e.g., closing an app, deleting/renaming a file, PowerShell diagnostic, or screenshot) → JARVIS queues a confirmation ID and replies `Reply APPROVE <id> to confirm or REJECT <id> to cancel.` Sensitive actions **never** execute until confirmed via WhatsApp reply or the HUD.
- In the **JARVIS HUD → WhatsApp** section, click **Verify Meta Connection** to run a live Graph API probe once credentials are configured.
