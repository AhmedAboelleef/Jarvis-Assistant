"""SQLAlchemy ORM models for JARVIS platform."""

from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Declarative base class for all ORM models."""


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class SystemEvent(Base):
    """Persisted operational and diagnostic events for system observability."""

    __tablename__ = "system_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="backend")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        index=True,
    )


class AIConfig(Base):
    """Persisted runtime AI provider, model, fallback, and inference preferences."""

    __tablename__ = "ai_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    active_provider: Mapped[str] = mapped_column(String(32), nullable=False, default="gemini")
    active_model: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    fallback_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    fallback_providers: Mapped[str] = mapped_column(
        String(256),
        nullable=False,
        default="groq,openrouter,ollama",
    )
    temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0.7)
    max_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=2048)
    timeout_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=30.0)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class Conversation(Base):
    """Persisted AI conversation session."""

    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: uuid4().hex)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="New Session")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        index=True,
    )

    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="ChatMessage.id",
    )


class ChatMessage(Base):
    """Individual persisted message within a conversation."""

    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(24), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    model: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    tool_events_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    prompt_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        index=True,
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class AIUsageRecord(Base):
    """Token, latency, and outcome tracking log for AI requests."""

    __tablename__ = "ai_usage_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="success")
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        index=True,
    )


class MemorySettings(Base):
    """Persisted toggle and retrieval settings for long-term memory."""

    __tablename__ = "memory_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    memory_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    semantic_search_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    max_context_items: Mapped[int] = mapped_column(Integer, nullable=False, default=6)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class MemoryItem(Base):
    """Persisted long-term memory entry (preferences, facts, project info, conversation insights)."""

    __tablename__ = "memory_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    memory_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    tags_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="user")
    approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    importance: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    access_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_accessed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        index=True,
    )


class VoiceSettings(Base):
    """Persisted STT/TTS engine, voice selection, pitch, EQ, speed, volume, and input mode settings."""

    __tablename__ = "voice_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    stt_engine: Mapped[str] = mapped_column(String(32), nullable=False, default="faster_whisper")
    tts_engine: Mapped[str] = mapped_column(String(32), nullable=False, default="kokoro")
    voice_id: Mapped[str] = mapped_column(String(128), nullable=False, default="bm_george")
    voice_profile: Mapped[str] = mapped_column(String(64), nullable=False, default="jarvis_british_male")
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="auto")
    speech_speed: Mapped[float] = mapped_column(Float, nullable=False, default=0.95)
    pitch_semitones: Mapped[float] = mapped_column(Float, nullable=False, default=-0.5)
    volume: Mapped[float] = mapped_column(Float, nullable=False, default=0.9)
    eq_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    input_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="push_to_talk")
    vad_sensitivity: Mapped[float] = mapped_column(Float, nullable=False, default=0.35)
    interruptible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class PCAgentState(Base):
    """Persisted emergency STOP state for the Windows PC Agent."""

    __tablename__ = "pc_agent_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    emergency_stopped: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    stop_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class PCPendingConfirmation(Base):
    """Pending explicit user confirmation for sensitive PC Agent actions."""

    __tablename__ = "pc_pending_confirmations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: uuid4().hex)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    target: Mapped[str] = mapped_column(Text, nullable=False)
    params_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class PCActionLog(Base):
    """Immutable audit log of every PC Agent action (executed, blocked, pending, or stopped)."""

    __tablename__ = "pc_action_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    target: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    actor: Mapped[str] = mapped_column(String(32), nullable=False, default="user")
    requires_confirmation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    details_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        index=True,
    )


class WhatsAppContact(Base):
    """Approved WhatsApp Cloud API contact, conversation binding, and 24h policy window state."""

    __tablename__ = "whatsapp_contacts"

    wa_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    display_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    opted_in: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    conversation_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    last_inbound_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class WhatsAppMessageLog(Base):
    """Audit log of inbound/outbound Meta WhatsApp Cloud API messages (no credentials stored)."""

    __tablename__ = "whatsapp_message_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    wa_message_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    wa_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    direction: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    message_type: Mapped[str] = mapped_column(String(32), nullable=False, default="text")
    body: Mapped[str] = mapped_column(Text, nullable=False)
    template_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    ai_provider: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        index=True,
    )


class WhatsAppScheduledItem(Base):
    """Persisted WhatsApp reminders and one-shot/recurring scheduled notifications."""

    __tablename__ = "whatsapp_scheduled_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: uuid4().hex)
    wa_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="reminder", index=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    use_template: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    template_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    template_language: Mapped[str] = mapped_column(String(16), nullable=False, default="en_US")
    cron_interval_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    last_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", index=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class MobilePairingCode(Base):
    """Short-lived one-time pairing code generated on localhost to authorize a mobile device."""

    __tablename__ = "mobile_pairing_codes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: uuid4().hex)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    label: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    can_monitor_pc: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    can_control_pc: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )


class PairedDevice(Base):
    """Authorized mobile companion device (Android PWA / future Capacitor app) authenticated via hashed token."""

    __tablename__ = "paired_devices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: uuid4().hex)
    device_name: Mapped[str] = mapped_column(String(120), nullable=False)
    platform: Mapped[str] = mapped_column(String(32), nullable=False, default="android_pwa")
    user_agent: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    token_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    can_monitor_pc: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    can_control_pc: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    last_ip: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )


class AutomationTask(Base):
    """Persisted APScheduler automation task, reminder, daily summary, startup rule, or threshold trigger."""

    __tablename__ = "automation_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: uuid4().hex)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    natural_command: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    trigger_type: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Africa/Cairo")
    run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cron_expr: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    interval_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    condition_metric: Mapped[Optional[str]] = mapped_column(String(48), nullable=True)
    condition_operator: Mapped[str] = mapped_column(String(12), nullable=False, default="gt")
    condition_threshold: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    cooldown_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    action_type: Mapped[str] = mapped_column(String(48), nullable=False, default="notify")
    action_params_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    delivery_channel: Mapped[str] = mapped_column(String(24), nullable=False, default="hud")
    whatsapp_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    requires_confirmation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active", index=True)
    next_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    run_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class AutomationExecutionHistory(Base):
    """Immutable run history log for every triggered/executed/skipped automation task."""

    __tablename__ = "automation_execution_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    task_title: Mapped[str] = mapped_column(String(160), nullable=False)
    trigger_source: Mapped[str] = mapped_column(String(24), nullable=False, default="scheduler")
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    delivered_channels: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        index=True,
    )


class WebSearchConfig(Base):
    """Persisted configuration for Web Intelligence search providers."""

    __tablename__ = "web_search_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    active_provider: Mapped[str] = mapped_column(String(32), nullable=False, default="tavily")
    fallback_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    fallback_providers: Mapped[str] = mapped_column(
        String(128), nullable=False, default="brave,serper,searxng"
    )
    max_results: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class WebResearchRecord(Base):
    """Persisted web search, webpage summary, and research synthesis log."""

    __tablename__ = "web_research_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(String(24), nullable=False, default="search", index=True)
    provider: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    freshness: Mapped[str] = mapped_column(String(16), nullable=False, default="all")
    retrieved_facts_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    ai_reasoning: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    unverified_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    sources_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="success")
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        index=True,
    )


class MemoryVector(Base):
    """Database-backed embedding vector for semantic memory search in cloud/PostgreSQL deployments."""

    __tablename__ = "memory_vectors"

    memory_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("memory_items.id", ondelete="CASCADE"),
        primary_key=True,
    )
    category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    vector_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class SchedulerLease(Base):
    """Distributed leader lease preventing duplicate automation/WhatsApp background loops."""

    __tablename__ = "scheduler_leases"

    lease_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    holder_id: Mapped[str] = mapped_column(String(128), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )
