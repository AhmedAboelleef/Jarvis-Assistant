"""Tests for Phase 5 Voice Engine: STT, TTS, voice personality, settings, and full AI voice loop."""

import base64
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from app.ai.types import AIResponse, TokenUsage
from app.core.config import PROJECT_ROOT, Settings
from app.main import create_app
from app.voice.audio_dsp import process_and_stitch_wav_segments
from app.voice.personality import (
    clean_text_for_speech,
    get_voice_profile,
    resolve_speech_language,
)
from app.voice.prosody import build_ssml_markup, split_sentences_for_prosody
from app.voice.types import (
    BENCHMARK_SENTENCES,
    SynthesisResult,
    TranscriptionResult,
)
import numpy as np


def _make_settings(tmp_path: Path) -> Settings:
    db_file = tmp_path / "voice_test.db"
    vec_file = tmp_path / "voice_vectors.db"
    log_file = tmp_path / "voice_test.log"
    return Settings(
        APP_NAME="JARVIS-Voice-Test",
        APP_ENV="test",
        DEBUG=True,
        LOG_FILE=str(log_file),
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        MEMORY_VECTOR_DB_PATH=str(vec_file),
        GROQ_API_KEY="test-groq-key",
        AI_DEFAULT_PROVIDER="groq",
        VOICE_DEFAULT_STT_ENGINE="groq_whisper",
        VOICE_DEFAULT_TTS_ENGINE="edge_tts",
        VOICE_DEFAULT_ID="bm_george",
        VOICE_DEFAULT_PROFILE="jarvis_british_male",
    )


def test_voice_personality_and_bilingual_routing() -> None:
    profile = get_voice_profile("jarvis_british_male")
    assert profile.edge_voice_en == "en-GB-RyanNeural"
    assert profile.edge_voice_ar == "ar-EG-ShakirNeural"
    assert resolve_speech_language("Systems nominal.", "auto") == "en-GB"
    assert resolve_speech_language("أهلاً بك يا فندم، كله تمام.", "auto") == "ar-EG"
    assert clean_text_for_speech("**Hello** [world](https://example.com)!") == "Hello world!"


def test_voice_settings_persistence_and_engine_diagnostics(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    app = create_app(settings_override=settings)

    with TestClient(app) as client:
        res = client.get("/api/v1/voice/settings")
        assert res.status_code == 200
        cfg = res.json()
        assert cfg["voice_profile"] == "jarvis_british_male"
        assert cfg["voice_id"] == "bm_george"
        assert cfg["pitch_semitones"] == -0.5
        assert cfg["eq_enabled"] is True
        assert cfg["speech_speed"] == 0.95
        assert cfg["volume"] == 0.9
        assert cfg["interruptible"] is True
        assert len(cfg["engines"]["stt"]) == 4
        assert len(cfg["engines"]["tts"]) == 7
        assert len(cfg["benchmark_sentences"]) == 5

        catalog = client.get("/api/v1/voice/catalog").json()
        voice_ids = {(item["engine"], item["voice_id"]) for item in catalog}
        for british_cand in ("bm_george", "bm_lewis", "bf_emma", "bf_isabella"):
            assert ("kokoro", british_cand) in voice_ids

        upd = client.put(
            "/api/v1/voice/settings",
            json={
                "stt_engine": "groq_whisper",
                "tts_engine": "kokoro",
                "voice_id": "bm_lewis",
                "language": "ar-EG",
                "speech_speed": 1.05,
                "pitch_semitones": -1.0,
                "volume": 0.8,
                "eq_enabled": False,
                "input_mode": "vad",
                "vad_sensitivity": 0.6,
                "interruptible": True,
            },
        )
        assert upd.status_code == 200
        updated = upd.json()
        assert updated["tts_engine"] == "kokoro"
        assert updated["voice_id"] == "bm_lewis"
        assert updated["pitch_semitones"] == -1.0
        assert updated["eq_enabled"] is False
        assert updated["language"] == "ar-EG"
        assert updated["speech_speed"] == 1.05
        assert updated["volume"] == 0.8
        assert updated["input_mode"] == "vad"


def test_stt_unavailable_returns_clear_error_when_unconfigured(tmp_path: Path) -> None:
    db_file = tmp_path / "no_stt.db"
    settings = Settings(
        LOG_FILE=str(tmp_path / "no_stt.log"),
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        MEMORY_VECTOR_DB_PATH=str(tmp_path / "no_stt_vec.db"),
        GROQ_API_KEY="",
        OPENAI_API_KEY="",
        VOICE_DEFAULT_STT_ENGINE="faster_whisper",
    )
    app = create_app(settings_override=settings)

    with TestClient(app) as client:
        res = client.post(
            "/api/v1/voice/transcribe",
            files={"audio": ("sample.webm", b"RIFFdummybytes", "audio/webm")},
        )
        assert res.status_code == 503
        assert res.json()["error"]["code"] == "STT_UNAVAILABLE"


def test_groq_whisper_stt_via_mock_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _make_settings(tmp_path)
    app = create_app(settings_override=settings)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/audio/transcriptions")
        return httpx.Response(
            200,
            json={
                "text": "ازيك يا جارفيس، شيك على حالة النظام",
                "language": "ar",
                "duration": 2.4,
            },
        )

    transport = httpx.MockTransport(handler)
    real_client = httpx.AsyncClient

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", patched_client)

    with TestClient(app) as client:
        res = client.post(
            "/api/v1/voice/transcribe",
            files={"audio": ("egyptian.webm", b"fake-audio-bytes", "audio/webm")},
            data={"language": "ar-EG"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["engine"] == "groq_whisper"
        assert "ازيك يا جارفيس" in data["text"]
        assert data["detected_language"] == "ar"


def test_full_voice_conversation_cycle_and_text_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _make_settings(tmp_path)
    app = create_app(settings_override=settings)

    async def fake_transcribe(*args, **kwargs) -> TranscriptionResult:
        return TranscriptionResult(
            text="Good evening JARVIS, status report.",
            engine="groq_whisper",
            detected_language="en",
            duration_seconds=1.8,
        )

    async def fake_ai_chat(messages, model, **kwargs) -> AIResponse:
        return AIResponse(
            content="Good evening, sir. All systems are operating nominally.",
            provider="groq",
            model=model,
            usage=TokenUsage(prompt_tokens=18, completion_tokens=11, total_tokens=29),
        )

    async def fake_synthesize(text, **kwargs):
        return SynthesisResult(
            audio_bytes=b"ID3-fake-mp3-audio-bytes",
            mime_type="audio/mpeg",
            engine="edge_tts",
            voice_name="en-GB-RyanNeural",
            language="en-GB",
        )

    monkeypatch.setattr(app.state.voice_service._stt_engines["groq_whisper"], "transcribe", fake_transcribe)
    monkeypatch.setattr(app.state.ai_service.providers["groq"], "chat", fake_ai_chat)
    monkeypatch.setattr(app.state.voice_service._tts_engines["edge_tts"], "synthesize", fake_synthesize)

    with TestClient(app) as client:
        # 1. Full Audio -> STT -> AI -> TTS cycle
        converse = client.post(
            "/api/v1/voice/converse",
            files={"audio": ("voice.webm", b"0123456789abcdef", "audio/webm")},
        )
        assert converse.status_code == 200
        payload = converse.json()
        assert payload["transcript"] == "Good evening JARVIS, status report."
        assert payload["stt_engine"] == "groq_whisper"
        assert payload["ai_provider"] == "groq"
        assert "operating nominally" in payload["response_text"]
        assert payload["tts_engine"] == "edge_tts"
        assert payload["voice_name"] == "en-GB-RyanNeural"
        assert base64.b64decode(payload["audio_base64"]) == b"ID3-fake-mp3-audio-bytes"

        # 2. Direct /synthesize endpoint
        synth_res = client.post("/api/v1/voice/synthesize", json={"text": "Systems ready."})
        assert synth_res.status_code == 200
        assert synth_res.content == b"ID3-fake-mp3-audio-bytes"
        assert synth_res.headers["X-Voice-Name"] == "en-GB-RyanNeural"

        # 3. Text fallback endpoint (/converse-text) preserving conversation_id
        fallback_res = client.post(
            "/api/v1/voice/converse-text",
            json={"text": "تمام يا جارفيس", "conversation_id": payload["conversation_id"]},
        )
        assert fallback_res.status_code == 200
        assert fallback_res.json()["conversation_id"] == payload["conversation_id"]
        assert fallback_res.json()["stt_engine"] == "text_fallback"


def test_prosody_ssml_and_dsp_audio_pipeline() -> None:
    segments = split_sentences_for_prosody(
        "Good evening, sir. Your memory usage is approaching its threshold. All systems nominal."
    )
    assert len(segments) == 3
    assert segments[0].emphasis == "calm_confirmation"
    assert segments[1].emphasis == "deliberate_alert"
    assert segments[1].rate_multiplier < segments[2].rate_multiplier

    ssml = build_ssml_markup("Certainly. All systems are operating normally.", base_speed=0.95, pitch_semitones=-1.0)
    assert ssml.startswith("<speak>") and ssml.endswith("</speak>")
    assert '<break time="240ms"/>' in ssml
    assert 'pitch="-1.0st"' in ssml

    # Test real numpy/scipy/soundfile DSP normalization + segment stitching
    t = np.linspace(0, 0.25, 6000, endpoint=False, dtype=np.float32)
    tone = 0.05 * np.sin(2 * np.pi * 220 * t).astype(np.float32)
    wav_bytes, out_sr, duration_sec = process_and_stitch_wav_segments(
        [(tone, 24000, 150), (tone, 24000, 0)],
        eq_enabled=True,
    )
    assert wav_bytes[:4] == b"RIFF"
    assert out_sr == 24000
    assert 0.55 <= duration_sec <= 0.75


def test_audition_compare_premium_providers_and_arabic_routing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "rebuild.db"
    settings = Settings(
        LOG_FILE=str(tmp_path / "rebuild.log"),
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        MEMORY_VECTOR_DB_PATH=str(tmp_path / "rebuild_vec.db"),
        ELEVENLABS_API_KEY="",
        GOOGLE_TTS_API_KEY="",
    )
    app = create_app(settings_override=settings)

    with TestClient(app) as client:
        # 1. Unconfigured external provider audition must fail honestly (no fake audio)
        unconf = client.post(
            "/api/v1/voice/audition",
            json={"engine": "elevenlabs", "voice_id": "JBFqnCBsd6RMkjVDRZzb"},
        )
        assert unconf.status_code == 503
        assert unconf.json()["error"]["code"] == "TTS_UNAVAILABLE"
        assert "ELEVENLABS_API_KEY" in unconf.json()["error"]["message"]

        # 2. Mock Kokoro synthesis & verify audition + 5-sentence comparison
        async def fake_kokoro(text, voice_id=None, **kwargs):
            return SynthesisResult(
                audio_bytes=b"RIFFfakewav",
                mime_type="audio/wav",
                engine="kokoro",
                voice_name=voice_id or "bm_george",
                language="en-GB",
                duration_seconds=2.5,
                sample_rate=24000,
                dsp_applied=True,
                latency_ms=42.0,
            )

        monkeypatch.setattr(app.state.voice_service._tts_engines["kokoro"], "synthesize", fake_kokoro)
        monkeypatch.setattr(
            app.state.voice_service._tts_engines["kokoro"],
            "status",
            lambda: app.state.voice_service._tts_engines["edge_tts"].status(),
        )

        aud = client.post(
            "/api/v1/voice/audition",
            json={"engine": "kokoro", "voice_id": "bm_lewis"},
        )
        assert aud.status_code == 200
        assert aud.json()["voice_id"] == "bm_lewis"
        assert aud.json()["dsp_applied"] is True

        comp = client.post(
            "/api/v1/voice/compare",
            json={
                "candidates": [
                    {"engine": "kokoro", "voice_id": "bm_george"},
                    {"engine": "kokoro", "voice_id": "bm_lewis"},
                ]
            },
        )
        assert comp.status_code == 200
        comp_data = comp.json()
        assert len(comp_data["sentences"]) == 5
        assert len(comp_data["candidates"]) == 2
        assert len(comp_data["candidates"][0]["samples"]) == 5
        assert comp_data["candidates"][1]["voice_id"] == "bm_lewis"

        # 3. Arabic text when tts_engine='kokoro' must route automatically to Arabic-capable engine
        async def fake_edge_ar(text, **kwargs):
            return SynthesisResult(
                audio_bytes=b"ID3arabic",
                mime_type="audio/mpeg",
                engine="edge_tts",
                voice_name="ar-EG-ShakirNeural",
                language="ar-EG",
            )

        monkeypatch.setattr(app.state.voice_service._tts_engines["edge_tts"], "synthesize", fake_edge_ar)
        client.put("/api/v1/voice/settings", json={"tts_engine": "kokoro"})
        ar_synth = client.post(
            "/api/v1/voice/synthesize",
            json={"text": "أهلاً بك يا فندم"},
        )
        assert ar_synth.status_code == 200
        assert ar_synth.headers["X-Voice-Engine"] == "edge_tts"
        assert ar_synth.headers["X-Voice-Name"] == "ar-EG-ShakirNeural"


def test_real_kokoro_local_synthesis_if_model_present(tmp_path: Path) -> None:
    model_path = PROJECT_ROOT / "models" / "kokoro" / "kokoro-v1.0.onnx"
    voices_path = PROJECT_ROOT / "models" / "kokoro" / "voices-v1.0.bin"
    if not (model_path.exists() and voices_path.exists()):
        pytest.skip("Kokoro ONNX model files not downloaded")

    settings = Settings(
        LOG_FILE=str(tmp_path / "kokoro_real.log"),
        DATABASE_URL=f"sqlite:///{(tmp_path / 'kokoro_real.db').as_posix()}",
        MEMORY_VECTOR_DB_PATH=str(tmp_path / "kokoro_real_vec.db"),
        VOICE_DEFAULT_TTS_ENGINE="kokoro",
        VOICE_DEFAULT_ID="bm_george",
    )
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        aud = client.post(
            "/api/v1/voice/audition",
            json={
                "engine": "kokoro",
                "voice_id": "bm_george",
                "text": BENCHMARK_SENTENCES[0],
            },
        )
        assert aud.status_code == 200
        data = aud.json()
        assert data["engine"] == "kokoro"
        assert data["voice_id"] == "bm_george"
        wav_bytes = base64.b64decode(data["audio_base64"])
        assert wav_bytes[:4] == b"RIFF"
        assert data["duration_seconds"] > 1.5
