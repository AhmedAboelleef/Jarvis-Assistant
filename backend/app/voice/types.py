"""Voice engine data contracts, catalog metadata, benchmark sentences, and errors."""

from dataclasses import dataclass, field
from typing import Literal, Optional

from app.core.exceptions import JarvisError

STTEngineId = Literal["faster_whisper", "groq_whisper", "openai_whisper", "browser_speech"]
TTSEngineId = Literal[
    "kokoro",
    "elevenlabs",
    "google_tts",
    "edge_tts",
    "openai_tts",
    "piper",
    "browser_tts",
]
VoiceProfileId = Literal["jarvis_british_male", "tactical_baritone", "egyptian_arabic_male"]

SUPPORTED_STT_ENGINES: tuple[STTEngineId, ...] = (
    "faster_whisper",
    "groq_whisper",
    "openai_whisper",
    "browser_speech",
)
SUPPORTED_TTS_ENGINES: tuple[TTSEngineId, ...] = (
    "kokoro",
    "elevenlabs",
    "google_tts",
    "edge_tts",
    "openai_tts",
    "piper",
    "browser_tts",
)
SUPPORTED_VOICE_PROFILES: tuple[VoiceProfileId, ...] = (
    "jarvis_british_male",
    "tactical_baritone",
    "egyptian_arabic_male",
)

AUDITION_SAMPLE_TEXT = "Good evening, sir. All systems are operating normally."

BENCHMARK_SENTENCES: tuple[str, ...] = (
    "Good evening, sir. All systems are operating normally.",
    "Certainly. Opening your requested application.",
    "Sir, your computer's memory usage is approaching its configured threshold.",
    "At once. I will take care of that.",
    "Telemetry analysis complete. No anomalies detected across primary subsystems.",
)


@dataclass(frozen=True)
class VoiceOption:
    """Metadata describing an individual voice offered by a TTS provider."""

    voice_id: str
    engine: str
    display_name: str
    accent: str
    gender: str
    tone: str
    language: str
    local: bool
    requires_api_key: bool


@dataclass
class VoiceEngineStatus:
    """Availability status for an STT or TTS engine."""

    engine: str
    kind: Literal["stt", "tts"]
    display_name: str
    available: bool
    local: bool
    status: str
    message: str
    required_setup: list[str] = field(default_factory=list)
    supports_pitch: bool = False
    supports_ssml: bool = False


@dataclass
class TranscriptionResult:
    """Result returned by an STT engine."""

    text: str
    engine: str
    detected_language: Optional[str] = None
    duration_seconds: Optional[float] = None


@dataclass
class SynthesisResult:
    """Result returned by a TTS engine."""

    audio_bytes: bytes
    mime_type: str
    engine: str
    voice_name: str
    language: str
    duration_seconds: Optional[float] = None
    sample_rate: Optional[int] = None
    dsp_applied: bool = False
    latency_ms: Optional[float] = None


class VoiceEngineError(JarvisError):
    """Structured error raised when STT or TTS fails or is unavailable."""

    def __init__(
        self,
        message: str,
        engine: str,
        error_code: str = "VOICE_ENGINE_ERROR",
        status_code: int = 503,
        unavailable: bool = False,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
            error_code=error_code,
            details={"engine": engine, "unavailable": unavailable},
        )
        self.engine = engine
        self.unavailable = unavailable
