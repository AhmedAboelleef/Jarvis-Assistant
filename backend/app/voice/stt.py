"""Speech-to-Text (STT) adapters: local faster-whisper, Groq Whisper, and OpenAI Whisper."""

from abc import ABC, abstractmethod
import asyncio
import importlib.util
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Optional

import httpx

from app.core.config import Settings
from app.voice.types import TranscriptionResult, VoiceEngineError, VoiceEngineStatus

EGYPTIAN_ARABIC_PROMPT = (
    "السلام عليكم، ازيك يا جارفيس، أخبارك إيه؟ ممكن تشوف حالة النظام بالله عليك. "
    "Hello JARVIS, please check the system status."
)


def _whisper_language_arg(language: str) -> Optional[str]:
    norm = (language or "auto").strip().lower()
    if norm in ("", "auto"):
        return None
    if norm.startswith("ar"):
        return "ar"
    if norm.startswith("en"):
        return "en"
    return norm


def _whisper_prompt_for_language(language: str) -> Optional[str]:
    norm = (language or "auto").strip().lower()
    if norm in ("ar", "ar-eg", "auto"):
        return EGYPTIAN_ARABIC_PROMPT
    return None


class BaseSTTEngine(ABC):
    """Contract for STT providers."""

    engine_id: str
    display_name: str
    local: bool

    @abstractmethod
    def status(self) -> VoiceEngineStatus:
        """Return availability status without throwing."""

    @abstractmethod
    async def transcribe(
        self,
        audio_bytes: bytes,
        filename: str,
        content_type: str,
        language: str = "auto",
    ) -> TranscriptionResult:
        """Transcribe uploaded audio bytes into text."""


class FasterWhisperSTT(BaseSTTEngine):
    """Local speech recognition via faster-whisper Python package or whisper-cli executable."""

    engine_id = "faster_whisper"
    display_name = "Faster-Whisper (Local)"
    local = True

    def __init__(self, settings: Settings) -> None:
        self._model_size = settings.whisper_model_size
        self._cli_path = settings.whisper_cli_path.strip()
        self._loaded_model = None

    def _has_python_package(self) -> bool:
        return importlib.util.find_spec("faster_whisper") is not None

    def _resolved_cli(self) -> Optional[str]:
        if self._cli_path and Path(self._cli_path).exists():
            return self._cli_path
        found = shutil.which("whisper-cli") or shutil.which("whisper-cli.exe")
        return found

    def status(self) -> VoiceEngineStatus:
        has_pkg = self._has_python_package()
        cli = self._resolved_cli()
        if has_pkg:
            return VoiceEngineStatus(
                engine=self.engine_id,
                kind="stt",
                display_name=self.display_name,
                available=True,
                local=True,
                status="ready",
                message=f"faster-whisper package ready (model: {self._model_size}).",
            )
        if cli:
            return VoiceEngineStatus(
                engine=self.engine_id,
                kind="stt",
                display_name=self.display_name,
                available=True,
                local=True,
                status="ready",
                message=f"Local whisper CLI ready at {cli}.",
            )
        return VoiceEngineStatus(
            engine=self.engine_id,
            kind="stt",
            display_name=self.display_name,
            available=False,
            local=True,
            status="unavailable",
            message=(
                "faster-whisper is not installed in this Python 3.15 environment (and WHISPER_CLI_PATH is unset). "
                "Use Groq Whisper, Browser Speech Recognition, or configure WHISPER_CLI_PATH."
            ),
            required_setup=["faster-whisper (Python 3.11-3.13) or WHISPER_CLI_PATH"],
        )

    def _transcribe_sync(self, audio_bytes: bytes, suffix: str, language: str) -> TranscriptionResult:
        lang = _whisper_language_arg(language)
        prompt = _whisper_prompt_for_language(language)

        if self._has_python_package():
            from faster_whisper import WhisperModel  # type: ignore[import-not-found]

            if self._loaded_model is None:
                self._loaded_model = WhisperModel(self._model_size, device="cpu", compute_type="int8")

            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(audio_bytes)
                tmp_path = Path(tmp.name)
            try:
                segments, info = self._loaded_model.transcribe(
                    str(tmp_path),
                    language=lang,
                    initial_prompt=prompt,
                    vad_filter=True,
                )
                text = " ".join(seg.text.strip() for seg in segments).strip()
                return TranscriptionResult(
                    text=text,
                    engine=self.engine_id,
                    detected_language=getattr(info, "language", lang),
                    duration_seconds=getattr(info, "duration", None),
                )
            finally:
                tmp_path.unlink(missing_ok=True)

        cli = self._resolved_cli()
        if cli:
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(audio_bytes)
                tmp_path = Path(tmp.name)
            try:
                cmd = [cli, "-f", str(tmp_path), "--no-timestamps"]
                if lang:
                    cmd.extend(["-l", lang])
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                if proc.returncode != 0:
                    raise VoiceEngineError(
                        f"whisper-cli failed: {proc.stderr.strip()}",
                        engine=self.engine_id,
                    )
                return TranscriptionResult(
                    text=proc.stdout.strip(),
                    engine=self.engine_id,
                    detected_language=lang,
                )
            finally:
                tmp_path.unlink(missing_ok=True)

        raise VoiceEngineError(
            self.status().message,
            engine=self.engine_id,
            error_code="STT_UNAVAILABLE",
            unavailable=True,
        )

    async def transcribe(
        self,
        audio_bytes: bytes,
        filename: str,
        content_type: str,
        language: str = "auto",
    ) -> TranscriptionResult:
        if not self.status().available:
            raise VoiceEngineError(
                self.status().message,
                engine=self.engine_id,
                error_code="STT_UNAVAILABLE",
                unavailable=True,
            )
        suffix = Path(filename or "audio.webm").suffix or ".webm"
        return await asyncio.to_thread(self._transcribe_sync, audio_bytes, suffix, language)


class OpenAICompatWhisperSTT(BaseSTTEngine):
    """Shared cloud Whisper STT adapter for Groq and OpenAI endpoints."""

    local = False

    def __init__(
        self,
        *,
        engine_id: str,
        display_name: str,
        api_key: str,
        base_url: str,
        model: str,
        env_var: str,
    ) -> None:
        self.engine_id = engine_id
        self.display_name = display_name
        self._api_key = api_key.strip()
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._env_var = env_var

    def status(self) -> VoiceEngineStatus:
        if not self._api_key:
            return VoiceEngineStatus(
                engine=self.engine_id,
                kind="stt",
                display_name=self.display_name,
                available=False,
                local=False,
                status="missing_credentials",
                message=f"Set {self._env_var} in .env to enable {self.display_name}.",
                required_setup=[self._env_var],
            )
        return VoiceEngineStatus(
            engine=self.engine_id,
            kind="stt",
            display_name=self.display_name,
            available=True,
            local=False,
            status="ready",
            message=f"{self.display_name} configured (model: {self._model}).",
            required_setup=[self._env_var],
        )

    async def transcribe(
        self,
        audio_bytes: bytes,
        filename: str,
        content_type: str,
        language: str = "auto",
    ) -> TranscriptionResult:
        if not self._api_key:
            raise VoiceEngineError(
                f"Set {self._env_var} in .env to enable {self.display_name}.",
                engine=self.engine_id,
                error_code="MISSING_CREDENTIALS",
                unavailable=True,
            )

        data: dict[str, str] = {"model": self._model, "response_format": "verbose_json"}
        lang = _whisper_language_arg(language)
        if lang:
            data["language"] = lang
        prompt = _whisper_prompt_for_language(language)
        if prompt:
            data["prompt"] = prompt

        files = {"file": (filename or "speech.webm", audio_bytes, content_type or "audio/webm")}
        headers = {"Authorization": f"Bearer {self._api_key}"}

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    f"{self._base_url}/audio/transcriptions",
                    headers=headers,
                    data=data,
                    files=files,
                )
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            raise VoiceEngineError(
                f"{self.display_name} request failed: {exc}",
                engine=self.engine_id,
            ) from exc

        if response.status_code >= 400:
            raise VoiceEngineError(
                f"{self.display_name} returned HTTP {response.status_code}: {response.text[:300]}",
                engine=self.engine_id,
                status_code=502,
            )

        payload = response.json()
        return TranscriptionResult(
            text=str(payload.get("text") or "").strip(),
            engine=self.engine_id,
            detected_language=payload.get("language") or lang,
            duration_seconds=payload.get("duration"),
        )
