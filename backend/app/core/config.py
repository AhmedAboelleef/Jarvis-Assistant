"""Application configuration management using environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlsplit

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Project root: f:\Jarvis (two levels up from backend/app/core/config.py -> four parents)
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and .env file."""

    app_name: str = Field(default="JARVIS", alias="APP_NAME")
    app_env: str = Field(default="development", alias="APP_ENV")
    deployment_mode: str = Field(default="auto", alias="DEPLOYMENT_MODE")
    render_env: str = Field(default="", alias="RENDER")
    app_version: str = Field(default="0.1.0", alias="APP_VERSION")
    debug: bool = Field(default=True, alias="DEBUG")

    backend_host: str = Field(default="127.0.0.1", alias="BACKEND_HOST")
    backend_port: int = Field(default=8000, alias="BACKEND_PORT")
    port: Optional[int] = Field(default=None, alias="PORT")
    enable_background_workers: Optional[bool] = Field(
        default=None, alias="ENABLE_BACKGROUND_WORKERS"
    )
    scheduler_leader_id: str = Field(default="", alias="SCHEDULER_LEADER_ID")

    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_file: str = Field(default="logs/jarvis.log", alias="LOG_FILE")

    database_url: str = Field(default="sqlite:///./data/jarvis.db", alias="DATABASE_URL")
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        alias="CORS_ORIGINS",
    )

    # AI Brain Configuration (credentials stay in .env / environment only)
    ai_default_provider: str = Field(default="gemini", alias="AI_DEFAULT_PROVIDER")
    ai_default_model: str = Field(default="", alias="AI_DEFAULT_MODEL")
    ai_fallback_providers: str = Field(
        default="groq,openrouter,ollama",
        alias="AI_FALLBACK_PROVIDERS",
    )
    ai_timeout_seconds: float = Field(default=30.0, alias="AI_TIMEOUT_SECONDS")
    ai_max_retries: int = Field(default=2, alias="AI_MAX_RETRIES")

    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_base_url: str = Field(
        default="https://generativelanguage.googleapis.com/v1beta",
        alias="GEMINI_BASE_URL",
    )
    gemini_default_model: str = Field(default="gemini-2.5-flash", alias="GEMINI_DEFAULT_MODEL")

    groq_api_key: str = Field(default="", alias="GROQ_API_KEY")
    groq_base_url: str = Field(
        default="https://api.groq.com/openai/v1",
        alias="GROQ_BASE_URL",
    )
    groq_default_model: str = Field(
        default="llama-3.3-70b-versatile",
        alias="GROQ_DEFAULT_MODEL",
    )

    openrouter_api_key: str = Field(default="", alias="OPENROUTER_API_KEY")
    openrouter_base_url: str = Field(
        default="https://openrouter.ai/api/v1",
        alias="OPENROUTER_BASE_URL",
    )
    openrouter_default_model: str = Field(
        default="meta-llama/llama-3.3-70b-instruct",
        alias="OPENROUTER_DEFAULT_MODEL",
    )

    ollama_base_url: str = Field(default="http://127.0.0.1:11434", alias="OLLAMA_BASE_URL")
    ollama_default_model: str = Field(default="llama3.2", alias="OLLAMA_DEFAULT_MODEL")

    # Phase 4: Memory & Local Vector Store Configuration
    memory_enabled_default: bool = Field(default=True, alias="MEMORY_ENABLED")
    memory_semantic_enabled_default: bool = Field(default=True, alias="MEMORY_SEMANTIC_ENABLED")
    memory_vector_db_path: str = Field(
        default="data/jarvis_vectors.db",
        alias="MEMORY_VECTOR_DB_PATH",
    )
    memory_max_context_items: int = Field(default=6, alias="MEMORY_MAX_CONTEXT_ITEMS")

    # Phase 5: Voice Engine Configuration (credentials remain in .env only)
    voice_default_stt_engine: str = Field(default="faster_whisper", alias="VOICE_DEFAULT_STT_ENGINE")
    voice_default_tts_engine: str = Field(default="kokoro", alias="VOICE_DEFAULT_TTS_ENGINE")
    voice_default_id: str = Field(default="bm_george", alias="VOICE_DEFAULT_ID")
    voice_default_profile: str = Field(default="jarvis_british_male", alias="VOICE_DEFAULT_PROFILE")
    whisper_model_size: str = Field(default="base", alias="WHISPER_MODEL_SIZE")
    whisper_cli_path: str = Field(default="", alias="WHISPER_CLI_PATH")

    # Primary Local Cinematic Engine: Kokoro ONNX
    kokoro_model_path: str = Field(default="models/kokoro/kokoro-v1.0.onnx", alias="KOKORO_MODEL_PATH")
    kokoro_voices_path: str = Field(default="models/kokoro/voices-v1.0.bin", alias="KOKORO_VOICES_PATH")
    kokoro_python_executable: str = Field(default="", alias="KOKORO_PYTHON_EXECUTABLE")

    # Optional Premium Cloud TTS Providers
    elevenlabs_api_key: str = Field(default="", alias="ELEVENLABS_API_KEY")
    elevenlabs_voice_id: str = Field(default="JBFqnCBsd6RMkjVDRZzb", alias="ELEVENLABS_VOICE_ID")
    elevenlabs_model_id: str = Field(default="eleven_multilingual_v2", alias="ELEVENLABS_MODEL_ID")
    google_tts_api_key: str = Field(default="", alias="GOOGLE_TTS_API_KEY")

    # Optional Lightweight Fallback: Piper TTS
    piper_executable: str = Field(default="", alias="PIPER_EXECUTABLE")
    piper_voice_model: str = Field(default="", alias="PIPER_VOICE_MODEL")
    piper_arabic_model: str = Field(default="", alias="PIPER_ARABIC_MODEL")

    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_base_url: str = Field(default="https://api.openai.com/v1", alias="OPENAI_BASE_URL")
    groq_whisper_model: str = Field(default="whisper-large-v3-turbo", alias="GROQ_WHISPER_MODEL")

    # Phase 7: Windows PC Agent Security & Allowlists
    pc_agent_token: str = Field(default="", alias="PC_AGENT_TOKEN")
    pc_allowed_dirs: str = Field(default="", alias="PC_ALLOWED_DIRS")
    pc_allowed_domains: str = Field(
        default="google.com,github.com,docs.python.org,wikipedia.org,youtube.com",
        alias="PC_ALLOWED_DOMAINS",
    )
    pc_configured_games_json: str = Field(default="{}", alias="PC_CONFIGURED_GAMES_JSON")
    pc_approved_scripts_dir: str = Field(
        default="scripts/approved",
        alias="PC_APPROVED_SCRIPTS_DIR",
    )
    pc_screenshots_dir: str = Field(
        default="data/screenshots",
        alias="PC_SCREENSHOTS_DIR",
    )

    # Phase 8: Official Meta WhatsApp Cloud API (tokens strictly in .env only)
    whatsapp_enabled: bool = Field(default=True, alias="WHATSAPP_ENABLED")
    whatsapp_graph_version: str = Field(default="v21.0", alias="WHATSAPP_GRAPH_VERSION")
    whatsapp_phone_number_id: str = Field(default="", alias="WHATSAPP_PHONE_NUMBER_ID")
    whatsapp_business_account_id: str = Field(default="", alias="WHATSAPP_BUSINESS_ACCOUNT_ID")
    whatsapp_access_token: str = Field(default="", alias="WHATSAPP_ACCESS_TOKEN")
    whatsapp_verify_token: str = Field(default="", alias="WHATSAPP_VERIFY_TOKEN")
    whatsapp_app_secret: str = Field(default="", alias="WHATSAPP_APP_SECRET")
    whatsapp_allowed_numbers: str = Field(default="", alias="WHATSAPP_ALLOWED_NUMBERS")
    whatsapp_default_template_name: str = Field(
        default="jarvis_notification",
        alias="WHATSAPP_DEFAULT_TEMPLATE_NAME",
    )
    whatsapp_default_template_language: str = Field(
        default="en_US",
        alias="WHATSAPP_DEFAULT_TEMPLATE_LANGUAGE",
    )

    # Phase 9: Mobile Companion (PWA / Android / Capacitor-ready)
    mobile_require_https_remote: bool = Field(
        default=True,
        alias="MOBILE_REQUIRE_HTTPS_REMOTE",
    )
    mobile_pairing_ttl_seconds: int = Field(
        default=300,
        alias="MOBILE_PAIRING_TTL_SECONDS",
    )
    mobile_public_base_url: str = Field(
        default="",
        alias="MOBILE_PUBLIC_BASE_URL",
    )

    # Phase 10: Persistent Automation Engine (APScheduler)
    automation_default_timezone: str = Field(
        default="Africa/Cairo",
        alias="AUTOMATION_DEFAULT_TIMEZONE",
    )
    automation_default_cpu_temp_threshold: float = Field(
        default=80.0,
        alias="AUTOMATION_DEFAULT_CPU_TEMP_THRESHOLD",
    )
    automation_threshold_poll_seconds: int = Field(
        default=30,
        alias="AUTOMATION_THRESHOLD_POLL_SECONDS",
    )

    # Phase 11: Web Intelligence (Search Providers & Epistemic Grounding)
    web_search_provider: str = Field(default="tavily", alias="WEB_SEARCH_PROVIDER")
    web_search_fallback_providers: str = Field(
        default="brave,serper,searxng",
        alias="WEB_SEARCH_FALLBACK_PROVIDERS",
    )
    web_search_timeout_seconds: float = Field(
        default=15.0,
        alias="WEB_SEARCH_TIMEOUT_SECONDS",
    )
    web_search_max_results: int = Field(default=5, alias="WEB_SEARCH_MAX_RESULTS")
    tavily_api_key: str = Field(default="", alias="TAVILY_API_KEY")
    brave_search_api_key: str = Field(default="", alias="BRAVE_SEARCH_API_KEY")
    serper_api_key: str = Field(default="", alias="SERPER_API_KEY")
    searxng_base_url: str = Field(default="", alias="SEARXNG_BASE_URL")

    model_config = SettingsConfigDict(
        env_file=str(DEFAULT_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    @property
    def is_production(self) -> bool:
        """Return True when running in a production environment."""
        return self.app_env.strip().lower() in {"production", "prod"}

    @property
    def is_cloud_mode(self) -> bool:
        """Return True when deployed in cloud mode (Render/hosted Linux), preserving local Windows mode."""
        mode = self.deployment_mode.strip().lower()
        if mode == "cloud":
            return True
        if mode == "local":
            return False
        return self.render_env.strip().lower() in {"1", "true", "yes"} or self.is_production

    @property
    def resolved_host(self) -> str:
        """Bind to 0.0.0.0 in cloud mode unless an explicit non-loopback host is configured."""
        if self.is_cloud_mode and self.backend_host.strip() in {"127.0.0.1", "localhost", ""}:
            return "0.0.0.0"
        return self.backend_host

    @property
    def resolved_port(self) -> int:
        """Prefer cloud hosting PORT env var when provided, falling back to BACKEND_PORT."""
        return int(self.port) if self.port is not None else int(self.backend_port)

    @property
    def resolved_debug(self) -> bool:
        """Force DEBUG off in cloud and production environments."""
        if self.is_cloud_mode or self.is_production:
            return False
        return self.debug

    @property
    def resolved_background_workers_enabled(self) -> bool:
        """Return whether background automation/WhatsApp loops should run in this process."""
        if self.enable_background_workers is not None:
            return bool(self.enable_background_workers)
        return True

    @property
    def cors_origins_list(self) -> List[str]:
        """Parse comma-separated CORS origins into a clean list (without trailing slashes)."""
        return [origin.strip().rstrip("/") for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def validated_cors_origins(self) -> List[str]:
        """Validate CORS origins strictly in cloud/production mode (HTTPS for non-loopback)."""
        origins = self.cors_origins_list
        if self.is_cloud_mode or self.is_production:
            for origin in origins:
                if "*" in origin:
                    raise ValueError(
                        "Wildcard CORS origins (including '*') are not permitted in cloud/production mode with credentials enabled."
                    )
                parsed = urlsplit(origin)
                hostname = (parsed.hostname or "").lower()
                if not parsed.netloc or not hostname or parsed.username or parsed.password:
                    raise ValueError(
                        f"Invalid production CORS origin '{origin}': malformed host or embedded credentials."
                    )
                if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
                    raise ValueError(
                        f"Invalid production CORS origin '{origin}': origins must not include paths, queries, or fragments."
                    )
                if parsed.scheme == "https":
                    continue
                if parsed.scheme == "http" and hostname in {"localhost", "127.0.0.1", "::1"}:
                    continue
                raise ValueError(
                    f"Invalid production CORS origin '{origin}': non-loopback production origins must use https://."
                )
        return origins

    @property
    def ai_fallback_list(self) -> List[str]:
        """Parse comma-separated AI fallback provider IDs into a clean list."""
        return [item.strip().lower() for item in self.ai_fallback_providers.split(",") if item.strip()]

    @property
    def resolved_vector_db_path(self) -> Path:
        """Resolve local vector DB path relative to project root and ensure parent exists."""
        vec_path = Path(self.memory_vector_db_path)
        if not vec_path.is_absolute():
            vec_path = (PROJECT_ROOT / vec_path).resolve()
        vec_path.parent.mkdir(parents=True, exist_ok=True)
        return vec_path

    def resolve_project_path(self, raw_path: str) -> Path:
        """Resolve a relative project path against PROJECT_ROOT."""
        p = Path(raw_path)
        if not p.is_absolute():
            p = (PROJECT_ROOT / p).resolve()
        return p

    @property
    def resolved_log_file(self) -> Optional[Path]:
        """Resolve log file path locally; omit default ephemeral file logging in cloud mode."""
        raw_log_file = self.log_file.strip()
        if not raw_log_file:
            return None
        if self.is_cloud_mode and raw_log_file == "logs/jarvis.log":
            return None
        log_path = Path(raw_log_file)
        if not log_path.is_absolute():
            log_path = PROJECT_ROOT / log_path
        log_path.parent.mkdir(parents=True, exist_ok=True)
        return log_path

    @property
    def uses_postgres(self) -> bool:
        """Return True when the configured database targets PostgreSQL."""
        return self.resolved_database_url.startswith("postgresql")

    @property
    def resolved_database_url(self) -> str:
        """Normalize Postgres/Neon URLs and resolve relative SQLite paths against project root."""
        raw_url = self.database_url.strip()
        if raw_url.startswith("postgres://"):
            return "postgresql+psycopg://" + raw_url[len("postgres://") :]
        if raw_url.startswith("postgresql://"):
            return "postgresql+psycopg://" + raw_url[len("postgresql://") :]

        prefix = "sqlite:///./"
        if raw_url.startswith(prefix):
            rel_path = raw_url[len(prefix) :]
            abs_path = (PROJECT_ROOT / rel_path).resolve()
            abs_path.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{abs_path.as_posix()}"

        abs_prefix = "sqlite:///"
        if raw_url.startswith(abs_prefix) and not raw_url.endswith(":memory:"):
            raw_path = raw_url[len(abs_prefix) :]
            db_path = Path(raw_path)
            if db_path.parent:
                db_path.parent.mkdir(parents=True, exist_ok=True)

        return raw_url


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
