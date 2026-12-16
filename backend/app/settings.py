"""Validated configuration with file-based secret support.

The local developer profile intentionally uses SQLite so the application can be
run on Windows before Docker/WSL is installed. Compose overrides it with
PostgreSQL/PostGIS. Secret values are read at the point of use and are never
included in serialized settings or startup logs.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlparse

from pydantic import BeforeValidator, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def _csv(value: object) -> object:
    if isinstance(value, str):
        return [item.strip().lower() for item in value.split(",") if item.strip()]
    return value


ProviderList = Annotated[
    list[Literal["ollama", "openai"]],
    NoDecode,
    BeforeValidator(_csv),
]
CsvList = Annotated[list[str], NoDecode, BeforeValidator(_csv)]


def _default_providers() -> list[Literal["ollama", "openai"]]:
    return ["openai", "ollama"]


_ALLOWED_OPENAI_BASE_URLS = frozenset(
    {
        "https://api.openai.com/v1",
        "https://us.api.openai.com/v1",
    }
)


class Settings(BaseSettings):
    """Runtime configuration shared by API, workers, and tests."""

    model_config = SettingsConfigDict(
        env_file=(".env", ".env.local"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "Last Mile Mumbai"
    app_version: str = "0.1.0"
    app_env: Literal["test", "demo", "development", "production"] = "development"
    public_origin: str = "http://localhost:5173"
    api_prefix: str = "/api/v1"
    log_level: str = "INFO"
    demo_auth_enabled: bool = True
    enforce_idempotency: bool = False
    idempotency_max_body_bytes: int = 1_000_000
    idempotency_pending_ttl_s: int = 120
    websocket_max_message_bytes: int = 8_192
    websocket_max_connections: int = 100
    agent_gate_timeout_s: int = Field(default=900, ge=30, le=86_400)
    agent_command_watchdog_s: int = Field(default=120, ge=10, le=3_600)
    agent_recovery_batch_size: int = Field(default=100, ge=1, le=1_000)
    websocket_ticket_ttl_s: int = Field(default=30, ge=1, le=30)
    websocket_ticket_rate_limit: int = Field(default=10, ge=1, le=100)
    websocket_ticket_rate_window_s: int = Field(default=60, ge=1, le=3_600)

    # OTLP export is deliberately opt-in. The lightweight laptop path keeps
    # Prometheus metrics in-process and makes no telemetry network connection.
    observability_enabled: bool = False
    otel_exporter_otlp_endpoint: str | None = None
    otel_allowed_hosts: CsvList = Field(default_factory=lambda: ["otel-collector"])
    otel_export_timeout_s: float = Field(default=5.0, gt=0, le=30)
    otel_trace_sample_ratio: float = Field(default=1.0, ge=0, le=1)
    otel_log_export_enabled: bool = True

    oidc_issuer: str = "http://localhost:8081/realms/last-mile"
    oidc_internal_jwks_url: str = (
        "http://localhost:8081/realms/last-mile/protocol/openid-connect/certs"
    )
    oidc_audience: str = "last-mile-api"
    oidc_client_id: str = "last-mile-web"
    oidc_allowed_jwks_hosts: CsvList = Field(
        default_factory=lambda: ["localhost", "127.0.0.1", "keycloak"]
    )

    database_url: str = "sqlite+aiosqlite:///./last_mile_mumbai.db"
    database_url_file: Path | None = None
    auto_create_schema: bool = True
    checkpoint_database_url: str | None = None
    checkpoint_database_url_file: Path | None = None

    valkey_events_url: str | None = None
    valkey_ephemeral_url: str | None = None
    valkey_connect_timeout_s: float = Field(default=2.0, gt=0, le=30)
    valkey_socket_timeout_s: float = Field(default=2.0, gt=0, le=30)
    valkey_relay_poll_interval_s: float = Field(default=0.5, gt=0, le=60)
    valkey_retry_base_s: float = Field(default=0.25, gt=0, le=60)
    valkey_retry_max_s: float = Field(default=30.0, gt=0, le=3_600)
    valkey_outbox_batch_size: int = Field(default=100, ge=1, le=1_000)
    valkey_stream_maxlen: int = Field(default=10_000, ge=1, le=1_000_000)
    valkey_stream_key: str = "domain-events:v1"
    outbox_metrics_port: int = Field(default=9_101, ge=1_024, le=65_535)

    intake_llm_provider: Literal["ollama", "openai"] = "openai"
    intake_llm_allowed_providers: ProviderList = Field(default_factory=_default_providers)
    remote_llm_allowed: bool = True
    remote_data_policy_version: str = "fully-synthetic-only-v1"
    prompt_schema_hash: str = "generated-at-runtime"

    openai_api_key_file: Path = Path(".secrets/openai_api_key")
    openai_project_id: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-5.6-luna"
    openai_timeout_s: float = 30.0
    openai_app_max_retries: int = 0
    openai_max_input_chars: int = 4_000
    openai_max_estimated_input_tokens: int = 2_000
    openai_max_output_tokens: int = 1_200
    openai_max_concurrency: int = 2
    openai_daily_budget_microusd: int = 100_000
    openai_project_budget_microusd: int = 1_000_000
    openai_rate_card_path: Path = Path("config/openai-rate-cards/gpt-5.6-luna-2026-08-01.json")
    openai_rate_card_sha256: str = (
        "698bddfae2040ff59360597c6d3fdc6cbbe4c7aac1279c3fe48404130bd688ba"
    )
    openai_reasoning_effort: Literal["none", "low"] = "none"

    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3.5:4b"
    ollama_model_digest: str = "unverified-local-development"
    ollama_model_license_sha256: str = "unverified-local-development"
    ollama_timeout_s: float = 60.0
    ollama_allowed_hosts: CsvList = Field(
        default_factory=lambda: ["localhost", "127.0.0.1", "ollama"]
    )

    osrm_url: str | None = None
    osrm_timeout_s: float = 3.0
    osrm_allowed_hosts: CsvList = Field(default_factory=lambda: ["localhost", "127.0.0.1", "osrm"])
    osrm_network_hash: str = "synthetic-mumbai-network-v1"
    sumo_control_url: str | None = None
    simulation_seed: int = 20260801
    study_name: str = "Last Mile Mumbai Synthetic Study"
    study_boundary_name: str = "Mumbai synthetic study boundary"

    audio_quarantine_dir: Path = Path(".runtime/audio-quarantine")
    audio_promoted_dir: Path = Path(".runtime/operational-audio")
    max_audio_bytes: int = 15_000_000
    max_audio_duration_s: int = 180
    audio_quarantine_ttl_s: int = 900
    object_store_backend: Literal["filesystem", "s3"] = "filesystem"
    object_store_filesystem_root: Path | None = None
    object_store_ordinary_internal_endpoint: str = "http://localhost:8333"
    object_store_ordinary_public_endpoint: str = "http://localhost:8333"
    object_store_region: str = "local"
    object_store_path_style: bool = True
    object_store_operational_audio_bucket: str = "operational-audio"
    object_store_artifact_bucket: str = "experiment-artifacts"
    object_store_ordinary_access_key_file: Path | None = Path(".secrets/ordinary_s3_access_key")
    object_store_ordinary_secret_key_file: Path | None = Path(".secrets/ordinary_s3_secret_key")
    object_store_max_concurrency: int = Field(default=4, ge=1, le=32)
    object_store_connect_timeout_s: float = Field(default=2.0, gt=0, le=30)
    object_store_read_timeout_s: float = Field(default=15.0, gt=0, le=120)
    object_store_presign_max_ttl_s: int = Field(default=300, ge=1, le=900)
    faster_whisper_model_path: Path = Path(".runtime/models/faster-whisper")
    faster_whisper_device: str = "cpu"
    faster_whisper_compute_type: str = "int8"

    cors_origins: CsvList = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    @field_validator("openai_app_max_retries")
    @classmethod
    def validate_retry_count(cls, value: int) -> int:
        if value not in (0, 1):
            raise ValueError("OPENAI_APP_MAX_RETRIES must be 0 or 1")
        return value

    @field_validator("openai_base_url")
    @classmethod
    def validate_openai_base_url(cls, value: str) -> str:
        normalized = value.strip().rstrip("/").lower()
        if normalized not in _ALLOWED_OPENAI_BASE_URLS:
            raise ValueError(
                "OPENAI_BASE_URL must be an explicitly allow-listed official OpenAI API URL"
            )
        return normalized

    @field_validator("valkey_events_url", "valkey_ephemeral_url")
    @classmethod
    def validate_valkey_events_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        normalized = value.strip()
        parsed = urlparse(normalized)
        if parsed.scheme not in {"valkey", "valkeys"} or not parsed.hostname:
            raise ValueError("Valkey URLs must use valkey:// or valkeys:// with a host")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError(
                "Valkey URLs must not contain credentials, query parameters, or fragments"
            )
        if parsed.path not in {"", "/", "/0"}:
            raise ValueError("Valkey URLs must select database 0")
        return normalized

    @field_validator("valkey_stream_key")
    @classmethod
    def validate_valkey_stream_key(cls, value: str) -> str:
        normalized = value.strip()
        if (
            not normalized
            or len(normalized) > 128
            or any(
                character
                not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:._-"
                for character in normalized
            )
        ):
            raise ValueError("VALKEY_STREAM_KEY contains unsupported characters")
        return normalized

    @field_validator("otel_exporter_otlp_endpoint")
    @classmethod
    def validate_otel_exporter_endpoint(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        normalized = value.strip().rstrip("/")
        parsed = urlparse(normalized)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("OTEL_EXPORTER_OTLP_ENDPOINT must be an absolute HTTP(S) URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError(
                "OTEL_EXPORTER_OTLP_ENDPOINT must not contain credentials, query, or fragment"
            )
        if parsed.path not in {"", "/"}:
            raise ValueError("OTEL_EXPORTER_OTLP_ENDPOINT must not contain a path")
        return normalized

    @field_validator(
        "object_store_ordinary_internal_endpoint",
        "object_store_ordinary_public_endpoint",
    )
    @classmethod
    def validate_object_store_endpoint(cls, value: str) -> str:
        normalized = value.strip().rstrip("/")
        parsed = urlparse(normalized)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Object-store endpoints must be absolute HTTP(S) URLs")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError(
                "Object-store endpoints must not contain credentials, query, or fragment"
            )
        if parsed.path not in {"", "/"}:
            raise ValueError("Object-store endpoints must not contain a path")
        return normalized

    @field_validator(
        "object_store_operational_audio_bucket",
        "object_store_artifact_bucket",
    )
    @classmethod
    def validate_ordinary_bucket_name(cls, value: str) -> str:
        normalized = value.strip().lower()
        if (
            not 3 <= len(normalized) <= 63
            or normalized[0] not in "abcdefghijklmnopqrstuvwxyz0123456789"
            or normalized[-1] not in "abcdefghijklmnopqrstuvwxyz0123456789"
            or any(
                character not in "abcdefghijklmnopqrstuvwxyz0123456789-."
                for character in normalized
            )
            or ".." in normalized
        ):
            raise ValueError("Object-store bucket name is not a valid bounded S3 bucket name")
        return normalized

    @field_validator(
        "openai_timeout_s",
        "osrm_timeout_s",
        "openai_max_input_chars",
        "openai_max_estimated_input_tokens",
        "openai_max_output_tokens",
        "openai_max_concurrency",
        "openai_daily_budget_microusd",
        "openai_project_budget_microusd",
        "max_audio_bytes",
        "max_audio_duration_s",
        "audio_quarantine_ttl_s",
        "object_store_max_concurrency",
        "object_store_connect_timeout_s",
        "object_store_read_timeout_s",
        "object_store_presign_max_ttl_s",
        "idempotency_max_body_bytes",
        "idempotency_pending_ttl_s",
        "websocket_max_message_bytes",
        "websocket_max_connections",
        "outbox_metrics_port",
        "agent_gate_timeout_s",
        "agent_command_watchdog_s",
        "agent_recovery_batch_size",
    )
    @classmethod
    def positive_limits(cls, value: int | float) -> int | float:
        if value <= 0:
            raise ValueError("Numeric limits and budgets must be positive")
        return value

    @model_validator(mode="after")
    def validate_provider_policy(self) -> Settings:
        if self.observability_enabled:
            endpoint = self.otel_exporter_otlp_endpoint
            if endpoint is None:
                raise ValueError(
                    "OBSERVABILITY_ENABLED requires OTEL_EXPORTER_OTLP_ENDPOINT"
                )
            hostname = urlparse(endpoint).hostname
            if hostname is None or hostname.lower() not in set(self.otel_allowed_hosts):
                raise ValueError("OTLP exporter host is outside OTEL_ALLOWED_HOSTS")
        if self.valkey_retry_max_s < self.valkey_retry_base_s:
            raise ValueError("VALKEY_RETRY_MAX_S must be greater than or equal to the base delay")
        if self.intake_llm_provider not in self.intake_llm_allowed_providers:
            raise ValueError("Selected intake provider is not in the allowed provider list")
        if "openai" in self.intake_llm_allowed_providers and not self.remote_llm_allowed:
            raise ValueError("OpenAI may be allowed only when REMOTE_LLM_ALLOWED=true")
        if self.object_store_operational_audio_bucket == self.object_store_artifact_bucket:
            raise ValueError("Ordinary object-store buckets must be distinct")
        if self.object_store_backend == "s3":
            if not self.object_store_ordinary_access_key_file:
                raise ValueError("S3 ordinary storage requires an access-key file")
            if not self.object_store_ordinary_secret_key_file:
                raise ValueError("S3 ordinary storage requires a secret-key file")
        if self.app_env == "production":
            if self.demo_auth_enabled:
                raise ValueError("Production forbids demo authentication")
            if not self.enforce_idempotency:
                raise ValueError("Production requires idempotency enforcement")
            if self.auto_create_schema:
                raise ValueError("Production requires migration-managed schema creation")
            if self.valkey_ephemeral_url is None:
                raise ValueError("Production OIDC WebSockets require VALKEY_EPHEMERAL_URL")
            database_url = self.resolved_database_url()
            if database_url.startswith("sqlite"):
                raise ValueError("Production requires PostgreSQL rather than SQLite")
            public_origin = urlparse(self.public_origin)
            if public_origin.scheme != "https" or not public_origin.hostname:
                raise ValueError("Production PUBLIC_ORIGIN must be an absolute HTTPS origin")
            for origin_value in self.cors_origins:
                origin = urlparse(origin_value)
                if origin.scheme != "https" or not origin.hostname:
                    raise ValueError("Production CORS origins must use absolute HTTPS origins")
            if self.public_origin.lower().rstrip("/") not in {
                origin.lower().rstrip("/") for origin in self.cors_origins
            }:
                raise ValueError("Production CORS origins must include PUBLIC_ORIGIN")
            issuer = urlparse(self.oidc_issuer)
            if issuer.scheme != "https" or not issuer.hostname:
                raise ValueError("Production OIDC issuer must be an absolute HTTPS URL")
            if issuer.username or issuer.password or issuer.query or issuer.fragment:
                raise ValueError(
                    "Production OIDC issuer must not contain credentials, query, or fragment"
                )
            jwks = urlparse(self.oidc_internal_jwks_url)
            if jwks.scheme != "https" or not jwks.hostname:
                raise ValueError("Production OIDC JWKS URL must be an absolute HTTPS URL")
            if jwks.username or jwks.password or jwks.query or jwks.fragment:
                raise ValueError(
                    "Production OIDC JWKS URL must not contain credentials, query, or fragment"
                )
            if jwks.hostname.lower() not in set(self.oidc_allowed_jwks_hosts):
                raise ValueError("Production OIDC JWKS host is outside the configured allow-list")
            expected_jwks_path = f"{issuer.path.rstrip('/')}/protocol/openid-connect/certs"
            if jwks.path.rstrip("/") != expected_jwks_path:
                raise ValueError("Production OIDC JWKS path must match the configured issuer realm")
        return self

    def resolved_database_url(self) -> str:
        return self._read_indirect_value(self.database_url_file) or self.database_url

    def resolved_checkpoint_database_url(self) -> str:
        return (
            self._read_indirect_value(self.checkpoint_database_url_file)
            or self.checkpoint_database_url
            or self.resolved_database_url()
        )

    def read_openai_api_key(self) -> SecretStr | None:
        value = self._read_indirect_value(self.openai_api_key_file)
        return SecretStr(value) if value else None

    def read_ordinary_s3_credentials(self) -> tuple[SecretStr, SecretStr] | None:
        access_key = self._read_indirect_value(self.object_store_ordinary_access_key_file)
        secret_key = self._read_indirect_value(self.object_store_ordinary_secret_key_file)
        if not access_key or not secret_key:
            return None
        return SecretStr(access_key), SecretStr(secret_key)

    def resolved_object_store_filesystem_root(self) -> Path:
        return self.object_store_filesystem_root or self.audio_promoted_dir

    @staticmethod
    def _read_indirect_value(path: Path | None) -> str | None:
        if path is None or not path.is_file():
            return None
        value = path.read_text(encoding="utf-8").strip()
        return value or None

    def safe_summary(self) -> dict[str, object]:
        """Return only values safe to expose through a readiness endpoint."""

        return {
            "app_env": self.app_env,
            "app_version": self.app_version,
            "selected_provider": self.intake_llm_provider,
            "allowed_providers": list(self.intake_llm_allowed_providers),
            "remote_llm_allowed": self.remote_llm_allowed,
            "demo_auth_enabled": self.demo_auth_enabled,
            "idempotency_enforced": self.enforce_idempotency,
            "event_delivery_configured": self.valkey_events_url is not None,
            "event_delivery_stream": self.valkey_stream_key,
            "websocket_ticket_store_configured": self.valkey_ephemeral_url is not None,
            "observability_enabled": self.observability_enabled,
            "otel_log_export_enabled": (
                self.observability_enabled and self.otel_log_export_enabled
            ),
            "oidc_issuer": self.oidc_issuer,
            "openai_base_url": self.openai_base_url,
            "openai_model": self.openai_model,
            "openai_key_configured": self.read_openai_api_key() is not None,
            "ollama_model": self.ollama_model,
            "local_asr_model_configured": self.faster_whisper_model_path.is_dir(),
            "local_asr_device": self.faster_whisper_device,
            "ordinary_object_store_backend": self.object_store_backend,
            "simulation_seed": self.simulation_seed,
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    """Test helper used after changing environment variables."""

    get_settings.cache_clear()
