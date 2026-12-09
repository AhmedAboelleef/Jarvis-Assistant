"""Official Meta WhatsApp Cloud API webhook and management REST routes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Optional

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.exceptions import JarvisError
from app.db.session import get_db
from app.whatsapp.security import verify_webhook_challenge, verify_webhook_signature
from app.whatsapp.service import WhatsAppService

router = APIRouter(prefix="/whatsapp", tags=["whatsapp"])


def get_whatsapp_service(request: Request) -> WhatsAppService:
    return request.app.state.whatsapp_service


class ContactUpsertRequest(BaseModel):
    phone_number: str = Field(min_length=8, max_length=24)
    display_name: Optional[str] = Field(default=None, max_length=128)
    approved: bool = True
    opted_in: bool = True


class SendTextRequest(BaseModel):
    phone_number: str = Field(min_length=8, max_length=24)
    body: str = Field(min_length=1, max_length=4096)


class SendTemplateRequest(BaseModel):
    phone_number: str = Field(min_length=8, max_length=24)
    template_name: str = Field(min_length=1, max_length=128)
    language_code: str = Field(default="en_US", min_length=2, max_length=16)
    body_params: list[str] = Field(default_factory=list, max_length=10)


class ScheduleItemRequest(BaseModel):
    phone_number: str = Field(min_length=8, max_length=24)
    kind: str = Field(default="reminder", pattern="^(reminder|notification)$")
    title: str = Field(min_length=1, max_length=160)
    message: str = Field(min_length=1, max_length=2000)
    delay_minutes: Optional[int] = Field(default=None, ge=0, le=525600)
    run_at_iso: Optional[str] = Field(default=None, max_length=64)
    cron_interval_minutes: Optional[int] = Field(default=None, ge=1, le=43200)
    use_template: bool = False
    template_name: Optional[str] = Field(default=None, max_length=128)
    template_language: Optional[str] = Field(default=None, max_length=16)


@router.get("/webhook")
def verify_meta_webhook(
    request: Request,
    hub_mode: Optional[str] = Query(default=None, alias="hub.mode"),
    hub_verify_token: Optional[str] = Query(default=None, alias="hub.verify_token"),
    hub_challenge: Optional[str] = Query(default=None, alias="hub.challenge"),
) -> Response:
    """Official Meta Cloud API webhook verification challenge endpoint."""
    challenge = verify_webhook_challenge(
        mode=hub_mode,
        verify_token=hub_verify_token,
        challenge=hub_challenge,
        settings=request.app.state.settings,
    )
    return Response(content=challenge, media_type="text/plain")


@router.post("/webhook")
async def receive_meta_webhook(
    request: Request,
    x_hub_signature_256: Optional[str] = Header(default=None, alias="X-Hub-Signature-256"),
    db: Session = Depends(get_db),
    wa_service: WhatsAppService = Depends(get_whatsapp_service),
) -> dict:
    """Receive signed Meta WhatsApp Cloud API webhook events."""
    raw_body = await request.body()
    verify_webhook_signature(
        raw_body=raw_body,
        signature_header=x_hub_signature_256,
        settings=request.app.state.settings,
    )
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception as exc:
        raise JarvisError(
            "Invalid JSON webhook payload.",
            status_code=400,
            error_code="WHATSAPP_INVALID_PAYLOAD",
        ) from exc
    return await wa_service.process_webhook_payload(db, payload)


@router.get("/status")
def get_whatsapp_status(
    db: Session = Depends(get_db),
    wa_service: WhatsAppService = Depends(get_whatsapp_service),
) -> dict:
    return wa_service.get_status(db)


@router.post("/verify-connection")
async def verify_meta_connection(
    wa_service: WhatsAppService = Depends(get_whatsapp_service),
) -> dict:
    return await wa_service.client.verify_connection()


@router.get("/contacts")
def list_whatsapp_contacts(
    db: Session = Depends(get_db),
    wa_service: WhatsAppService = Depends(get_whatsapp_service),
) -> dict:
    return {"contacts": wa_service.list_contacts(db)}


@router.post("/contacts")
def upsert_whatsapp_contact(
    payload: ContactUpsertRequest,
    db: Session = Depends(get_db),
    wa_service: WhatsAppService = Depends(get_whatsapp_service),
) -> dict:
    return wa_service.upsert_approved_contact(
        db,
        phone_number=payload.phone_number,
        display_name=payload.display_name,
        approved=payload.approved,
        opted_in=payload.opted_in,
    )


@router.delete("/contacts/{wa_id}")
def delete_whatsapp_contact(
    wa_id: str,
    db: Session = Depends(get_db),
    wa_service: WhatsAppService = Depends(get_whatsapp_service),
) -> dict:
    wa_service.delete_contact(db, wa_id)
    return {"deleted": True, "wa_id": wa_id}


@router.post("/send-text")
async def send_whatsapp_text(
    payload: SendTextRequest,
    db: Session = Depends(get_db),
    wa_service: WhatsAppService = Depends(get_whatsapp_service),
) -> dict:
    return await wa_service.send_text(
        db,
        to_phone=payload.phone_number,
        body=payload.body,
        message_type="text",
    )


@router.post("/send-template")
async def send_whatsapp_template(
    payload: SendTemplateRequest,
    db: Session = Depends(get_db),
    wa_service: WhatsAppService = Depends(get_whatsapp_service),
) -> dict:
    return await wa_service.send_template(
        db,
        to_phone=payload.phone_number,
        template_name=payload.template_name,
        language_code=payload.language_code,
        body_params=payload.body_params,
    )


@router.get("/schedules")
def list_whatsapp_schedules(
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    wa_service: WhatsAppService = Depends(get_whatsapp_service),
) -> dict:
    return {"schedules": wa_service.list_scheduled_items(db, limit=limit)}


@router.post("/schedules")
def create_whatsapp_schedule(
    payload: ScheduleItemRequest,
    db: Session = Depends(get_db),
    wa_service: WhatsAppService = Depends(get_whatsapp_service),
) -> dict:
    if payload.run_at_iso:
        try:
            next_run = datetime.fromisoformat(payload.run_at_iso.replace("Z", "+00:00"))
        except ValueError as exc:
            raise JarvisError(
                "Invalid run_at_iso timestamp; expected ISO-8601.",
                status_code=400,
                error_code="WHATSAPP_INVALID_TIMESTAMP",
            ) from exc
    else:
        delay = payload.delay_minutes if payload.delay_minutes is not None else 0
        next_run = datetime.now(timezone.utc) + timedelta(minutes=delay)

    return wa_service.create_scheduled_item(
        db,
        phone_number=payload.phone_number,
        kind=payload.kind,
        title=payload.title,
        message=payload.message,
        next_run_at=next_run,
        use_template=payload.use_template,
        template_name=payload.template_name,
        template_language=payload.template_language,
        cron_interval_minutes=payload.cron_interval_minutes,
    )


@router.delete("/schedules/{item_id}")
def cancel_whatsapp_schedule(
    item_id: str,
    db: Session = Depends(get_db),
    wa_service: WhatsAppService = Depends(get_whatsapp_service),
) -> dict:
    return wa_service.cancel_scheduled_item(db, item_id)


@router.post("/schedules/process-due")
async def process_due_whatsapp_schedules(
    db: Session = Depends(get_db),
    wa_service: WhatsAppService = Depends(get_whatsapp_service),
) -> dict:
    return await wa_service.process_due_scheduled_items(db)


@router.get("/messages")
def list_whatsapp_messages(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    wa_service: WhatsAppService = Depends(get_whatsapp_service),
) -> dict:
    return {"messages": wa_service.list_message_logs(db, limit=limit)}
