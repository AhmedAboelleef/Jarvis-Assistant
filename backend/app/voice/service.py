"""VoiceService orchestrator: voice catalog, auditioning, 5-sentence comparison, STT/TTS routing, and AI voice loop."""

import base64
from collections.abc import AsyncIterator
from dataclasses import asdict
from datetime import datetime, timezone
import json
import logging
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.ai.service import AIService
from app.core.config import Settings
from app.core.exceptions import JarvisError
from app.db.models import VoiceSettings
from app.voice.personality import VOICE_PROFILES, contains_arabic
from app.voice.prosody import split_sentences_for_prosody
from app.voice.stt import BaseSTTEngine, FasterWhisperSTT, OpenAICompatWhisperSTT
from app.voice.tts import (
    BaseTTSEngine,
    EdgeNeuralTTS,
    ElevenLabsTTS,
    GoogleCloudTTS,
    KokoroTTS,
    OpenAICloudTTS,
    PiperTTS,
    VOICE_CATALOG,
)
from app.voice.types import (
    AUDITION_SAMPLE_TEXT,
    BENCHMARK_SENTENCES,
    SUPPORTED_STT_ENGINES,
    SUPPORTED_TTS_ENGINES,
    SUPPORTED_VOICE_PROFILES,
    SynthesisResult,
    TranscriptionResult,
    VoiceEngineError,
    VoiceEngineStatus,
)

logger = logging.getLogger("jarvis.voice")


class VoiceService:
    """Manages STT, multi-engine TTS, Voice Audition Studio, and end-to-end voice conversations."""

    def __init__(self, settings: Settings, ai_service: AIService) -> None:
        self._settings = settings
        self._ai_service = ai_service

        self._stt_engines: dict[str, BaseSTTEngine] = {
            "faster_whisper": FasterWhisperSTT(settings),
            "groq_whisper": OpenAICompatWhisperSTT(
                engine_id="groq_whisper",
                display_name="Groq Whisper API",
                api_key=settings.groq_api_key,
                base_url=settings.groq_base_url,
                model=settings.groq_whisper_model,
                env_var="GROQ_API_KEY",
            ),
            "openai_whisper": OpenAICompatWhisperSTT(
                engine_id="openai_whisper",
                display_name="OpenAI Whisper API",
                api_key=settings.openai_api_key,
                base_url=settings.openai_base_url,
                model="whisper-1",
                env_var="OPENAI_API_KEY",
            ),
        }

        self._tts_engines: dict[str, BaseTTSEngine] = {
            "kokoro": KokoroTTS(settings),
            "elevenlabs": ElevenLabsTTS(settings),
            "google_tts": GoogleCloudTTS(settings),
            "edge_tts": EdgeNeuralTTS(),
            "openai_tts": OpenAICloudTTS(settings),
            "piper": PiperTTS(settings),
        }

    async def close(self) -> None:
        """Cleanly shut down persistent TTS workers (e.g. Kokoro ONNX)."""
        for engine in self._tts_engines.values():
            await engine.close()

    def get_or_init_settings(self, db: Session) -> VoiceSettings:
        """Fetch persisted voice settings, seeding from .env defaults if absent."""
        cfg = db.get(VoiceSettings, 1)
        if cfg is None:
            default_stt = self._settings.voice_default_stt_engine.strip().lower()
            if default_stt not in SUPPORTED_STT_ENGINES:
                default_stt = "faster_whisper"
            default_tts = self._settings.voice_default_tts_engine.strip().lower()
            if default_tts not in SUPPORTED_TTS_ENGINES:
                default_tts = "kokoro"

            if self._settings.is_cloud_mode:
                # Cloud deployments must never depend on local Kokoro/faster-whisper model weights
                if default_stt == "faster_whisper":
                    if self._settings.groq_api_key.strip():
                        default_stt = "groq_whisper"
                    elif self._settings.openai_api_key.strip():
                        default_stt = "openai_whisper"
                    else:
                        default_stt = "browser_speech"
                if default_tts == "kokoro":
                    default_tts = "edge_tts"
            default_voice_id = self._settings.voice_default_id.strip() or "bm_george"
            default_profile = self._settings.voice_default_profile.strip().lower()
            if default_profile not in SUPPORTED_VOICE_PROFILES:
                default_profile = "jarvis_british_male"

            cfg = VoiceSettings(
                id=1,
                stt_engine=default_stt,
                tts_engine=default_tts,
                voice_id=default_voice_id,
                voice_profile=default_profile,
                language="auto",
                speech_speed=0.95,
                pitch_semitones=-0.5,
                volume=0.9,
                eq_enabled=True,
                input_mode="push_to_talk",
                vad_sensitivity=0.35,
                interruptible=True,
            )
            db.add(cfg)
            db.commit()
            db.refresh(cfg)
        return cfg

    def update_settings(
        self,
        db: Session,
        *,
        stt_engine: Optional[str] = None,
        tts_engine: Optional[str] = None,
        voice_id: Optional[str] = None,
        voice_profile: Optional[str] = None,
        language: Optional[str] = None,
        speech_speed: Optional[float] = None,
        pitch_semitones: Optional[float] = None,
        volume: Optional[float] = None,
        eq_enabled: Optional[bool] = None,
        input_mode: Optional[str] = None,
        vad_sensitivity: Optional[float] = None,
        interruptible: Optional[bool] = None,
    ) -> VoiceSettings:
        """Validate and persist voice engine, studio voice selection, and prosody settings."""
        cfg = self.get_or_init_settings(db)

        if stt_engine is not None:
            clean = stt_engine.strip().lower()
            if clean not in SUPPORTED_STT_ENGINES:
                raise JarvisError(f"Unsupported STT engine '{stt_engine}'", status_code=422)
            cfg.stt_engine = clean

        if tts_engine is not None:
            clean = tts_engine.strip().lower()
            if clean not in SUPPORTED_TTS_ENGINES:
                raise JarvisError(f"Unsupported TTS engine '{tts_engine}'", status_code=422)
            cfg.tts_engine = clean

        if voice_id is not None and voice_id.strip():
            cfg.voice_id = voice_id.strip()[:128]

        if voice_profile is not None:
            clean = voice_profile.strip().lower()
            if clean not in SUPPORTED_VOICE_PROFILES:
                raise JarvisError(f"Unsupported voice profile '{voice_profile}'", status_code=422)
            cfg.voice_profile = clean

        if language is not None:
            cfg.language = language.strip() or "auto"

        if speech_speed is not None:
            cfg.speech_speed = max(0.5, min(1.8, float(speech_speed)))

        if pitch_semitones is not None:
            cfg.pitch_semitones = max(-6.0, min(6.0, float(pitch_semitones)))

        if volume is not None:
            cfg.volume = max(0.0, min(1.0, float(volume)))

        if eq_enabled is not None:
            cfg.eq_enabled = bool(eq_enabled)

        if input_mode is not None:
            clean_mode = input_mode.strip().lower()
            if clean_mode not in ("push_to_talk", "vad"):
                raise JarvisError("input_mode must be 'push_to_talk' or 'vad'", status_code=422)
            cfg.input_mode = clean_mode

        if vad_sensitivity is not None:
            cfg.vad_sensitivity = max(0.05, min(0.95, float(vad_sensitivity)))

        if interruptible is not None:
            cfg.interruptible = bool(interruptible)

        cfg.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(cfg)
        return cfg

    def list_engine_statuses(self) -> dict[str, list[dict[str, Any]]]:
        """Return availability statuses for all STT and TTS engines."""
        stt_list = [asdict(eng.status()) for eng in self._stt_engines.values()]
        stt_list.append(
            asdict(
                VoiceEngineStatus(
                    engine="browser_speech",
                    kind="stt",
                    display_name="Browser Web Speech API",
                    available=True,
                    local=False,
                    status="client_side",
                    message="Uses browser built-in SpeechRecognition when supported (Chrome/Edge).",
                )
            )
        )

        tts_list = [asdict(eng.status()) for eng in self._tts_engines.values()]
        tts_list.append(
            asdict(
                VoiceEngineStatus(
                    engine="browser_tts",
                    kind="tts",
                    display_name="Browser SpeechSynthesis",
                    available=True,
                    local=True,
                    status="client_side",
                    message="Uses browser local speechSynthesis fallback when server audio is unavailable.",
                    supports_pitch=True,
                )
            )
        )
        return {"stt": stt_list, "tts": tts_list}

    def list_voice_catalog(self) -> list[dict[str, Any]]:
        """Return every voice option enriched with live engine availability and API requirements."""
        statuses = {e["engine"]: e for e in self.list_engine_statuses()["tts"]}
        catalog: list[dict[str, Any]] = []
        for opt in VOICE_CATALOG:
            eng_status = statuses.get(opt.engine, {})
            catalog.append(
                {
                    "voice_id": opt.voice_id,
                    "engine": opt.engine,
                    "display_name": opt.display_name,
                    "accent": opt.accent,
                    "gender": opt.gender,
                    "tone": opt.tone,
                    "language": opt.language,
                    "local": opt.local,
                    "requires_api_key": opt.requires_api_key,
                    "available": bool(eng_status.get("available", False)),
                    "status": eng_status.get("status", "unknown"),
                    "status_message": eng_status.get("message", ""),
                    "required_setup": eng_status.get("required_setup", []),
                    "supports_pitch": bool(eng_status.get("supports_pitch", False)),
                    "supports_ssml": bool(eng_status.get("supports_ssml", False)),
                }
            )
        return catalog

    def serialize_settings(self, cfg: VoiceSettings) -> dict[str, Any]:
        return {
            "stt_engine": cfg.stt_engine,
            "tts_engine": cfg.tts_engine,
            "voice_id": cfg.voice_id,
            "voice_profile": cfg.voice_profile,
            "language": cfg.language,
            "speech_speed": cfg.speech_speed,
            "pitch_semitones": cfg.pitch_semitones,
            "volume": cfg.volume,
            "eq_enabled": cfg.eq_enabled,
            "input_mode": cfg.input_mode,
            "vad_sensitivity": cfg.vad_sensitivity,
            "interruptible": cfg.interruptible,
            "updated_at": cfg.updated_at.isoformat(),
            "engines": self.list_engine_statuses(),
            "catalog": self.list_voice_catalog(),
            "audition_sample_text": AUDITION_SAMPLE_TEXT,
            "benchmark_sentences": list(BENCHMARK_SENTENCES),
            "profiles": [
                {
                    "id": p.id,
                    "label": p.label,
                    "description": p.description,
                }
                for p in VOICE_PROFILES.values()
            ],
        }

    async def transcribe(
        self,
        db: Session,
        *,
        audio_bytes: bytes,
        filename: str,
        content_type: str,
        language_override: Optional[str] = None,
        engine_override: Optional[str] = None,
    ) -> TranscriptionResult:
        """Transcribe audio using configured STT engine with fallback to ready STT engines."""
        if not audio_bytes:
            raise VoiceEngineError("Uploaded audio is empty", engine="stt", status_code=422)

        cfg = self.get_or_init_settings(db)
        target_lang = language_override or cfg.language
        primary_id = (engine_override or cfg.stt_engine).strip().lower()

        if primary_id == "browser_speech":
            primary_id = "faster_whisper"

        ordered_ids = [primary_id] + [
            eid for eid in ("faster_whisper", "groq_whisper", "openai_whisper") if eid != primary_id
        ]

        errors: list[str] = []
        for eid in ordered_ids:
            engine = self._stt_engines.get(eid)
            if engine is None:
                continue
            status = engine.status()
            if not status.available:
                errors.append(f"{eid}: {status.message}")
                continue
            try:
                return await engine.transcribe(audio_bytes, filename, content_type, target_lang)
            except VoiceEngineError as exc:
                logger.warning("STT engine %s failed: %s", eid, exc.message)
                errors.append(f"{eid}: {exc.message}")

        raise VoiceEngineError(
            message=(
                "No server STT engine is currently available. "
                "Use the text fallback input or Browser Speech Recognition, or configure GROQ_API_KEY / OPENAI_API_KEY / WHISPER_CLI_PATH. "
                f"Details: {' | '.join(errors)}"
            ),
            engine=primary_id,
            error_code="STT_UNAVAILABLE",
            status_code=503,
            unavailable=True,
        )

    async def synthesize(
        self,
        db: Session,
        *,
        text: str,
        voice_id_override: Optional[str] = None,
        voice_profile_override: Optional[str] = None,
        speed_override: Optional[float] = None,
        pitch_override: Optional[float] = None,
        language_override: Optional[str] = None,
        engine_override: Optional[str] = None,
        eq_override: Optional[bool] = None,
        allow_fallback: bool = True,
    ) -> SynthesisResult:
        """Synthesize spoken audio using configured TTS engine with Arabic-aware routing & fallback."""
        cfg = self.get_or_init_settings(db)
        chosen_voice_id = voice_id_override or cfg.voice_id
        profile = voice_profile_override or cfg.voice_profile
        speed = speed_override if speed_override is not None else cfg.speech_speed
        pitch = pitch_override if pitch_override is not None else cfg.pitch_semitones
        eq = eq_override if eq_override is not None else cfg.eq_enabled
        lang = language_override or cfg.language
        primary_id = (engine_override or cfg.tts_engine).strip().lower()

        if primary_id == "browser_tts":
            raise VoiceEngineError(
                "Client-side browser_tts selected; synthesize on browser.",
                engine="browser_tts",
                error_code="CLIENT_TTS_SELECTED",
                status_code=400,
            )

        is_arabic_text = contains_arabic(text)
        # Never force Kokoro English voice on Arabic responses; route Arabic to Arabic-capable engine
        if is_arabic_text and primary_id in ("kokoro", "piper") and allow_fallback:
            ordered_ids = ["edge_tts", "google_tts", "elevenlabs", "openai_tts"]
        elif allow_fallback:
            ordered_ids = [primary_id] + [
                eid
                for eid in ("kokoro", "edge_tts", "elevenlabs", "google_tts", "openai_tts", "piper")
                if eid != primary_id
            ]
        else:
            ordered_ids = [primary_id]

        errors: list[str] = []
        for eid in ordered_ids:
            engine = self._tts_engines.get(eid)
            if engine is None:
                continue
            status = engine.status()
            if not status.available:
                errors.append(f"{eid}: {status.message}")
                continue
            try:
                return await engine.synthesize(
                    text=text,
                    voice_id=chosen_voice_id if eid == primary_id or not allow_fallback else None,
                    voice_profile=profile,
                    speed=speed,
                    pitch_semitones=pitch,
                    language=lang,
                    eq_enabled=eq,
                )
            except VoiceEngineError as exc:
                logger.warning("TTS engine %s failed: %s", eid, exc.message)
                errors.append(f"{eid}: {exc.message}")

        raise VoiceEngineError(
            message=f"TTS synthesis unavailable. Details: {' | '.join(errors)}",
            engine=primary_id,
            error_code="TTS_UNAVAILABLE",
            status_code=503,
            unavailable=True,
        )

    async def audition_voice(
        self,
        db: Session,
        *,
        engine: str,
        voice_id: str,
        text: Optional[str] = None,
        speed: Optional[float] = None,
        pitch_semitones: Optional[float] = None,
        eq_enabled: Optional[bool] = None,
    ) -> dict[str, Any]:
        """Audition a specific voice/provider strictly without faking or silent fallback."""
        sample_text = (text or AUDITION_SAMPLE_TEXT).strip()
        synth = await self.synthesize(
            db,
            text=sample_text,
            engine_override=engine,
            voice_id_override=voice_id,
            speed_override=speed,
            pitch_override=pitch_semitones,
            eq_override=eq_enabled,
            allow_fallback=False,
        )
        return {
            "engine": synth.engine,
            "voice_id": synth.voice_name,
            "sample_text": sample_text,
            "mime_type": synth.mime_type,
            "audio_base64": base64.b64encode(synth.audio_bytes).decode("ascii"),
            "duration_seconds": synth.duration_seconds,
            "sample_rate": synth.sample_rate,
            "dsp_applied": synth.dsp_applied,
            "latency_ms": synth.latency_ms,
        }

    async def compare_voices(
        self,
        db: Session,
        *,
        candidates: list[dict[str, str]],
        sentences: Optional[list[str]] = None,
        speed: Optional[float] = None,
        pitch_semitones: Optional[float] = None,
        eq_enabled: Optional[bool] = None,
    ) -> dict[str, Any]:
        """Generate the same 5 benchmark sentences across multiple voices for direct side-by-side auditioning."""
        test_sentences = sentences or list(BENCHMARK_SENTENCES)
        results: list[dict[str, Any]] = []

        for cand in candidates:
            eng = str(cand.get("engine", "kokoro")).strip().lower()
            vid = str(cand.get("voice_id", "bm_george")).strip()
            samples: list[dict[str, Any]] = []
            latencies: list[float] = []
            error_msg: Optional[str] = None

            for sentence in test_sentences:
                try:
                    preview = await self.audition_voice(
                        db,
                        engine=eng,
                        voice_id=vid,
                        text=sentence,
                        speed=speed,
                        pitch_semitones=pitch_semitones,
                        eq_enabled=eq_enabled,
                    )
                    if preview.get("latency_ms") is not None:
                        latencies.append(float(preview["latency_ms"]))
                    samples.append(preview)
                except VoiceEngineError as exc:
                    error_msg = exc.message
                    break

            avg_latency = round(sum(latencies) / len(latencies), 1) if latencies else None
            results.append(
                {
                    "engine": eng,
                    "voice_id": vid,
                    "available": error_msg is None and len(samples) == len(test_sentences),
                    "error": error_msg,
                    "avg_latency_ms": avg_latency,
                    "samples": samples,
                }
            )

        return {
            "sentences": test_sentences,
            "candidates": results,
        }

    async def stream_synthesize_sse(
        self,
        db: Session,
        *,
        text: str,
        engine_override: Optional[str] = None,
        voice_id_override: Optional[str] = None,
    ) -> AsyncIterator[str]:
        """Stream sentence-level audio chunks over SSE for smooth low-latency playback."""
        segments = split_sentences_for_prosody(text)
        if not segments:
            yield f"event: error\ndata: {json.dumps({'message': 'No speakable text provided'})}\n\n"
            return

        total = len(segments)
        for idx, seg in enumerate(segments):
            try:
                synth = await self.synthesize(
                    db,
                    text=seg.text,
                    engine_override=engine_override,
                    voice_id_override=voice_id_override,
                )
                payload = {
                    "index": idx,
                    "total": total,
                    "text": seg.text,
                    "engine": synth.engine,
                    "voice_name": synth.voice_name,
                    "mime_type": synth.mime_type,
                    "audio_base64": base64.b64encode(synth.audio_bytes).decode("ascii"),
                    "duration_seconds": synth.duration_seconds,
                    "latency_ms": synth.latency_ms,
                }
                yield f"event: chunk\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
            except VoiceEngineError as exc:
                yield f"event: error\ndata: {json.dumps({'message': exc.message, 'engine': exc.engine})}\n\n"
                return

        yield f"event: done\ndata: {json.dumps({'total': total})}\n\n"

    async def converse_audio(
        self,
        db: Session,
        *,
        audio_bytes: bytes,
        filename: str,
        content_type: str,
        conversation_id: Optional[str] = None,
        language_override: Optional[str] = None,
    ) -> dict[str, Any]:
        """Full voice conversation loop: audio -> STT -> AI Brain -> TTS."""
        stt_result = await self.transcribe(
            db,
            audio_bytes=audio_bytes,
            filename=filename,
            content_type=content_type,
            language_override=language_override,
        )
        if not stt_result.text.strip():
            raise VoiceEngineError(
                "No speech detected in audio recording.",
                engine=stt_result.engine,
                error_code="EMPTY_TRANSCRIPT",
                status_code=422,
            )

        return await self.converse_text(
            db,
            transcript=stt_result.text,
            conversation_id=conversation_id,
            stt_engine=stt_result.engine,
            detected_language=stt_result.detected_language,
        )

    async def converse_text(
        self,
        db: Session,
        *,
        transcript: str,
        conversation_id: Optional[str] = None,
        stt_engine: str = "text_fallback",
        detected_language: Optional[str] = None,
    ) -> dict[str, Any]:
        """Run AI turn from transcript/text fallback and synthesize spoken response."""
        ai_result = await self._ai_service.chat(
            db,
            message=transcript,
            conversation_id=conversation_id,
        )

        cfg = self.get_or_init_settings(db)
        audio_b64: Optional[str] = None
        audio_mime: Optional[str] = None
        tts_engine_used: Optional[str] = None
        voice_name: Optional[str] = None
        tts_error: Optional[str] = None
        duration_seconds: Optional[float] = None
        latency_ms: Optional[float] = None

        if cfg.tts_engine == "browser_tts":
            tts_engine_used = "browser_tts"
        else:
            try:
                synth = await self.synthesize(db, text=ai_result["content"])
                audio_b64 = base64.b64encode(synth.audio_bytes).decode("ascii")
                audio_mime = synth.mime_type
                tts_engine_used = synth.engine
                voice_name = synth.voice_name
                duration_seconds = synth.duration_seconds
                latency_ms = synth.latency_ms
            except VoiceEngineError as exc:
                tts_error = exc.message

        return {
            "transcript": transcript,
            "stt_engine": stt_engine,
            "detected_language": detected_language,
            "conversation_id": ai_result["conversation_id"],
            "message_id": ai_result["message_id"],
            "response_text": ai_result["content"],
            "ai_provider": ai_result["provider"],
            "ai_model": ai_result["model"],
            "tool_events": ai_result["tool_events"],
            "usage": ai_result["usage"],
            "tts_engine": tts_engine_used,
            "voice_name": voice_name,
            "audio_base64": audio_b64,
            "audio_mime_type": audio_mime,
            "duration_seconds": duration_seconds,
            "latency_ms": latency_ms,
            "tts_error": tts_error,
        }
