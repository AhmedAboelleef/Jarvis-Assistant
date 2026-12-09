"""Original JARVIS-inspired British male voice profile and bilingual Arabic/English speech helpers."""

from dataclasses import dataclass
import re

ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
MARKDOWN_DECOR_RE = re.compile(r"[`*_~>#]+")


@dataclass(frozen=True)
class VoiceProfileSpec:
    """Original synthesized voice profile attributes (never cloning an actor)."""

    id: str
    label: str
    description: str
    edge_voice_en: str
    edge_voice_ar: str
    edge_pitch_hz: str
    default_rate_delta: int
    openai_voice: str


VOICE_PROFILES: dict[str, VoiceProfileSpec] = {
    "jarvis_british_male": VoiceProfileSpec(
        id="jarvis_british_male",
        label="JARVIS British Baritone (Original)",
        description="Sophisticated British male voice — calm, deep, clear pronunciation, natural pacing.",
        edge_voice_en="en-GB-RyanNeural",
        edge_voice_ar="ar-EG-ShakirNeural",
        edge_pitch_hz="-4Hz",
        default_rate_delta=-4,
        openai_voice="onyx",
    ),
    "tactical_baritone": VoiceProfileSpec(
        id="tactical_baritone",
        label="Tactical British Crisp",
        description="Measured British male voice with slightly crisper cadence for operational readouts.",
        edge_voice_en="en-GB-ThomasNeural",
        edge_voice_ar="ar-EG-ShakirNeural",
        edge_pitch_hz="-3Hz",
        default_rate_delta=0,
        openai_voice="echo",
    ),
    "egyptian_arabic_male": VoiceProfileSpec(
        id="egyptian_arabic_male",
        label="Egyptian Arabic Male",
        description="Warm, clear Egyptian Arabic male voice for primary Arabic sessions.",
        edge_voice_en="en-GB-RyanNeural",
        edge_voice_ar="ar-EG-ShakirNeural",
        edge_pitch_hz="-2Hz",
        default_rate_delta=0,
        openai_voice="onyx",
    ),
}


def contains_arabic(text: str) -> bool:
    """Return True if text contains Arabic script characters."""
    return bool(ARABIC_CHAR_RE.search(text))


def clean_text_for_speech(text: str) -> str:
    """Strip markdown symbols and links so TTS speaks naturally."""
    cleaned = MARKDOWN_LINK_RE.sub(r"\1", text)
    cleaned = MARKDOWN_DECOR_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def resolve_speech_language(text: str, requested_language: str) -> str:
    """Determine speech synthesis language from explicit setting or text script."""
    req = (requested_language or "auto").strip().lower()
    if contains_arabic(text):
        return "ar-EG"
    if req.startswith("ar"):
        return "ar-EG"
    return "en-GB"


def get_voice_profile(profile_id: str) -> VoiceProfileSpec:
    """Return VoiceProfileSpec with safe fallback to jarvis_british_male."""
    return VOICE_PROFILES.get(profile_id, VOICE_PROFILES["jarvis_british_male"])
