"""Official Meta WhatsApp Cloud API service: webhooks, AI routing, PC commands, policy & scheduler."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
import json
import logging
import re
from typing import TYPE_CHECKING, Any, Callable, Optional

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.services.leader_lock import (
    release_lease,
    resolve_holder_id,
    try_acquire_or_renew_lease,
    verify_active_lease_owner,
)
from app.core.exceptions import JarvisError
from app.db.models import WhatsAppContact, WhatsAppMessageLog, WhatsAppScheduledItem
from app.services.system_service import record_system_event
from app.whatsapp.client import MetaWhatsAppClient
from app.whatsapp.security import (
    ensure_utc,
    env_allowed_numbers,
    is_number_approved,
    is_within_24h_window,
    normalize_phone_number,
)

if TYPE_CHECKING:
    from app.ai.service import AIService
    from app.pc_agent.service import PCAgentService

logger = logging.getLogger("jarvis.whatsapp.service")

CONFIRM_CMD_PATTERN = re.compile(
    r"^(approve|confirm|reject|cancel)\s+([a-zA-Z0-9_-]{6,64})$",
    re.IGNORECASE,
)
_dispatch_fencing_check: ContextVar[Optional[Callable[[], bool]]] = ContextVar(
    "_whatsapp_dispatch_fencing_check",
    default=None,
)


def _assert_active_scheduled_send() -> None:
    """Prevent scheduled dispatch coroutines from sending outbound WhatsApp after lease loss."""
    fencing_fn = _dispatch_fencing_check.get()
    if fencing_fn is not None and not fencing_fn():
        raise JarvisError(
            "Outbound scheduled WhatsApp send aborted: scheduler lease ownership lost.",
            status_code=409,
            error_code="WHATSAPP_LEASE_LOST",
        )


class WhatsAppService:
    """Orchestrates Meta WhatsApp Cloud API messaging, allowlist, 24h template policy, and scheduling."""

    def __init__(
        self,
        settings: Settings,
        *,
        ai_service: Optional["AIService"] = None,
        pc_agent_service: Optional["PCAgentService"] = None,
        client: Optional[MetaWhatsAppClient] = None,
    ) -> None:
        self._settings = settings
        self._ai_service = ai_service
        self._pc_agent_service = pc_agent_service
        self.client = client or MetaWhatsAppClient(settings)
        self._holder_id = resolve_holder_id(settings, "whatsapp")
        self._is_leader = False
        self._inflight_dispatch_tasks: set[asyncio.Task[Any]] = set()

    @property
    def is_leader(self) -> bool:
        """Return True when this instance currently holds the WhatsApp scheduler lease."""
        return self._is_leader

    def bind_dependencies(
        self,
        *,
        ai_service: Optional["AIService"] = None,
        pc_agent_service: Optional["PCAgentService"] = None,
    ) -> None:
        """Bind runtime AI and PC Agent services after construction."""
        if ai_service is not None:
            self._ai_service = ai_service
        if pc_agent_service is not None:
            self._pc_agent_service = pc_agent_service

    def sync_env_contacts(self, db: Session) -> None:
        """Seed approved contacts from WHATSAPP_ALLOWED_NUMBERS into SQLite without removing user additions."""
        for wa_id in env_allowed_numbers(self._settings):
            existing = db.query(WhatsAppContact).filter(WhatsAppContact.wa_id == wa_id).first()
            if existing is None:
                db.add(
                    WhatsAppContact(
                        wa_id=wa_id,
                        display_name=None,
                        approved=True,
                        opted_in=True,
                    )
                )
        db.commit()

    def get_status(self, db: Session) -> dict[str, Any]:
        """Return safe WhatsApp Cloud API readiness, credential flags, and policy metrics."""
        self.sync_env_contacts(db)
        flags = self.client.credential_flags()
        contacts = db.query(WhatsAppContact).order_by(WhatsAppContact.updated_at.desc()).all()
        scheduled = db.query(WhatsAppScheduledItem).all()
        total_messages = db.query(WhatsAppMessageLog).count()

        operational = bool(
            flags["enabled"]
            and flags["access_token_configured"]
            and flags["phone_number_id_configured"]
            and flags["verify_token_configured"]
            and flags["app_secret_configured"]
        )
        missing_vars: list[str] = []
        if not flags["access_token_configured"]:
            missing_vars.append("WHATSAPP_ACCESS_TOKEN")
        if not flags["phone_number_id_configured"]:
            missing_vars.append("WHATSAPP_PHONE_NUMBER_ID")
        if not flags["verify_token_configured"]:
            missing_vars.append("WHATSAPP_VERIFY_TOKEN")
        if not flags["app_secret_configured"]:
            missing_vars.append("WHATSAPP_APP_SECRET")

        return {
            "operational": operational,
            "graph_version": self._settings.whatsapp_graph_version,
            "webhook_path": "/api/v1/whatsapp/webhook",
            "default_template_name": self._settings.whatsapp_default_template_name,
            "default_template_language": self._settings.whatsapp_default_template_language,
            "credentials": flags,
            "missing_env_vars": missing_vars,
            "approved_contacts_count": sum(1 for c in contacts if c.approved),
            "total_contacts_count": len(contacts),
            "pending_schedules_count": sum(
                1 for s in scheduled if s.status in {"pending", "active_recurring"}
            ),
            "total_messages_count": total_messages,
        }

    # --- Contacts & Allowlist Management ---

    def list_contacts(self, db: Session) -> list[dict[str, Any]]:
        self.sync_env_contacts(db)
        now = datetime.now(timezone.utc)
        rows = db.query(WhatsAppContact).order_by(WhatsAppContact.updated_at.desc()).all()
        return [self.serialize_contact(row, now=now) for row in rows]

    def upsert_approved_contact(
        self,
        db: Session,
        *,
        phone_number: str,
        display_name: Optional[str] = None,
        approved: bool = True,
        opted_in: bool = True,
    ) -> dict[str, Any]:
        wa_id = normalize_phone_number(phone_number)
        row = db.query(WhatsAppContact).filter(WhatsAppContact.wa_id == wa_id).first()
        if row is None:
            row = WhatsAppContact(
                wa_id=wa_id,
                display_name=display_name.strip()[:128] if display_name else None,
                approved=approved,
                opted_in=opted_in,
            )
            db.add(row)
        else:
            if display_name is not None:
                row.display_name = display_name.strip()[:128] or None
            row.approved = approved
            row.opted_in = opted_in
            row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        record_system_event(
            db,
            event_type="whatsapp.contact.updated",
            source="whatsapp",
            message=f"WhatsApp contact {wa_id} updated (approved={approved}, opted_in={opted_in})",
        )
        return self.serialize_contact(row)

    def delete_contact(self, db: Session, wa_id: str) -> None:
        normalized = normalize_phone_number(wa_id)
        if normalized in env_allowed_numbers(self._settings):
            raise JarvisError(
                "This number is pinned in WHATSAPP_ALLOWED_NUMBERS in .env; remove it from .env or set approved=false.",
                status_code=409,
                error_code="WHATSAPP_ENV_PINNED_CONTACT",
            )
        row = db.query(WhatsAppContact).filter(WhatsAppContact.wa_id == normalized).first()
        if row is None:
            raise JarvisError("Contact not found.", status_code=404, error_code="WHATSAPP_CONTACT_NOT_FOUND")
        db.delete(row)
        db.commit()

    def _get_or_create_contact(
        self,
        db: Session,
        wa_id: str,
        display_name: Optional[str] = None,
    ) -> WhatsAppContact:
        row = db.query(WhatsAppContact).filter(WhatsAppContact.wa_id == wa_id).first()
        if row is None:
            approved = wa_id in env_allowed_numbers(self._settings)
            row = WhatsAppContact(
                wa_id=wa_id,
                display_name=display_name,
                approved=approved,
                opted_in=True,
            )
            db.add(row)
            db.commit()
            db.refresh(row)
        elif display_name and not row.display_name:
            row.display_name = display_name[:128]
            db.commit()
            db.refresh(row)
        return row

    def _log_message(
        self,
        db: Session,
        *,
        wa_id: str,
        direction: str,
        message_type: str,
        body: str,
        status: str,
        wa_message_id: Optional[str] = None,
        template_name: Optional[str] = None,
        ai_provider: Optional[str] = None,
        error_message: Optional[str] = None,
    ) -> WhatsAppMessageLog:
        entry = WhatsAppMessageLog(
            wa_message_id=wa_message_id,
            wa_id=wa_id,
            direction=direction,
            message_type=message_type,
            body=body[:4000],
            template_name=template_name,
            status=status,
            ai_provider=ai_provider,
            error_message=error_message[:1000] if error_message else None,
            created_at=datetime.now(timezone.utc),
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)
        return entry

    # --- Outgoing Text & Template Messages (Enforcing 24h Window & Opt-In Policy) ---

    async def send_text(
        self,
        db: Session,
        *,
        to_phone: str,
        body: str,
        message_type: str = "text",
        skip_window_check: bool = False,
    ) -> dict[str, Any]:
        """Send an official WhatsApp text message while enforcing allowlist, opt-in, and 24h window."""
        wa_id = normalize_phone_number(to_phone)
        clean_body = body.strip()
        if not clean_body:
            raise JarvisError("Message body cannot be empty.", status_code=400, error_code="WHATSAPP_EMPTY_BODY")

        if not is_number_approved(db, wa_id, self._settings):
            self._log_message(
                db,
                wa_id=wa_id,
                direction="outbound",
                message_type=message_type,
                body=clean_body,
                status="rejected_unauthorized",
                error_message="Recipient phone number is not in approved WhatsApp allowlist.",
            )
            raise JarvisError(
                f"Recipient {wa_id} is not an approved WhatsApp number.",
                status_code=403,
                error_code="WHATSAPP_NUMBER_NOT_APPROVED",
            )

        contact = self._get_or_create_contact(db, wa_id)
        if not contact.opted_in:
            self._log_message(
                db,
                wa_id=wa_id,
                direction="outbound",
                message_type=message_type,
                body=clean_body,
                status="rejected_policy",
                error_message="Recipient has opted out of WhatsApp messages (STOP).",
            )
            raise JarvisError(
                f"Recipient {wa_id} has opted out of messages.",
                status_code=403,
                error_code="WHATSAPP_OPTED_OUT",
            )

        if not skip_window_check and not is_within_24h_window(contact):
            msg = (
                "Outside Meta 24-hour customer service window for free-form text. "
                "Use an approved WhatsApp Message Template instead."
            )
            self._log_message(
                db,
                wa_id=wa_id,
                direction="outbound",
                message_type=message_type,
                body=clean_body,
                status="rejected_policy",
                error_message=msg,
            )
            raise JarvisError(msg, status_code=403, error_code="WHATSAPP_OUTSIDE_24H_WINDOW")

        _assert_active_scheduled_send()
        try:
            sent = await self.client.send_text_message(to_wa_id=wa_id, body=clean_body)
        except JarvisError as exc:
            self._log_message(
                db,
                wa_id=wa_id,
                direction="outbound",
                message_type=message_type,
                body=clean_body,
                status="failed",
                error_message=exc.message,
            )
            raise

        log_row = self._log_message(
            db,
            wa_id=wa_id,
            direction="outbound",
            message_type=message_type,
            body=clean_body,
            status="sent",
            wa_message_id=sent.get("wa_message_id"),
        )
        record_system_event(
            db,
            event_type=f"whatsapp.outbound.{message_type}",
            source="whatsapp",
            message=f"WhatsApp {message_type} sent to {wa_id}",
        )
        return self.serialize_log(log_row)

    async def send_template(
        self,
        db: Session,
        *,
        to_phone: str,
        template_name: str,
        language_code: str = "en_US",
        body_params: Optional[list[str]] = None,
        message_type: str = "template",
    ) -> dict[str, Any]:
        """Send an approved Meta WhatsApp template message (permitted outside 24h window)."""
        wa_id = normalize_phone_number(to_phone)
        clean_tpl = template_name.strip()
        if not clean_tpl:
            raise JarvisError("Template name is required.", status_code=400, error_code="WHATSAPP_INVALID_TEMPLATE")

        if not is_number_approved(db, wa_id, self._settings):
            raise JarvisError(
                f"Recipient {wa_id} is not an approved WhatsApp number.",
                status_code=403,
                error_code="WHATSAPP_NUMBER_NOT_APPROVED",
            )

        contact = self._get_or_create_contact(db, wa_id)
        if not contact.opted_in:
            raise JarvisError(
                f"Recipient {wa_id} has opted out of WhatsApp notifications.",
                status_code=403,
                error_code="WHATSAPP_OPTED_OUT",
            )

        preview_text = (
            f"[Template: {clean_tpl}] " + " | ".join(body_params)
            if body_params
            else f"[Template: {clean_tpl}]"
        )
        _assert_active_scheduled_send()
        try:
            sent = await self.client.send_template_message(
                to_wa_id=wa_id,
                template_name=clean_tpl,
                language_code=language_code or "en_US",
                body_params=body_params,
            )
        except JarvisError as exc:
            self._log_message(
                db,
                wa_id=wa_id,
                direction="outbound",
                message_type=message_type,
                body=preview_text,
                template_name=clean_tpl,
                status="failed",
                error_message=exc.message,
            )
            raise

        log_row = self._log_message(
            db,
            wa_id=wa_id,
            direction="outbound",
            message_type=message_type,
            body=preview_text,
            template_name=clean_tpl,
            status="sent",
            wa_message_id=sent.get("wa_message_id"),
        )
        record_system_event(
            db,
            event_type="whatsapp.outbound.template",
            source="whatsapp",
            message=f"WhatsApp template '{clean_tpl}' sent to {wa_id}",
        )
        return self.serialize_log(log_row)

    # --- Official Meta Webhook Processing ---

    async def process_webhook_payload(self, db: Session, payload: dict[str, Any]) -> dict[str, Any]:
        """Process verified Meta WhatsApp Cloud API webhook notifications."""
        processed: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []

        for entry in payload.get("entry") or []:
            for change in entry.get("changes") or []:
                value = change.get("value") or {}
                profiles = {
                    str(c.get("wa_id")): (c.get("profile") or {}).get("name")
                    for c in (value.get("contacts") or [])
                    if c.get("wa_id")
                }

                for msg in value.get("messages") or []:
                    outcome = await self._handle_inbound_message(db, msg, profiles)
                    if outcome.get("status") == "rejected_unauthorized":
                        rejected.append(outcome)
                    else:
                        processed.append(outcome)

        return {
            "received": True,
            "processed_count": len(processed),
            "rejected_count": len(rejected),
            "processed": processed,
            "rejected": rejected,
        }

    async def _handle_inbound_message(
        self,
        db: Session,
        msg: dict[str, Any],
        profiles: dict[str, Optional[str]],
    ) -> dict[str, Any]:
        raw_from = str(msg.get("from") or "").strip()
        wamid = str(msg.get("id") or "").strip() or None
        msg_type = str(msg.get("type") or "text").strip()

        if wamid:
            duplicate = (
                db.query(WhatsAppMessageLog)
                .filter(
                    WhatsAppMessageLog.wa_message_id == wamid,
                    WhatsAppMessageLog.direction == "inbound",
                )
                .first()
            )
            if duplicate is not None:
                return {"wa_message_id": wamid, "status": "duplicate_ignored"}

        try:
            wa_id = normalize_phone_number(raw_from)
        except JarvisError:
            return {"wa_message_id": wamid, "status": "ignored_invalid_sender"}

        text_body = _extract_inbound_text(msg)
        display_name = profiles.get(raw_from) or profiles.get(wa_id)

        # Strict phone allowlist gate
        if not is_number_approved(db, wa_id, self._settings):
            self._log_message(
                db,
                wa_id=wa_id,
                direction="inbound",
                message_type=msg_type,
                body=text_body or f"[{msg_type}]",
                status="rejected_unauthorized",
                wa_message_id=wamid,
                error_message="Unauthorized phone number blocked.",
            )
            record_system_event(
                db,
                event_type="whatsapp.rejected_unauthorized",
                source="whatsapp",
                message=f"Blocked WhatsApp message from unauthorized number {wa_id}",
            )
            return {"wa_id": wa_id, "wa_message_id": wamid, "status": "rejected_unauthorized"}

        contact = self._get_or_create_contact(db, wa_id, display_name=display_name)
        contact.last_inbound_at = datetime.now(timezone.utc)
        if not contact.conversation_id and self._ai_service is not None:
            conv = self._ai_service.create_conversation(
                db,
                title=f"WhatsApp • {contact.display_name or wa_id}",
            )
            contact.conversation_id = conv.id
        db.commit()
        db.refresh(contact)

        self._log_message(
            db,
            wa_id=wa_id,
            direction="inbound",
            message_type=msg_type,
            body=text_body or f"[{msg_type}]",
            status="received",
            wa_message_id=wamid,
        )

        if wamid:
            await self.client.mark_message_read(wamid)

        if not text_body:
            reply = (
                "I currently process text messages over WhatsApp. Please send a text instruction."
            )
            return await self._reply_after_inbound(db, contact, reply, ai_provider=None)

        lowered = text_body.strip().lower()

        # WhatsApp policy opt-out / opt-in keywords
        if lowered in {"stop", "unsubscribe", "opt out"}:
            contact.opted_in = False
            db.commit()
            return await self._reply_after_inbound(
                db,
                contact,
                "Acknowledged. Proactive WhatsApp notifications and reminders are now paused. Reply START anytime to resume.",
                ai_provider=None,
            )

        if lowered in {"start", "subscribe", "opt in"}:
            contact.opted_in = True
            db.commit()
            return await self._reply_after_inbound(
                db,
                contact,
                "WhatsApp notifications have been re-enabled.",
                ai_provider=None,
            )

        # Remote confirmation resolution for pending PC actions (APPROVE <id> / REJECT <id>)
        confirm_match = CONFIRM_CMD_PATTERN.match(text_body.strip())
        if confirm_match and self._pc_agent_service is not None:
            verb = confirm_match.group(1).lower()
            conf_id = confirm_match.group(2)
            actor = f"whatsapp:{wa_id}"
            try:
                if verb in {"approve", "confirm"}:
                    res = self._pc_agent_service.approve_confirmation(db, conf_id, actor=actor)
                    result_summary = json.dumps(res.get("result") or {}, ensure_ascii=False)[:600]
                    reply_text = f"Confirmed and executed '{res['confirmation']['action']}' on '{res['confirmation']['target']}'. Result: {result_summary}"
                else:
                    res = self._pc_agent_service.reject_confirmation(db, conf_id, actor=actor)
                    reply_text = f"Cancelled pending action '{res['confirmation']['action']}' on '{res['confirmation']['target']}'."
            except JarvisError as exc:
                reply_text = f"Unable to process confirmation {conf_id}: {exc.message}"
            return await self._reply_after_inbound(db, contact, reply_text, ai_provider="pc_agent")

        # Forward to real JARVIS AI engine (with memory, conversation context, and PC Agent tools)
        if self._ai_service is None:
            return {"wa_id": wa_id, "status": "received_no_ai_service"}

        ai_provider_used: Optional[str] = None
        try:
            ai_result = await self._ai_service.chat(
                db,
                message=text_body,
                conversation_id=contact.conversation_id,
            )
            ai_provider_used = ai_result.get("provider")
            reply_text = str(ai_result.get("content") or "").strip()

            # Append remote WhatsApp approval instruction if AI queued any pending confirmation
            for tool_ev in ai_result.get("tool_events") or []:
                if tool_ev.get("name") == "pc_request_sensitive_action":
                    try:
                        parsed_out = json.loads(str(tool_ev.get("output") or "{}"))
                    except json.JSONDecodeError:
                        parsed_out = {}
                    conf = parsed_out.get("confirmation") or {}
                    cid = conf.get("id")
                    if cid and cid not in reply_text:
                        reply_text += f"\n\nReply `APPROVE {cid}` to confirm or `REJECT {cid}` to cancel."
        except JarvisError as exc:
            logger.warning("AI failed during WhatsApp turn for %s: %s", wa_id, exc.message)
            reply_text = f"I received your message, but the AI engine reported an issue: {exc.message}"

        return await self._reply_after_inbound(
            db,
            contact,
            reply_text,
            ai_provider=ai_provider_used,
        )

    async def _reply_after_inbound(
        self,
        db: Session,
        contact: WhatsAppContact,
        reply_text: str,
        *,
        ai_provider: Optional[str],
    ) -> dict[str, Any]:
        """Send reply back via Meta Cloud API when configured, or record outbound attempt honestly."""
        wa_id = contact.wa_id
        if not self.client.is_send_configured():
            self._log_message(
                db,
                wa_id=wa_id,
                direction="outbound",
                message_type="text",
                body=reply_text,
                status="failed",
                ai_provider=ai_provider,
                error_message="WhatsApp Cloud API send credentials (WHATSAPP_ACCESS_TOKEN / WHATSAPP_PHONE_NUMBER_ID) not configured.",
            )
            return {
                "wa_id": wa_id,
                "status": "ai_replied_meta_unconfigured",
                "reply_preview": reply_text[:300],
                "ai_provider": ai_provider,
            }

        try:
            sent = await self.client.send_text_message(to_wa_id=wa_id, body=reply_text)
            self._log_message(
                db,
                wa_id=wa_id,
                direction="outbound",
                message_type="text",
                body=reply_text,
                status="sent",
                wa_message_id=sent.get("wa_message_id"),
                ai_provider=ai_provider,
            )
            return {
                "wa_id": wa_id,
                "status": "replied",
                "outbound_message_id": sent.get("wa_message_id"),
                "ai_provider": ai_provider,
            }
        except JarvisError as exc:
            self._log_message(
                db,
                wa_id=wa_id,
                direction="outbound",
                message_type="text",
                body=reply_text,
                status="failed",
                ai_provider=ai_provider,
                error_message=exc.message,
            )
            return {
                "wa_id": wa_id,
                "status": "send_failed",
                "error": exc.message,
                "ai_provider": ai_provider,
            }

    # --- Reminders & Scheduled Notifications ---

    def create_scheduled_item(
        self,
        db: Session,
        *,
        phone_number: str,
        kind: str,
        title: str,
        message: str,
        next_run_at: datetime,
        use_template: bool = False,
        template_name: Optional[str] = None,
        template_language: Optional[str] = None,
        cron_interval_minutes: Optional[int] = None,
    ) -> dict[str, Any]:
        wa_id = normalize_phone_number(phone_number)
        if not is_number_approved(db, wa_id, self._settings):
            raise JarvisError(
                f"Cannot schedule WhatsApp {kind}: {wa_id} is not an approved number.",
                status_code=403,
                error_code="WHATSAPP_NUMBER_NOT_APPROVED",
            )
        if kind not in {"reminder", "notification"}:
            raise JarvisError("Invalid schedule kind; use 'reminder' or 'notification'.", status_code=400, error_code="WHATSAPP_INVALID_SCHEDULE")

        clean_msg = message.strip()
        if not clean_msg:
            raise JarvisError("Scheduled message cannot be empty.", status_code=400, error_code="WHATSAPP_EMPTY_BODY")

        interval = int(cron_interval_minutes) if cron_interval_minutes else None
        status = "active_recurring" if interval and interval > 0 else "pending"
        item = WhatsAppScheduledItem(
            wa_id=wa_id,
            kind=kind,
            title=title.strip()[:160] or f"JARVIS {kind.title()}",
            message=clean_msg[:2000],
            use_template=bool(use_template),
            template_name=(template_name or "").strip() or (
                self._settings.whatsapp_default_template_name if use_template else None
            ),
            template_language=(template_language or self._settings.whatsapp_default_template_language).strip(),
            cron_interval_minutes=interval,
            next_run_at=ensure_utc(next_run_at),
            status=status,
        )
        db.add(item)
        db.commit()
        db.refresh(item)
        record_system_event(
            db,
            event_type=f"whatsapp.{kind}.scheduled",
            source="whatsapp",
            message=f"Scheduled WhatsApp {kind} '{item.title}' for {wa_id}",
        )
        return self.serialize_scheduled(item)

    def list_scheduled_items(self, db: Session, limit: int = 50) -> list[dict[str, Any]]:
        rows = (
            db.query(WhatsAppScheduledItem)
            .order_by(WhatsAppScheduledItem.next_run_at.asc())
            .limit(max(1, min(limit, 100)))
            .all()
        )
        return [self.serialize_scheduled(row) for row in rows]

    def cancel_scheduled_item(self, db: Session, item_id: str) -> dict[str, Any]:
        item = db.query(WhatsAppScheduledItem).filter(WhatsAppScheduledItem.id == item_id).first()
        if item is None:
            raise JarvisError("Scheduled item not found.", status_code=404, error_code="WHATSAPP_SCHEDULE_NOT_FOUND")
        item.status = "cancelled"
        item.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(item)
        return self.serialize_scheduled(item)

    def _verify_scheduler_ownership(
        self,
        db: Session,
        *,
        require_lease: bool,
        lease_session_factory: Optional[sessionmaker],
        lease_lost_event: Optional[asyncio.Event],
    ) -> bool:
        """Verify lease ownership right before external side effects when executing under scheduler lease."""
        if not require_lease:
            return True
        if lease_lost_event is not None and lease_lost_event.is_set():
            return False
        if lease_session_factory is not None:
            with lease_session_factory() as check_db:
                return verify_active_lease_owner(check_db, "whatsapp_scheduler", self._holder_id)
        return verify_active_lease_owner(db, "whatsapp_scheduler", self._holder_id)

    async def process_due_scheduled_items(
        self,
        db: Session,
        now: Optional[datetime] = None,
        *,
        require_lease: bool = False,
        lease_session_factory: Optional[sessionmaker] = None,
        lease_lost_event: Optional[asyncio.Event] = None,
    ) -> dict[str, Any]:
        """Deliver all due reminders and scheduled notifications honoring 24h & template policy."""
        current = ensure_utc(now or datetime.now(timezone.utc))
        due_items = (
            db.query(WhatsAppScheduledItem)
            .filter(WhatsAppScheduledItem.status.in_(["pending", "active_recurring"]))
            .all()
        )

        dispatched = 0
        failed = 0
        aborted_lease_loss = False
        results: list[dict[str, Any]] = []

        for item in due_items:
            if not self._verify_scheduler_ownership(
                db,
                require_lease=require_lease,
                lease_session_factory=lease_session_factory,
                lease_lost_event=lease_lost_event,
            ):
                aborted_lease_loss = True
                self._is_leader = False
                if lease_lost_event is not None:
                    lease_lost_event.set()
                logger.warning(
                    "Aborting remaining WhatsApp scheduled dispatch: worker %s no longer holds lease",
                    self._holder_id,
                )
                break

            db.refresh(item)
            if item.status not in {"pending", "active_recurring"}:
                continue
            if ensure_utc(item.next_run_at) > current:
                continue

            contact = db.query(WhatsAppContact).filter(WhatsAppContact.wa_id == item.wa_id).first()
            within_window = is_within_24h_window(contact, now=current)
            delivery_type = "reminder" if item.kind == "reminder" else "scheduled_notification"

            try:
                # Re-verify lease ownership immediately prior to outbound network send
                if not self._verify_scheduler_ownership(
                    db,
                    require_lease=require_lease,
                    lease_session_factory=lease_session_factory,
                    lease_lost_event=lease_lost_event,
                ):
                    aborted_lease_loss = True
                    self._is_leader = False
                    if lease_lost_event is not None:
                        lease_lost_event.set()
                    break

                if item.use_template or (not within_window and item.template_name):
                    tpl = item.template_name or self._settings.whatsapp_default_template_name
                    await self.send_template(
                        db,
                        to_phone=item.wa_id,
                        template_name=tpl,
                        language_code=item.template_language or "en_US",
                        body_params=[item.title, item.message],
                        message_type=delivery_type,
                    )
                else:
                    await self.send_text(
                        db,
                        to_phone=item.wa_id,
                        body=f"[{item.title}] {item.message}",
                        message_type=delivery_type,
                    )
                item.last_run_at = current
                item.last_error = None
                if item.cron_interval_minutes and item.cron_interval_minutes > 0:
                    item.next_run_at = current + timedelta(minutes=item.cron_interval_minutes)
                    item.status = "active_recurring"
                else:
                    item.status = "sent"
                dispatched += 1
                results.append({"id": item.id, "status": item.status, "wa_id": item.wa_id})
            except asyncio.CancelledError:
                db.rollback()
                raise
            except JarvisError as exc:
                if exc.error_code == "WHATSAPP_LEASE_LOST":
                    db.rollback()
                    aborted_lease_loss = True
                    self._is_leader = False
                    if lease_lost_event is not None:
                        lease_lost_event.set()
                    break
                item.last_run_at = current
                item.last_error = f"{exc.error_code}: {exc.message}"
                if exc.error_code in {
                    "WHATSAPP_OUTSIDE_24H_WINDOW",
                    "WHATSAPP_OPTED_OUT",
                    "WHATSAPP_NUMBER_NOT_APPROVED",
                }:
                    item.status = "failed_policy"
                elif item.cron_interval_minutes and item.cron_interval_minutes > 0:
                    item.next_run_at = current + timedelta(minutes=item.cron_interval_minutes)
                else:
                    item.status = "failed_delivery"
                failed += 1
                results.append({"id": item.id, "status": item.status, "error": item.last_error})

            item.updated_at = current
            db.commit()

        return {
            "checked_at": current.isoformat(),
            "dispatched": dispatched,
            "failed": failed,
            "aborted_lease_loss": aborted_lease_loss,
            "results": results,
        }

    async def _run_dispatch_cycle_with_heartbeat(
        self,
        session_factory: sessionmaker,
        *,
        lease_ttl: int,
        hb_interval: float,
        shutdown_timeout_seconds: float,
        shutdown_state: Optional[dict[str, bool]] = None,
    ) -> tuple[bool, bool]:
        """Run one due-item dispatch cycle under an independent lease renewal heartbeat.

        Returns (lease_lost, unsafe_to_release) and propagates unsafe shutdown state via
        `shutdown_state` even when external asyncio cancellation unwinds the caller.
        """
        lease_lost_event = asyncio.Event()
        dispatch_done = asyncio.Event()
        wake_event = asyncio.Event()

        def _fencing_ok() -> bool:
            if lease_lost_event.is_set():
                return False
            with session_factory() as check_db:
                return verify_active_lease_owner(check_db, "whatsapp_scheduler", self._holder_id)

        async def _dispatch_coro() -> None:
            token = _dispatch_fencing_check.set(_fencing_ok)
            try:
                with session_factory() as db:
                    await self.process_due_scheduled_items(
                        db,
                        require_lease=True,
                        lease_session_factory=session_factory,
                        lease_lost_event=lease_lost_event,
                    )
            finally:
                _dispatch_fencing_check.reset(token)

        dispatch_task = asyncio.create_task(_dispatch_coro())
        self._inflight_dispatch_tasks.add(dispatch_task)
        dispatch_task.add_done_callback(self._inflight_dispatch_tasks.discard)
        dispatch_task.add_done_callback(lambda _t: wake_event.set())

        async def _heartbeat_coro() -> None:
            while not dispatch_done.is_set():
                try:
                    await asyncio.wait_for(dispatch_done.wait(), timeout=hb_interval)
                    break
                except asyncio.TimeoutError:
                    pass
                with session_factory() as hb_db:
                    renewed = try_acquire_or_renew_lease(
                        hb_db,
                        "whatsapp_scheduler",
                        self._holder_id,
                        ttl_seconds=lease_ttl,
                    )
                if not renewed:
                    logger.warning(
                        "Worker %s lost whatsapp_scheduler lease during in-flight dispatch; halting dispatch",
                        self._holder_id,
                    )
                    lease_lost_event.set()
                    self._is_leader = False
                    if not dispatch_task.done():
                        dispatch_task.cancel()
                    wake_event.set()
                    break

        heartbeat_task = asyncio.create_task(_heartbeat_coro())
        unsafe_to_release = False
        bound_wait = max(0.05, float(shutdown_timeout_seconds))

        try:
            # Wait on wake_event (fired on dispatch completion OR lease loss) so external
            # cancellation or lease loss never hangs indefinitely waiting on dispatch_task.
            await wake_event.wait()

            if lease_lost_event.is_set() and not dispatch_task.done():
                await asyncio.wait({dispatch_task}, timeout=bound_wait)
                unsafe_to_release = not dispatch_task.done()
                if unsafe_to_release:
                    if shutdown_state is not None:
                        shutdown_state["unsafe_to_release"] = True
                    logger.warning(
                        "WhatsApp dispatch did not terminate within %.1fs after lease loss; leaving lease unreleased",
                        shutdown_timeout_seconds,
                    )
                else:
                    try:
                        dispatch_task.result()
                    except (asyncio.CancelledError, Exception):
                        pass
            elif dispatch_task.done():
                if dispatch_task.cancelled():
                    if not lease_lost_event.is_set():
                        raise asyncio.CancelledError()
                else:
                    exc = dispatch_task.exception()
                    if exc is not None:
                        raise exc
        except asyncio.CancelledError:
            # External shutdown cancellation ALWAYS cleans up, bounds wait, propagates unsafe
            # state, and re-raises CancelledError even if lease loss had already occurred.
            if not heartbeat_task.done():
                heartbeat_task.cancel()
            if not dispatch_task.done():
                dispatch_task.cancel()
                await asyncio.wait({dispatch_task}, timeout=bound_wait)
            unsafe_to_release = not dispatch_task.done()
            if shutdown_state is not None and unsafe_to_release:
                shutdown_state["unsafe_to_release"] = True
            if not unsafe_to_release:
                try:
                    dispatch_task.result()
                except (asyncio.CancelledError, Exception):
                    pass
            else:
                logger.warning(
                    "WhatsApp dispatch did not terminate within %.1fs during shutdown; leaving lease unreleased",
                    shutdown_timeout_seconds,
                )
            raise
        finally:
            dispatch_done.set()
            if not heartbeat_task.done():
                heartbeat_task.cancel()
            await asyncio.gather(heartbeat_task, return_exceptions=True)

        return lease_lost_event.is_set(), unsafe_to_release

    async def run_scheduler_loop(
        self,
        session_factory: sessionmaker,
        poll_seconds: float = 15.0,
        *,
        lease_ttl_seconds: Optional[int] = None,
        stop_on_lease_loss: bool = False,
        heartbeat_interval_seconds: Optional[float] = None,
        shutdown_timeout_seconds: float = 5.0,
    ) -> None:
        """Background asyncio loop delivering due reminders and scheduled notifications."""
        if not self._settings.resolved_background_workers_enabled:
            logger.info("WhatsApp scheduler loop disabled via ENABLE_BACKGROUND_WORKERS=false")
            return
        lease_ttl = (
            max(2, int(lease_ttl_seconds))
            if lease_ttl_seconds is not None
            else max(30, int(poll_seconds * 3))
        )
        hb_interval = (
            max(0.05, float(heartbeat_interval_seconds))
            if heartbeat_interval_seconds is not None
            else max(0.2, min(10.0, lease_ttl / 3.0))
        )
        shutdown_state = {"unsafe_to_release": False}
        try:
            while True:
                try:
                    await asyncio.sleep(poll_seconds)
                    with session_factory() as db:
                        acquired = try_acquire_or_renew_lease(
                            db,
                            "whatsapp_scheduler",
                            self._holder_id,
                            ttl_seconds=lease_ttl,
                        )
                    if not acquired:
                        if self._is_leader:
                            logger.warning(
                                "Worker %s lost whatsapp_scheduler lease; relinquishing dispatch",
                                self._holder_id,
                            )
                            self._is_leader = False
                            if stop_on_lease_loss:
                                break
                        continue
                    self._is_leader = True
                    lease_lost, cycle_unsafe = await self._run_dispatch_cycle_with_heartbeat(
                        session_factory,
                        lease_ttl=lease_ttl,
                        hb_interval=hb_interval,
                        shutdown_timeout_seconds=shutdown_timeout_seconds,
                        shutdown_state=shutdown_state,
                    )
                    if cycle_unsafe:
                        shutdown_state["unsafe_to_release"] = True
                    if lease_lost and stop_on_lease_loss:
                        break
                except asyncio.CancelledError:
                    break
                except Exception:
                    logger.exception("WhatsApp scheduler loop iteration failed")
        finally:
            self._is_leader = False
            has_inflight = any(not task.done() for task in self._inflight_dispatch_tasks)
            if not shutdown_state["unsafe_to_release"] and not has_inflight:
                try:
                    with session_factory() as db:
                        release_lease(db, "whatsapp_scheduler", self._holder_id)
                except Exception:
                    pass

    def list_message_logs(self, db: Session, limit: int = 50) -> list[dict[str, Any]]:
        rows = (
            db.query(WhatsAppMessageLog)
            .order_by(WhatsAppMessageLog.id.desc())
            .limit(max(1, min(limit, 200)))
            .all()
        )
        return [self.serialize_log(row) for row in rows]

    @staticmethod
    def serialize_contact(item: WhatsAppContact, now: Optional[datetime] = None) -> dict[str, Any]:
        in_window = is_within_24h_window(item, now=now)
        window_expires_at = (
            (ensure_utc(item.last_inbound_at) + timedelta(hours=24)).isoformat()
            if item.last_inbound_at and in_window
            else None
        )
        return {
            "wa_id": item.wa_id,
            "display_name": item.display_name,
            "approved": bool(item.approved),
            "opted_in": bool(item.opted_in),
            "conversation_id": item.conversation_id,
            "within_24h_window": in_window,
            "window_expires_at": window_expires_at,
            "last_inbound_at": ensure_utc(item.last_inbound_at).isoformat() if item.last_inbound_at else None,
            "updated_at": ensure_utc(item.updated_at).isoformat(),
        }

    @staticmethod
    def serialize_log(item: WhatsAppMessageLog) -> dict[str, Any]:
        return {
            "id": item.id,
            "wa_message_id": item.wa_message_id,
            "wa_id": item.wa_id,
            "direction": item.direction,
            "message_type": item.message_type,
            "body": item.body,
            "template_name": item.template_name,
            "status": item.status,
            "ai_provider": item.ai_provider,
            "error_message": item.error_message,
            "created_at": ensure_utc(item.created_at).isoformat(),
        }

    @staticmethod
    def serialize_scheduled(item: WhatsAppScheduledItem) -> dict[str, Any]:
        return {
            "id": item.id,
            "wa_id": item.wa_id,
            "kind": item.kind,
            "title": item.title,
            "message": item.message,
            "use_template": bool(item.use_template),
            "template_name": item.template_name,
            "template_language": item.template_language,
            "cron_interval_minutes": item.cron_interval_minutes,
            "next_run_at": ensure_utc(item.next_run_at).isoformat(),
            "last_run_at": ensure_utc(item.last_run_at).isoformat() if item.last_run_at else None,
            "status": item.status,
            "last_error": item.last_error,
            "created_at": ensure_utc(item.created_at).isoformat(),
        }


def _extract_inbound_text(msg: dict[str, Any]) -> str:
    msg_type = str(msg.get("type") or "")
    if msg_type == "text":
        return str((msg.get("text") or {}).get("body") or "").strip()
    if msg_type == "button":
        return str((msg.get("button") or {}).get("text") or "").strip()
    if msg_type == "interactive":
        interactive = msg.get("interactive") or {}
        if interactive.get("type") == "button_reply":
            return str((interactive.get("button_reply") or {}).get("title") or "").strip()
        if interactive.get("type") == "list_reply":
            return str((interactive.get("list_reply") or {}).get("title") or "").strip()
    return ""
