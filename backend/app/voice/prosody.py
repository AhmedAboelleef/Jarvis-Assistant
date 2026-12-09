"""Context-aware prosody, natural sentence segmentation, and SSML builder for JARVIS."""

from dataclasses import dataclass
import html
import re

from app.voice.personality import clean_text_for_speech

SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?؟])\s+")
CONFIRMATION_PREFIX_RE = re.compile(
    r"^(?:certainly|at once|very well|understood|right away|of course|indeed|good evening|good morning|good afternoon)\b",
    re.IGNORECASE,
)
ALERT_RE = re.compile(
    r"\b(?:warning|alert|critical|threshold|exceeded|error|failed|offline|unreachable|anomaly)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ProsodySegment:
    """Single sentence/clause with calibrated delivery pacing and trailing pause."""

    text: str
    rate_multiplier: float
    pause_after_ms: int
    emphasis: str  # "calm_confirmation" | "deliberate_alert" | "question" | "normal"


def split_sentences_for_prosody(text: str) -> list[ProsodySegment]:
    """Break text into natural sentences with context-aware speed and inter-sentence pauses."""
    cleaned = clean_text_for_speech(text)
    if not cleaned:
        return []

    raw_parts = [p.strip() for p in SENTENCE_SPLIT_RE.split(cleaned) if p.strip()]
    if not raw_parts:
        raw_parts = [cleaned]

    segments: list[ProsodySegment] = []
    for idx, part in enumerate(raw_parts):
        is_last = idx == len(raw_parts) - 1

        if CONFIRMATION_PREFIX_RE.search(part) and len(part) <= 45:
            rate_mult = 0.97
            pause_ms = 240
            emphasis = "calm_confirmation"
        elif ALERT_RE.search(part):
            rate_mult = 0.93
            pause_ms = 230
            emphasis = "deliberate_alert"
        elif part.endswith(("?", "؟")):
            rate_mult = 1.01
            pause_ms = 210
            emphasis = "question"
        else:
            rate_mult = 1.0
            pause_ms = 185
            emphasis = "normal"

        if is_last:
            pause_ms = 40

        segments.append(
            ProsodySegment(
                text=part,
                rate_multiplier=rate_mult,
                pause_after_ms=pause_ms,
                emphasis=emphasis,
            )
        )
    return segments


def build_ssml_markup(
    text: str,
    *,
    base_speed: float = 0.95,
    pitch_semitones: float = -0.5,
) -> str:
    """Build clean W3C SSML with natural pauses and prosody for SSML-capable engines."""
    segments = split_sentences_for_prosody(text)
    if not segments:
        return "<speak></speak>"

    pitch_str = f"{pitch_semitones:+.1f}st"
    parts: list[str] = ["<speak>"]
    for seg in segments:
        effective_rate = max(0.55, min(1.8, base_speed * seg.rate_multiplier))
        rate_pct = f"{int(round(effective_rate * 100))}%"
        escaped = html.escape(seg.text)
        # Add subtle natural pause after introductory commas (e.g. "Good evening, sir.")
        escaped = re.sub(r",\s+", ', <break time="110ms"/> ', escaped, count=1)
        parts.append(f'<prosody rate="{rate_pct}" pitch="{pitch_str}">{escaped}</prosody>')
        if seg.pause_after_ms > 50:
            parts.append(f'<break time="{seg.pause_after_ms}ms"/>')
    parts.append("</speak>")
    return "".join(parts)
