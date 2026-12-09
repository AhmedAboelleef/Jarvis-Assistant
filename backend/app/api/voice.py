"""Voice API endpoints: settings, catalog, auditioning, 5-sentence comparison, STT, TTS, and AI loop."""

from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.voice.service import VoiceService

router = APIRouter(prefix="/voice", tags=["Voice"])


def get_voice_service(request: Request) -> VoiceService:
    """Retrieve shared VoiceService instance from FastAPI app state."""
    return request.app.state.voice_service


class UpdateVoiceSettingsRequest(BaseModel):
    stt_engine: Optional[str] = None
    tts_engine: Optional[str] = None
    voice_id: Optional[str] = None
    voice_profile: Optional[str] = None
    language: Optional[str] = None
    speech_speed: Optional[float] = Field(default=None, ge=0.5, le=1.8)
    pitch_semitones: Optional[float] = Field(default=None, ge=-6.0, le=6.0)
    volume: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    eq_enabled: Optional[bool] = None
    input_mode: Optional[str] = None
    vad_sensitivity: Optional[float] = Field(default=None, ge=0.05, le=0.95)
    interruptible: Optional[bool] = None


class SynthesizeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=8000)
    voice_id: Optional[str] = None
    voice_profile: Optional[str] = None
    speed: Optional[float] = Field(default=None, ge=0.5, le=1.8)
    pitch_semitones: Optional[float] = Field(default=None, ge=-6.0, le=6.0)
    language: Optional[str] = None
    engine: Optional[str] = None
    eq_enabled: Optional[bool] = None


class AuditionRequest(BaseModel):
    engine: str = Field(..., min_length=1, max_length=32)
    voice_id: str = Field(..., min_length=1, max_length=128)
    text: Optional[str] = Field(default=None, max_length=1000)
    speed: Optional[float] = Field(default=None, ge=0.5, le=1.8)
    pitch_semitones: Optional[float] = Field(default=None, ge=-6.0, le=6.0)
    eq_enabled: Optional[bool] = None


class VoiceCandidate(BaseModel):
    engine: str
    voice_id: str


class CompareVoicesRequest(BaseModel):
    candidates: list[VoiceCandidate] = Field(
        default_factory=lambda: [
            VoiceCandidate(engine="kokoro", voice_id="bm_george"),
            VoiceCandidate(engine="kokoro", voice_id="bm_lewis"),
            VoiceCandidate(engine="kokoro", voice_id="bf_emma"),
            VoiceCandidate(engine="kokoro", voice_id="bf_isabella"),
        ]
    )
    sentences: Optional[list[str]] = None
    speed: Optional[float] = Field(default=None, ge=0.5, le=1.8)
    pitch_semitones: Optional[float] = Field(default=None, ge=-6.0, le=6.0)
    eq_enabled: Optional[bool] = None


class TextVoiceConverseRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=16000)
    conversation_id: Optional[str] = None
    stt_engine: str = "text_fallback"


@router.get("/settings", summary="Get voice engine settings, catalog, profiles, and availability")
def get_voice_settings(
    db: Session = Depends(get_db),
    voice_service: VoiceService = Depends(get_voice_service),
) -> dict[str, Any]:
    cfg = voice_service.get_or_init_settings(db)
    return voice_service.serialize_settings(cfg)


@router.put("/settings", summary="Update and save permanent JARVIS voice settings")
def update_voice_settings(
    payload: UpdateVoiceSettingsRequest,
    db: Session = Depends(get_db),
    voice_service: VoiceService = Depends(get_voice_service),
) -> dict[str, Any]:
    cfg = voice_service.update_settings(
        db,
        stt_engine=payload.stt_engine,
        tts_engine=payload.tts_engine,
        voice_id=payload.voice_id,
        voice_profile=payload.voice_profile,
        language=payload.language,
        speech_speed=payload.speech_speed,
        pitch_semitones=payload.pitch_semitones,
        volume=payload.volume,
        eq_enabled=payload.eq_enabled,
        input_mode=payload.input_mode,
        vad_sensitivity=payload.vad_sensitivity,
        interruptible=payload.interruptible,
    )
    return voice_service.serialize_settings(cfg)


@router.get("/engines", summary="List STT and TTS engine availability statuses")
def get_voice_engines(
    voice_service: VoiceService = Depends(get_voice_service),
) -> dict[str, Any]:
    return voice_service.list_engine_statuses()


@router.get("/catalog", summary="List all available voices across local and external TTS providers")
def get_voice_catalog(
    voice_service: VoiceService = Depends(get_voice_service),
) -> list[dict[str, Any]]:
    return voice_service.list_voice_catalog()


@router.post("/audition", summary="Audition a specific voice with unified sample text")
async def audition_voice(
    payload: AuditionRequest,
    db: Session = Depends(get_db),
    voice_service: VoiceService = Depends(get_voice_service),
) -> dict[str, Any]:
    return await voice_service.audition_voice(
        db,
        engine=payload.engine,
        voice_id=payload.voice_id,
        text=payload.text,
        speed=payload.speed,
        pitch_semitones=payload.pitch_semitones,
        eq_enabled=payload.eq_enabled,
    )


@router.post("/compare", summary="Generate the same 5 benchmark sentences across candidate voices")
async def compare_voices(
    payload: CompareVoicesRequest,
    db: Session = Depends(get_db),
    voice_service: VoiceService = Depends(get_voice_service),
) -> dict[str, Any]:
    return await voice_service.compare_voices(
        db,
        candidates=[c.model_dump() for c in payload.candidates],
        sentences=payload.sentences,
        speed=payload.speed,
        pitch_semitones=payload.pitch_semitones,
        eq_enabled=payload.eq_enabled,
    )


@router.post("/transcribe", summary="Transcribe uploaded speech audio via STT")
async def transcribe_audio(
    audio: UploadFile = File(...),
    language: Optional[str] = Form(default=None),
    engine: Optional[str] = Form(default=None),
    db: Session = Depends(get_db),
    voice_service: VoiceService = Depends(get_voice_service),
) -> dict[str, Any]:
    raw_bytes = await audio.read()
    result = await voice_service.transcribe(
        db,
        audio_bytes=raw_bytes,
        filename=audio.filename or "speech.webm",
        content_type=audio.content_type or "audio/webm",
        language_override=language,
        engine_override=engine,
    )
    return {
        "text": result.text,
        "engine": result.engine,
        "detected_language": result.detected_language,
        "duration_seconds": result.duration_seconds,
    }


@router.post("/synthesize", summary="Synthesize JARVIS speech audio from text")
async def synthesize_speech(
    payload: SynthesizeRequest,
    db: Session = Depends(get_db),
    voice_service: VoiceService = Depends(get_voice_service),
) -> Response:
    result = await voice_service.synthesize(
        db,
        text=payload.text,
        voice_id_override=payload.voice_id,
        voice_profile_override=payload.voice_profile,
        speed_override=payload.speed,
        pitch_override=payload.pitch_semitones,
        language_override=payload.language,
        engine_override=payload.engine,
        eq_override=payload.eq_enabled,
    )
    return Response(
        content=result.audio_bytes,
        media_type=result.mime_type,
        headers={
            "X-Voice-Engine": result.engine,
            "X-Voice-Name": result.voice_name,
            "X-Voice-Language": result.language,
        },
    )


@router.post("/synthesize/stream", summary="Stream sentence-level audio chunks over SSE")
async def synthesize_stream(
    payload: SynthesizeRequest,
    db: Session = Depends(get_db),
    voice_service: VoiceService = Depends(get_voice_service),
) -> StreamingResponse:
    stream = voice_service.stream_synthesize_sse(
        db,
        text=payload.text,
        engine_override=payload.engine,
        voice_id_override=payload.voice_id,
    )
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@router.post("/converse", summary="Full voice loop: Audio -> STT -> AI Brain -> TTS")
async def voice_converse(
    audio: UploadFile = File(...),
    conversation_id: Optional[str] = Form(default=None),
    language: Optional[str] = Form(default=None),
    db: Session = Depends(get_db),
    voice_service: VoiceService = Depends(get_voice_service),
) -> dict[str, Any]:
    raw_bytes = await audio.read()
    return await voice_service.converse_audio(
        db,
        audio_bytes=raw_bytes,
        filename=audio.filename or "speech.webm",
        content_type=audio.content_type or "audio/webm",
        conversation_id=conversation_id,
        language_override=language,
    )


@router.post("/converse-text", summary="Text/Browser-Speech fallback loop: Text -> AI Brain -> TTS")
async def voice_converse_text(
    payload: TextVoiceConverseRequest,
    db: Session = Depends(get_db),
    voice_service: VoiceService = Depends(get_voice_service),
) -> dict[str, Any]:
    return await voice_service.converse_text(
        db,
        transcript=payload.text,
        conversation_id=payload.conversation_id,
        stt_engine=payload.stt_engine,
    )
