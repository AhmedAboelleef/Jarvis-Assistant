"""Modular Multi-Engine TTS Architecture: Kokoro (Primary), ElevenLabs, Google Cloud, Edge, OpenAI, Piper."""

from abc import ABC, abstractmethod
import asyncio
import base64
import importlib.util
import io
import json
import logging
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from typing import Optional

import edge_tts
import httpx
import numpy as np
import soundfile as sf

from app.core.config import PROJECT_ROOT, Settings
from app.voice.audio_dsp import process_and_stitch_wav_segments
from app.voice.personality import (
    clean_text_for_speech,
    contains_arabic,
    get_voice_profile,
    resolve_speech_language,
)
from app.voice.prosody import build_ssml_markup, split_sentences_for_prosody
from app.voice.types import (
    SynthesisResult,
    VoiceEngineError,
    VoiceEngineStatus,
    VoiceOption,
)

logger = logging.getLogger("jarvis.voice.tts")

VOICE_CATALOG: tuple[VoiceOption, ...] = (
    # Primary Local Engine: Kokoro ONNX
    VoiceOption("bm_george", "kokoro", "George (British Male)", "British (RP)", "Male", "Mature, warm, refined", "en-GB", True, False),
    VoiceOption("bm_lewis", "kokoro", "Lewis (British Male)", "British (RP)", "Male", "Deep, calm, authoritative", "en-GB", True, False),
    VoiceOption("bm_daniel", "kokoro", "Daniel (British Male)", "British (RP)", "Male", "Composed, articulate baritone", "en-GB", True, False),
    VoiceOption("bm_fable", "kokoro", "Fable (British Male)", "British (RP)", "Male", "Expressive, smooth British", "en-GB", True, False),
    VoiceOption("bf_emma", "kokoro", "Emma (British Female)", "British (RP)", "Female", "Clear, composed", "en-GB", True, False),
    VoiceOption("bf_isabella", "kokoro", "Isabella (British Female)", "British (RP)", "Female", "Warm, articulate", "en-GB", True, False),
    # Neural British / Arabic (Edge)
    VoiceOption("en-GB-RyanNeural", "edge_tts", "Ryan (Neural British Male)", "British", "Male", "Calm, measured baritone", "en-GB", False, False),
    VoiceOption("en-GB-ThomasNeural", "edge_tts", "Thomas (Neural British Male)", "British", "Male", "Crisp, formal assistant", "en-GB", False, False),
    VoiceOption("en-GB-SoniaNeural", "edge_tts", "Sonia (Neural British Female)", "British", "Female", "Clear, composed", "en-GB", False, False),
    VoiceOption("ar-EG-ShakirNeural", "edge_tts", "Shakir / Hamed (Arabic Male)", "Egyptian / Arabic", "Male", "Warm Arabic male", "ar-EG", False, False),
    # Optional Premium: ElevenLabs
    VoiceOption("JBFqnCBsd6RMkjVDRZzb", "elevenlabs", "George (ElevenLabs British Male)", "British", "Male", "Warm, resonant studio", "en/ar", False, True),
    VoiceOption("onwK4e9ZLuTAKqWW03F9", "elevenlabs", "Daniel (ElevenLabs British Male)", "British", "Male", "Authoritative, broadcast", "en/ar", False, True),
    VoiceOption("Xb7hH8MSUJpSbSDYk0k2", "elevenlabs", "Alice (ElevenLabs British Female)", "British", "Female", "Refined British diction", "en/ar", False, True),
    # Optional Premium: Google Cloud TTS
    VoiceOption("en-GB-Neural2-B", "google_tts", "British Male Neural2-B", "British", "Male", "Deep, poised Neural2 + SSML", "en-GB", False, True),
    VoiceOption("en-GB-Studio-B", "google_tts", "British Male Studio-B", "British", "Male", "Studio-grade warm baritone", "en-GB", False, True),
    VoiceOption("en-GB-Neural2-D", "google_tts", "British Male Neural2-D", "British", "Male", "Formal, articulate", "en-GB", False, True),
    VoiceOption("en-GB-Neural2-A", "google_tts", "British Female Neural2-A", "British", "Female", "Refined British female", "en-GB", False, True),
    VoiceOption("ar-XA-Wavenet-B", "google_tts", "Arabic Male Wavenet-B", "Arabic", "Male", "Clear Arabic Wavenet + SSML", "ar-XA", False, True),
    # Optional Cloud: OpenAI
    VoiceOption("onyx", "openai_tts", "Onyx (OpenAI Deep Male)", "Neutral/Deep", "Male", "Deep, calm baritone", "en/ar", False, True),
    VoiceOption("echo", "openai_tts", "Echo (OpenAI Male)", "Neutral", "Male", "Controlled male", "en/ar", False, True),
    # Optional Lightweight Fallback: Piper
    VoiceOption("piper_default", "piper", "Piper Local (.onnx)", "Configurable", "Configurable", "Lightweight offline fallback", "en-GB", True, False),
    # Browser Fallback
    VoiceOption("browser_default", "browser_tts", "Browser SpeechSynthesis", "System", "System", "Client-side fallback", "auto", True, False),
)


class BaseTTSEngine(ABC):
    """Contract for TTS synthesis engines."""

    engine_id: str
    display_name: str
    local: bool
    supports_pitch: bool = False
    supports_ssml: bool = False

    @abstractmethod
    def status(self) -> VoiceEngineStatus:
        """Return availability status."""

    @abstractmethod
    async def synthesize(
        self,
        text: str,
        *,
        voice_id: Optional[str] = None,
        voice_profile: str = "jarvis_british_male",
        speed: float = 0.95,
        pitch_semitones: float = -0.5,
        language: str = "auto",
        eq_enabled: bool = True,
    ) -> SynthesisResult:
        """Synthesize natural spoken audio bytes from text."""

    async def close(self) -> None:
        """Release any held worker resources."""
        return None


class KokoroTTS(BaseTTSEngine):
    """Primary local cinematic TTS via Kokoro ONNX (bm_george, bm_lewis, bf_emma, bf_isabella)."""

    engine_id = "kokoro"
    display_name = "Kokoro TTS (Local Cinematic)"
    local = True
    supports_pitch = False
    supports_ssml = False

    def __init__(self, settings: Settings) -> None:
        self._model_path = settings.resolve_project_path(settings.kokoro_model_path)
        self._voices_path = settings.resolve_project_path(settings.kokoro_voices_path)
        self._configured_python = settings.kokoro_python_executable.strip()
        self._worker_script = Path(__file__).resolve().parent / "kokoro_worker.py"
        self._proc: Optional[subprocess.Popen[str]] = None
        self._lock = asyncio.Lock()
        self._in_process_kokoro = None

    def _resolve_worker_python(self) -> Optional[str]:
        if self._configured_python and Path(self._configured_python).exists():
            return self._configured_python
        venv_kokoro = PROJECT_ROOT / ".venv-kokoro" / "Scripts" / "python.exe"
        if venv_kokoro.exists():
            return str(venv_kokoro)
        venv_kokoro_nix = PROJECT_ROOT / ".venv-kokoro" / "bin" / "python"
        if venv_kokoro_nix.exists():
            return str(venv_kokoro_nix)
        return None

    def _has_in_process_pkg(self) -> bool:
        return importlib.util.find_spec("kokoro_onnx") is not None

    def status(self) -> VoiceEngineStatus:
        has_models = self._model_path.exists() and self._voices_path.exists()
        has_runtime = self._has_in_process_pkg() or (self._resolve_worker_python() is not None)
        if has_models and has_runtime:
            return VoiceEngineStatus(
                engine=self.engine_id,
                kind="tts",
                display_name=self.display_name,
                available=True,
                local=True,
                status="ready",
                message="Kokoro v1.0 ONNX ready locally (bm_george, bm_lewis, bf_emma, bf_isabella).",
                supports_pitch=False,
                supports_ssml=False,
            )

        missing = []
        if not self._model_path.exists():
            missing.append(f"KOKORO_MODEL_PATH ({self._model_path.name})")
        if not self._voices_path.exists():
            missing.append(f"KOKORO_VOICES_PATH ({self._voices_path.name})")
        if not has_runtime:
            missing.append("kokoro-onnx runtime (.venv-kokoro)")

        return VoiceEngineStatus(
            engine=self.engine_id,
            kind="tts",
            display_name=self.display_name,
            available=False,
            local=True,
            status="unavailable",
            message=f"Kokoro local setup incomplete: missing {', '.join(missing)}.",
            required_setup=missing,
            supports_pitch=False,
            supports_ssml=False,
        )

    def _ensure_worker_sync(self) -> subprocess.Popen[str]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc

        worker_python = self._resolve_worker_python()
        if not worker_python:
            raise VoiceEngineError(
                self.status().message,
                engine=self.engine_id,
                error_code="TTS_UNAVAILABLE",
                unavailable=True,
            )

        proc = subprocess.Popen(
            [
                worker_python,
                "-P",
                str(self._worker_script),
                str(self._model_path),
                str(self._voices_path),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        assert proc.stdout is not None
        line = proc.stdout.readline()
        if not line:
            stderr_msg = proc.stderr.read()[:400] if proc.stderr else ""
            proc.kill()
            raise VoiceEngineError(
                f"Kokoro worker failed to start: {stderr_msg}",
                engine=self.engine_id,
            )
        ready_msg = json.loads(line)
        if not ready_msg.get("ready"):
            proc.kill()
            raise VoiceEngineError("Kokoro worker did not report ready", engine=self.engine_id)
        self._proc = proc
        return proc

    def _create_segment_pcm_sync(self, text: str, voice: str, speed: float) -> tuple[np.ndarray, int]:
        proc = self._ensure_worker_sync()
        assert proc.stdin is not None and proc.stdout is not None
        req = json.dumps({"text": text, "voice": voice, "speed": speed, "lang": "en-gb"}) + "\n"
        proc.stdin.write(req)
        proc.stdin.flush()

        line = proc.stdout.readline()
        if not line:
            self._proc = None
            raise VoiceEngineError("Kokoro worker terminated unexpectedly", engine=self.engine_id)
        resp = json.loads(line)
        if not resp.get("ok"):
            raise VoiceEngineError(
                f"Kokoro synthesis error: {resp.get('error', 'unknown')}",
                engine=self.engine_id,
            )
        wav_bytes = base64.b64decode(resp["wav_base64"])
        samples, sr = sf.read(io.BytesIO(wav_bytes), dtype="float32")
        return np.asarray(samples, dtype=np.float32), int(sr)

    async def _create_segment_pcm(self, text: str, voice: str, speed: float) -> tuple[np.ndarray, int]:
        if self._has_in_process_pkg():
            if self._in_process_kokoro is None:
                from kokoro_onnx import Kokoro  # type: ignore[import-not-found]
                self._in_process_kokoro = Kokoro(str(self._model_path), str(self._voices_path))
            samples, sr = await asyncio.to_thread(
                self._in_process_kokoro.create,
                text,
                voice=voice,
                speed=speed,
                lang="en-gb",
            )
            return np.asarray(samples, dtype=np.float32), int(sr)

        return await asyncio.to_thread(self._create_segment_pcm_sync, text, voice, speed)

    async def synthesize(
        self,
        text: str,
        *,
        voice_id: Optional[str] = None,
        voice_profile: str = "jarvis_british_male",
        speed: float = 0.95,
        pitch_semitones: float = -0.5,
        language: str = "auto",
        eq_enabled: bool = True,
    ) -> SynthesisResult:
        if not self.status().available:
            raise VoiceEngineError(
                self.status().message,
                engine=self.engine_id,
                error_code="TTS_UNAVAILABLE",
                unavailable=True,
            )

        if contains_arabic(text):
            raise VoiceEngineError(
                "Kokoro v1.0 handles British English; routing Arabic speech to an Arabic-capable engine.",
                engine=self.engine_id,
                error_code="UNSUPPORTED_LANGUAGE",
                unavailable=False,
            )

        valid_kokoro = {"bm_george", "bm_lewis", "bm_daniel", "bm_fable", "bf_emma", "bf_isabella", "bf_alice", "bf_lily"}
        chosen_voice = voice_id if voice_id in valid_kokoro else "bm_george"
        segments = split_sentences_for_prosody(text)
        if not segments:
            raise VoiceEngineError("No speakable text provided", engine=self.engine_id, status_code=422)

        started = time.perf_counter()
        pcm_segments: list[tuple[np.ndarray, int, int]] = []

        async with self._lock:
            for seg in segments:
                seg_speed = max(0.6, min(1.5, float(speed) * seg.rate_multiplier))
                samples, sr = await self._create_segment_pcm(seg.text, chosen_voice, seg_speed)
                pcm_segments.append((samples, sr, seg.pause_after_ms))

        wav_bytes, out_sr, duration_sec = process_and_stitch_wav_segments(
            pcm_segments,
            eq_enabled=eq_enabled,
        )
        latency_ms = round((time.perf_counter() - started) * 1000, 1)

        return SynthesisResult(
            audio_bytes=wav_bytes,
            mime_type="audio/wav",
            engine=self.engine_id,
            voice_name=chosen_voice,
            language="en-GB",
            duration_seconds=duration_sec,
            sample_rate=out_sr,
            dsp_applied=True,
            latency_ms=latency_ms,
        )

    async def close(self) -> None:
        if self._proc is not None:
            for stream in (self._proc.stdin, self._proc.stdout, self._proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    await asyncio.to_thread(self._proc.wait, 2.0)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
            self._proc = None


class ElevenLabsTTS(BaseTTSEngine):
    """Optional premium cloud TTS via ElevenLabs API (supports English & Arabic)."""

    engine_id = "elevenlabs"
    display_name = "ElevenLabs Neural TTS"
    local = False
    supports_pitch = False
    supports_ssml = False

    def __init__(self, settings: Settings) -> None:
        self._api_key = settings.elevenlabs_api_key.strip()
        self._default_voice_id = settings.elevenlabs_voice_id.strip() or "JBFqnCBsd6RMkjVDRZzb"
        self._model_id = settings.elevenlabs_model_id.strip() or "eleven_multilingual_v2"

    def status(self) -> VoiceEngineStatus:
        if not self._api_key:
            return VoiceEngineStatus(
                engine=self.engine_id,
                kind="tts",
                display_name=self.display_name,
                available=False,
                local=False,
                status="missing_credentials",
                message="Set ELEVENLABS_API_KEY in .env to enable ElevenLabs TTS.",
                required_setup=["ELEVENLABS_API_KEY"],
            )
        return VoiceEngineStatus(
            engine=self.engine_id,
            kind="tts",
            display_name=self.display_name,
            available=True,
            local=False,
            status="ready",
            message=f"ElevenLabs API configured (model: {self._model_id}).",
            required_setup=["ELEVENLABS_API_KEY"],
        )

    async def synthesize(
        self,
        text: str,
        *,
        voice_id: Optional[str] = None,
        voice_profile: str = "jarvis_british_male",
        speed: float = 0.95,
        pitch_semitones: float = -0.5,
        language: str = "auto",
        eq_enabled: bool = True,
    ) -> SynthesisResult:
        if not self._api_key:
            raise VoiceEngineError(
                self.status().message,
                engine=self.engine_id,
                error_code="MISSING_CREDENTIALS",
                unavailable=True,
            )

        cleaned = clean_text_for_speech(text)
        if not cleaned:
            raise VoiceEngineError("No speakable text provided", engine=self.engine_id, status_code=422)

        valid_ids = {"JBFqnCBsd6RMkjVDRZzb", "onwK4e9ZLuTAKqWW03F9", "Xb7hH8MSUJpSbSDYk0k2"}
        chosen_voice = voice_id if (voice_id and (voice_id in valid_ids or len(voice_id) >= 15)) else self._default_voice_id
        speech_lang = resolve_speech_language(cleaned, language)
        started = time.perf_counter()

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    f"https://api.elevenlabs.io/v1/text-to-speech/{chosen_voice}",
                    headers={
                        "xi-api-key": self._api_key,
                        "Content-Type": "application/json",
                        "Accept": "audio/mpeg",
                    },
                    json={
                        "text": cleaned,
                        "model_id": self._model_id,
                        "voice_settings": {
                            "stability": 0.62,
                            "similarity_boost": 0.80,
                            "style": 0.15,
                            "use_speaker_boost": True,
                            "speed": max(0.7, min(1.2, float(speed))),
                        },
                    },
                )
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            raise VoiceEngineError(f"ElevenLabs request failed: {exc}", engine=self.engine_id) from exc

        if response.status_code >= 400:
            raise VoiceEngineError(
                f"ElevenLabs returned HTTP {response.status_code}: {response.text[:300]}",
                engine=self.engine_id,
                status_code=502,
            )

        return SynthesisResult(
            audio_bytes=response.content,
            mime_type="audio/mpeg",
            engine=self.engine_id,
            voice_name=chosen_voice,
            language=speech_lang,
            latency_ms=round((time.perf_counter() - started) * 1000, 1),
        )


class GoogleCloudTTS(BaseTTSEngine):
    """Optional premium Google Cloud Text-to-Speech with SSML, pitch, and studio WAV normalization."""

    engine_id = "google_tts"
    display_name = "Google Cloud TTS (SSML)"
    local = False
    supports_pitch = True
    supports_ssml = True

    def __init__(self, settings: Settings) -> None:
        self._api_key = settings.google_tts_api_key.strip()

    def status(self) -> VoiceEngineStatus:
        if not self._api_key:
            return VoiceEngineStatus(
                engine=self.engine_id,
                kind="tts",
                display_name=self.display_name,
                available=False,
                local=False,
                status="missing_credentials",
                message="Set GOOGLE_TTS_API_KEY in .env to enable Google Cloud TTS.",
                required_setup=["GOOGLE_TTS_API_KEY"],
                supports_pitch=True,
                supports_ssml=True,
            )
        return VoiceEngineStatus(
            engine=self.engine_id,
            kind="tts",
            display_name=self.display_name,
            available=True,
            local=False,
            status="ready",
            message="Google Cloud TTS configured (British Neural2/Studio + SSML + Arabic Wavenet).",
            required_setup=["GOOGLE_TTS_API_KEY"],
            supports_pitch=True,
            supports_ssml=True,
        )

    async def synthesize(
        self,
        text: str,
        *,
        voice_id: Optional[str] = None,
        voice_profile: str = "jarvis_british_male",
        speed: float = 0.95,
        pitch_semitones: float = -0.5,
        language: str = "auto",
        eq_enabled: bool = True,
    ) -> SynthesisResult:
        if not self._api_key:
            raise VoiceEngineError(
                self.status().message,
                engine=self.engine_id,
                error_code="MISSING_CREDENTIALS",
                unavailable=True,
            )

        cleaned = clean_text_for_speech(text)
        if not cleaned:
            raise VoiceEngineError("No speakable text provided", engine=self.engine_id, status_code=422)

        speech_lang = resolve_speech_language(cleaned, language)
        if speech_lang.startswith("ar"):
            chosen_voice = "ar-XA-Wavenet-B"
            lang_code = "ar-XA"
        else:
            valid_gb = {
                "en-GB-Neural2-B",
                "en-GB-Studio-B",
                "en-GB-Neural2-D",
                "en-GB-Neural2-A",
                "en-GB-Neural2-C",
            }
            chosen_voice = voice_id if voice_id in valid_gb else "en-GB-Neural2-B"
            lang_code = "en-GB"

        ssml = build_ssml_markup(
            cleaned,
            base_speed=speed,
            pitch_semitones=pitch_semitones,
        )
        started = time.perf_counter()

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    "https://texttospeech.googleapis.com/v1/text:synthesize",
                    headers={
                        "X-Goog-Api-Key": self._api_key,
                        "Content-Type": "application/json",
                    },
                    json={
                        "input": {"ssml": ssml},
                        "voice": {"languageCode": lang_code, "name": chosen_voice},
                        "audioConfig": {
                            "audioEncoding": "LINEAR16",
                            "sampleRateHertz": 24000,
                        },
                    },
                )
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            raise VoiceEngineError(f"Google Cloud TTS request failed: {exc}", engine=self.engine_id) from exc

        if response.status_code >= 400:
            raise VoiceEngineError(
                f"Google Cloud TTS returned HTTP {response.status_code}: {response.text[:300]}",
                engine=self.engine_id,
                status_code=502,
            )

        audio_b64 = response.json().get("audioContent", "")
        raw_wav = base64.b64decode(audio_b64)
        samples, sr = sf.read(io.BytesIO(raw_wav), dtype="float32")
        wav_bytes, out_sr, duration_sec = process_and_stitch_wav_segments(
            [(np.asarray(samples, dtype=np.float32), int(sr), 0)],
            eq_enabled=eq_enabled,
        )

        return SynthesisResult(
            audio_bytes=wav_bytes,
            mime_type="audio/wav",
            engine=self.engine_id,
            voice_name=chosen_voice,
            language=lang_code,
            duration_seconds=duration_sec,
            sample_rate=out_sr,
            dsp_applied=True,
            latency_ms=round((time.perf_counter() - started) * 1000, 1),
        )


class EdgeNeuralTTS(BaseTTSEngine):
    """Neural TTS via edge-tts (supports British English & Arabic/Egyptian Arabic)."""

    engine_id = "edge_tts"
    display_name = "Neural British/Arabic TTS (Edge)"
    local = False
    supports_pitch = True
    supports_ssml = False

    def status(self) -> VoiceEngineStatus:
        return VoiceEngineStatus(
            engine=self.engine_id,
            kind="tts",
            display_name=self.display_name,
            available=True,
            local=False,
            status="ready",
            message="Edge Neural TTS ready (en-GB-RyanNeural, en-GB-ThomasNeural, ar-EG-ShakirNeural / ar-SA-HamedNeural).",
            supports_pitch=True,
        )

    async def synthesize(
        self,
        text: str,
        *,
        voice_id: Optional[str] = None,
        voice_profile: str = "jarvis_british_male",
        speed: float = 0.95,
        pitch_semitones: float = -0.5,
        language: str = "auto",
        eq_enabled: bool = True,
    ) -> SynthesisResult:
        cleaned = clean_text_for_speech(text)
        if not cleaned:
            raise VoiceEngineError("No speakable text provided", engine=self.engine_id, status_code=422)

        spec = get_voice_profile(voice_profile)
        speech_lang = resolve_speech_language(cleaned, language)
        is_arabic = speech_lang.startswith("ar")

        valid_en = {"en-GB-RyanNeural", "en-GB-ThomasNeural", "en-GB-SoniaNeural", "en-GB-LibbyNeural"}
        if is_arabic:
            candidate_voices = [spec.edge_voice_ar, "ar-SA-HamedNeural", "ar-AE-HamdanNeural"]
        elif voice_id in valid_en:
            candidate_voices = [voice_id, "en-GB-RyanNeural"]
        else:
            candidate_voices = [spec.edge_voice_en, "en-GB-ThomasNeural"]

        clamped_speed = max(0.5, min(1.8, float(speed)))
        rate_pct = int(round((clamped_speed - 1.0) * 100)) + spec.default_rate_delta
        rate_str = f"{rate_pct:+d}%"
        pitch_hz = int(round(max(-6.0, min(6.0, pitch_semitones)) * 6))
        started = time.perf_counter()

        last_exc: Exception | None = None
        for idx, voice_name in enumerate(candidate_voices):
            pitch_str = "+0Hz" if (is_arabic and idx > 0) else f"{pitch_hz:+d}Hz"
            try:
                communicate = edge_tts.Communicate(
                    cleaned,
                    voice=voice_name,
                    rate=rate_str,
                    pitch=pitch_str,
                )
                audio_buf = bytearray()
                async for chunk in communicate.stream():
                    if chunk.get("type") == "audio":
                        audio_buf.extend(chunk["data"])
                if not audio_buf:
                    raise VoiceEngineError("Neural TTS returned empty audio stream", engine=self.engine_id)

                return SynthesisResult(
                    audio_bytes=bytes(audio_buf),
                    mime_type="audio/mpeg",
                    engine=self.engine_id,
                    voice_name=voice_name,
                    language=speech_lang,
                    latency_ms=round((time.perf_counter() - started) * 1000, 1),
                )
            except Exception as exc:
                last_exc = exc

        raise VoiceEngineError(
            f"Edge Neural TTS synthesis failed: {last_exc}",
            engine=self.engine_id,
            status_code=502,
        ) from last_exc


class OpenAICloudTTS(BaseTTSEngine):
    """Optional cloud TTS adapter via OpenAI /audio/speech."""

    engine_id = "openai_tts"
    display_name = "OpenAI Cloud TTS"
    local = False
    supports_pitch = False
    supports_ssml = False

    def __init__(self, settings: Settings) -> None:
        self._api_key = settings.openai_api_key.strip()
        self._base_url = settings.openai_base_url.rstrip("/")

    def status(self) -> VoiceEngineStatus:
        if not self._api_key:
            return VoiceEngineStatus(
                engine=self.engine_id,
                kind="tts",
                display_name=self.display_name,
                available=False,
                local=False,
                status="missing_credentials",
                message="Set OPENAI_API_KEY in .env to enable OpenAI Cloud TTS.",
                required_setup=["OPENAI_API_KEY"],
            )
        return VoiceEngineStatus(
            engine=self.engine_id,
            kind="tts",
            display_name=self.display_name,
            available=True,
            local=False,
            status="ready",
            message="OpenAI Cloud TTS configured (onyx, echo, fable).",
            required_setup=["OPENAI_API_KEY"],
        )

    async def synthesize(
        self,
        text: str,
        *,
        voice_id: Optional[str] = None,
        voice_profile: str = "jarvis_british_male",
        speed: float = 0.95,
        pitch_semitones: float = -0.5,
        language: str = "auto",
        eq_enabled: bool = True,
    ) -> SynthesisResult:
        if not self._api_key:
            raise VoiceEngineError(
                self.status().message,
                engine=self.engine_id,
                error_code="MISSING_CREDENTIALS",
                unavailable=True,
            )

        cleaned = clean_text_for_speech(text)
        if not cleaned:
            raise VoiceEngineError("No speakable text provided", engine=self.engine_id, status_code=422)

        spec = get_voice_profile(voice_profile)
        valid_voices = {"onyx", "echo", "fable", "alloy"}
        chosen_voice = voice_id if voice_id in valid_voices else spec.openai_voice
        speech_lang = resolve_speech_language(cleaned, language)
        started = time.perf_counter()

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    f"{self._base_url}/audio/speech",
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": "tts-1",
                        "input": cleaned,
                        "voice": chosen_voice,
                        "speed": max(0.5, min(2.0, float(speed))),
                    },
                )
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            raise VoiceEngineError(f"OpenAI Cloud TTS request failed: {exc}", engine=self.engine_id) from exc

        if response.status_code >= 400:
            raise VoiceEngineError(
                f"OpenAI Cloud TTS returned HTTP {response.status_code}: {response.text[:300]}",
                engine=self.engine_id,
                status_code=502,
            )

        return SynthesisResult(
            audio_bytes=response.content,
            mime_type="audio/mpeg",
            engine=self.engine_id,
            voice_name=chosen_voice,
            language=speech_lang,
            latency_ms=round((time.perf_counter() - started) * 1000, 1),
        )


class PiperTTS(BaseTTSEngine):
    """Optional lightweight fallback local TTS via Piper executable and .onnx voice models."""

    engine_id = "piper"
    display_name = "Piper TTS (Lightweight Fallback)"
    local = True
    supports_pitch = False
    supports_ssml = False

    def __init__(self, settings: Settings) -> None:
        self._exe = settings.piper_executable.strip()
        self._en_model = settings.piper_voice_model.strip()
        self._ar_model = settings.piper_arabic_model.strip()

    def _resolved_exe(self) -> Optional[str]:
        if self._exe and Path(self._exe).exists():
            return self._exe
        return shutil.which("piper") or shutil.which("piper.exe")

    def status(self) -> VoiceEngineStatus:
        exe = self._resolved_exe()
        has_model = bool(self._en_model and Path(self._en_model).exists())
        if exe and has_model:
            return VoiceEngineStatus(
                engine=self.engine_id,
                kind="tts",
                display_name=self.display_name,
                available=True,
                local=True,
                status="ready",
                message=f"Lightweight fallback Piper ready ({Path(self._en_model).name}).",
            )
        return VoiceEngineStatus(
            engine=self.engine_id,
            kind="tts",
            display_name=self.display_name,
            available=False,
            local=True,
            status="unavailable",
            message="Optional lightweight fallback Piper not configured (Kokoro is primary).",
            required_setup=["PIPER_EXECUTABLE", "PIPER_VOICE_MODEL"],
        )

    async def synthesize(
        self,
        text: str,
        *,
        voice_id: Optional[str] = None,
        voice_profile: str = "jarvis_british_male",
        speed: float = 0.95,
        pitch_semitones: float = -0.5,
        language: str = "auto",
        eq_enabled: bool = True,
    ) -> SynthesisResult:
        exe = self._resolved_exe()
        if not exe:
            raise VoiceEngineError(
                self.status().message,
                engine=self.engine_id,
                error_code="TTS_UNAVAILABLE",
                unavailable=True,
            )

        speech_lang = resolve_speech_language(text, language)
        model_path = (
            self._ar_model
            if speech_lang.startswith("ar") and self._ar_model and Path(self._ar_model).exists()
            else self._en_model
        )
        if not model_path or not Path(model_path).exists():
            raise VoiceEngineError(
                self.status().message,
                engine=self.engine_id,
                error_code="TTS_UNAVAILABLE",
                unavailable=True,
            )

        cleaned = clean_text_for_speech(text)
        if not cleaned:
            raise VoiceEngineError("No speakable text provided", engine=self.engine_id, status_code=422)

        started = time.perf_counter()
        length_scale = round(1.0 / max(0.5, min(2.0, speed)), 3)
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            out_path = Path(tmp.name)

        try:
            proc = await asyncio.to_thread(
                subprocess.run,
                [
                    exe,
                    "--model",
                    model_path,
                    "--length_scale",
                    str(length_scale),
                    "--output_file",
                    str(out_path),
                ],
                input=cleaned.encode("utf-8"),
                capture_output=True,
                timeout=60,
            )
            if proc.returncode != 0 or not out_path.exists():
                raise VoiceEngineError(
                    f"Piper TTS failed: {proc.stderr.decode('utf-8', errors='replace')[:300]}",
                    engine=self.engine_id,
                )
            samples, sr = sf.read(out_path, dtype="float32")
            wav_bytes, out_sr, duration_sec = process_and_stitch_wav_segments(
                [(np.asarray(samples, dtype=np.float32), int(sr), 0)],
                eq_enabled=eq_enabled,
            )
            return SynthesisResult(
                audio_bytes=wav_bytes,
                mime_type="audio/wav",
                engine=self.engine_id,
                voice_name=Path(model_path).stem,
                language=speech_lang,
                duration_seconds=duration_sec,
                sample_rate=out_sr,
                dsp_applied=True,
                latency_ms=round((time.perf_counter() - started) * 1000, 1),
            )
        finally:
            out_path.unlink(missing_ok=True)
