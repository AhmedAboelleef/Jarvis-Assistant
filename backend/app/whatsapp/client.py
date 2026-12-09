"""Official Meta WhatsApp Cloud API HTTP client (Graph API v21.0+)."""

from __future__ import annotations

from typing import Any, Optional

import httpx

from app.core.config import Settings
from app.core.exceptions import JarvisError


class MetaWhatsAppClient:
    """Thin async client for Meta's official Graph API WhatsApp Cloud endpoints."""

    def __init__(
        self,
        settings: Settings,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self._settings = settings
        self._transport = transport

    def credential_flags(self) -> dict[str, bool]:
        """Return safe boolean credential readiness flags without exposing secrets."""
        return {
            "enabled": bool(self._settings.whatsapp_enabled),
            "access_token_configured": bool(self._settings.whatsapp_access_token.strip()),
            "phone_number_id_configured": bool(self._settings.whatsapp_phone_number_id.strip()),
            "verify_token_configured": bool(self._settings.whatsapp_verify_token.strip()),
            "app_secret_configured": bool(self._settings.whatsapp_app_secret.strip()),
            "business_account_id_configured": bool(
                self._settings.whatsapp_business_account_id.strip()
            ),
        }

    def is_send_configured(self) -> bool:
        return bool(
            self._settings.whatsapp_enabled
            and self._settings.whatsapp_access_token.strip()
            and self._settings.whatsapp_phone_number_id.strip()
        )

    def _require_send_credentials(self) -> tuple[str, str, str]:
        if not self._settings.whatsapp_enabled:
            raise JarvisError(
                "WhatsApp Cloud API bridge is disabled (WHATSAPP_ENABLED=false).",
                status_code=503,
                error_code="WHATSAPP_DISABLED",
            )
        token = self._settings.whatsapp_access_token.strip()
        phone_id = self._settings.whatsapp_phone_number_id.strip()
        version = self._settings.whatsapp_graph_version.strip() or "v21.0"
        missing: list[str] = []
        if not token:
            missing.append("WHATSAPP_ACCESS_TOKEN")
        if not phone_id:
            missing.append("WHATSAPP_PHONE_NUMBER_ID")
        if missing:
            raise JarvisError(
                f"Official WhatsApp Cloud API credentials missing: {', '.join(missing)}.",
                status_code=503,
                error_code="WHATSAPP_NOT_CONFIGURED",
                details={"required_env_vars": missing},
            )
        return version, phone_id, token

    def _build_client(self, version: str, token: str) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {
            "base_url": f"https://graph.facebook.com/{version}",
            "headers": {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            "timeout": 15.0,
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)

    async def send_text_message(
        self,
        *,
        to_wa_id: str,
        body: str,
        preview_url: bool = False,
    ) -> dict[str, Any]:
        """Send a free-form WhatsApp text message (requires active 24h customer service window)."""
        version, phone_id, token = self._require_send_credentials()
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_wa_id,
            "type": "text",
            "text": {
                "preview_url": preview_url,
                "body": body[:4096],
            },
        }
        return await self._post_messages(version, phone_id, token, payload)

    async def send_template_message(
        self,
        *,
        to_wa_id: str,
        template_name: str,
        language_code: str = "en_US",
        body_params: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Send a pre-approved Meta WhatsApp template message (valid outside 24h window)."""
        version, phone_id, token = self._require_send_credentials()
        template_obj: dict[str, Any] = {
            "name": template_name.strip(),
            "language": {"code": language_code.strip() or "en_US"},
        }
        if body_params:
            template_obj["components"] = [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": str(val)[:1024]}
                        for val in body_params
                    ],
                }
            ]
        payload = {
            "messaging_product": "whatsapp",
            "to": to_wa_id,
            "type": "template",
            "template": template_obj,
        }
        return await self._post_messages(version, phone_id, token, payload)

    async def mark_message_read(self, message_id: str) -> None:
        """Mark an inbound Meta message as read (best-effort)."""
        if not self.is_send_configured() or not message_id:
            return
        version, phone_id, token = self._require_send_credentials()
        payload = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": message_id,
        }
        try:
            async with self._build_client(version, token) as client:
                await client.post(f"/{phone_id}/messages", json=payload)
        except Exception:
            return

    async def verify_connection(self) -> dict[str, Any]:
        """Probe Meta Graph API phone number endpoint to verify live credentials."""
        version, phone_id, token = self._require_send_credentials()
        try:
            async with self._build_client(version, token) as client:
                resp = await client.get(
                    f"/{phone_id}",
                    params={"fields": "id,display_phone_number,verified_name,quality_rating"},
                )
        except httpx.HTTPError as exc:
            raise JarvisError(
                f"Unable to reach Meta Graph API: {exc}",
                status_code=502,
                error_code="WHATSAPP_UPSTREAM_UNREACHABLE",
            ) from exc

        if resp.status_code >= 400:
            detail = _extract_graph_error(resp)
            raise JarvisError(
                f"Meta Graph API rejected credentials ({resp.status_code}): {detail}",
                status_code=502,
                error_code="WHATSAPP_AUTH_FAILED",
            )

        data = resp.json()
        return {
            "connected": True,
            "graph_version": version,
            "phone_number_id": phone_id,
            "display_phone_number": data.get("display_phone_number"),
            "verified_name": data.get("verified_name"),
            "quality_rating": data.get("quality_rating"),
        }

    async def _post_messages(
        self,
        version: str,
        phone_id: str,
        token: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            async with self._build_client(version, token) as client:
                resp = await client.post(f"/{phone_id}/messages", json=payload)
        except httpx.HTTPError as exc:
            raise JarvisError(
                f"Network error sending WhatsApp Cloud API request: {exc}",
                status_code=502,
                error_code="WHATSAPP_UPSTREAM_UNREACHABLE",
            ) from exc

        if resp.status_code >= 400:
            detail = _extract_graph_error(resp)
            raise JarvisError(
                f"Meta WhatsApp API error ({resp.status_code}): {detail}",
                status_code=502,
                error_code="WHATSAPP_API_ERROR",
            )

        body = resp.json()
        messages = body.get("messages") or []
        wa_message_id = messages[0].get("id") if messages else None
        return {"wa_message_id": wa_message_id, "raw": body}


def _extract_graph_error(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error") or {}
        msg = err.get("message")
        code = err.get("code")
        if msg:
            return f"[{code}] {msg}" if code is not None else str(msg)
    except Exception:
        pass
    return resp.text[:300] or f"HTTP {resp.status_code}"
