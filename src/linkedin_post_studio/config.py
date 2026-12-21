from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from platformdirs import user_data_path
from pydantic import (
    BaseModel,
    Field,
    SecretStr,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from linkedin_post_studio.domain.trends import TrendSource

APP_NAME = "linkedin-post-studio"
APP_DIR = user_data_path(APP_NAME, appauthor=False)
# Balanced default: ~3x smaller first-run download than bge-large with close retrieval quality.
DEFAULT_EMBEDDING_MODEL = "BAAI/bge-base-en-v1.5"
EmbeddingDevice = Literal["auto", "cpu", "cuda", "mps"]

_TOML_OVERRIDE: ContextVar[dict[str, Any] | None] = ContextVar(
    "_TOML_OVERRIDE", default=None
)


@dataclass(frozen=True)
class LlmProviderSpec:
    id: str
    label: str
    short_label: str
    aliases: tuple[str, ...]
    bare_prefixes: tuple[str, ...]
    max_temperature: float
    models: tuple[str, ...]
    api_key_url: str = ""
    requires_api_key: bool = True
    default_base_url: str = ""


LLM_PROVIDER_SPECS: tuple[LlmProviderSpec, ...] = (
    LlmProviderSpec(
        id="gemini",
        label="Google Gemini",
        short_label="Google Gemini",
        aliases=("gemini", "google"),
        bare_prefixes=("gemini-",),
        max_temperature=2.0,
        models=(
            "gemini-3.5-flash-lite",
            "gemini-3.8-flash",
            "gemini-4-hydrogen",
            "gemini-4-neon",
            "gemini-4-carbon",
        ),
        api_key_url="https://aistudio.google.com/apikey",
    ),
    LlmProviderSpec(
        id="openai",
        label="OpenAI (ChatGPT)",
        short_label="OpenAI",
        aliases=("openai",),
        bare_prefixes=("gpt-", "o1", "o3", "o4"),
        max_temperature=2.0,
        models=(
            "gpt-6.2-sol",
            "gpt-6.2-astra",
            "gpt-6.1-terra",
            "gpt-6-luna",
            "gpt-5.4",
            "gpt-5.4-mini",
        ),
        api_key_url="https://platform.openai.com/api-keys",
    ),
    LlmProviderSpec(
        id="anthropic",
        label="Anthropic (Claude)",
        short_label="Anthropic",
        aliases=("anthropic", "claude"),
        bare_prefixes=("claude-",),
        max_temperature=1.0,
        models=(
            "claude-sonnet-5-5",
            "claude-opus-5-5",
            "claude-haiku-5-5",
            "claude-fable-5-2",
            "claude-sonnet-4-6",
            "claude-opus-4-6",
        ),
        api_key_url="https://console.anthropic.com/settings/keys",
    ),
    LlmProviderSpec(
        id="ollama",
        label="Ollama (Local)",
        short_label="Ollama",
        aliases=("ollama",),
        bare_prefixes=(),
        max_temperature=2.0,
        models=(
            "llama3.2",
            "qwen2.5:7b",
            "gemma3:4b",
            "mistral",
        ),
        api_key_url="https://ollama.com/download",
        requires_api_key=False,
        default_base_url="http://localhost:11434",
    ),
)


def resolve_llm_provider(model: str) -> LlmProviderSpec | None:
    """Resolve ``<provider>/<model>`` or a bare model ID to its provider spec."""
    cleaned = model.strip().lower()
    if not cleaned:
        return None
    if "/" in cleaned:
        prefix = cleaned.split("/", 1)[0].strip()
        for spec in LLM_PROVIDER_SPECS:
            if prefix in spec.aliases:
                return spec
        return None
    for spec in LLM_PROVIDER_SPECS:
        if cleaned.startswith(spec.bare_prefixes):
            return spec
    return None


@dataclass(frozen=True)
class EmbeddingModelPreset:
    model_name: str
    label: str
    description: str
    size_hint: str


EMBEDDING_MODEL_PRESETS: tuple[EmbeddingModelPreset, ...] = (
    EmbeddingModelPreset(
        model_name=DEFAULT_EMBEDDING_MODEL,
        label="BGE Base EN v1.5 (Balanced · Default)",
        description="Strong retrieval accuracy with lower memory usage and faster local embedding.",
        size_hint="~440 MB",
    ),
    EmbeddingModelPreset(
        model_name="BAAI/bge-large-en-v1.5",
        label="BGE Large EN v1.5 (Highest quality)",
        description="Best semantic retrieval quality for English posts; larger download and memory footprint.",
        size_hint="~1.3 GB",
    ),
    EmbeddingModelPreset(
        model_name="BAAI/bge-small-en-v1.5",
        label="BGE Small EN v1.5 (Fast & compact)",
        description="Lightweight BGE model well suited to CPU-only machines and quick startup.",
        size_hint="~130 MB",
    ),
    EmbeddingModelPreset(
        model_name="all-MiniLM-L6-v2",
        label="MiniLM L6 v2 (Ultra-lightweight)",
        description="Very fast general-purpose sentence embeddings with minimal disk and RAM footprint.",
        size_hint="~90 MB",
    ),
)


def default_local_model_path(model_name: str, base_dir: Path | None = None) -> Path:
    root = base_dir if base_dir is not None else APP_DIR
    segments = [
        segment.strip()
        for segment in model_name.replace("\\", "/").split("/")
        if segment.strip()
    ]
    raw_slug = segments[-1] if segments else ""
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_slug).strip("._")
    if not slug or slug in {".", ".."}:
        slug = "model"
    return root / "models" / slug


def ensure_app_dirs(config: AppConfig) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    Path(config.storage.db_path).parent.mkdir(parents=True, exist_ok=True)
    Path(config.embedding.local_model_path).parent.mkdir(parents=True, exist_ok=True)


def resolve_config_path(explicit_path: Path | None = None) -> Path:
    if explicit_path is not None:
        return explicit_path
    if env_path := os.getenv("LIPS_CONFIG", "").strip():
        return Path(env_path).expanduser()
    config_toml = "config.toml"
    if Path(config_toml).is_file():
        return Path(config_toml).resolve()
    return APP_DIR / config_toml


def resolve_secrets_path(explicit_path: Path | None = None) -> Path:
    if explicit_path is not None:
        return explicit_path
    return APP_DIR / "secrets.toml"


def _deep_merge_dicts(
    base: dict[str, Any], override: Mapping[str, Any]
) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        existing = merged.get(key)
        if isinstance(existing, dict) and isinstance(value, Mapping):
            merged[key] = _deep_merge_dicts(existing, value)
        else:
            merged[key] = value
    return merged


class _MappingSettingsSource(PydanticBaseSettingsSource):
    def __init__(self, settings_cls: type[BaseSettings], data: dict[str, Any]) -> None:
        super().__init__(settings_cls)
        self._data = data

    def get_field_value(
        self, field: FieldInfo, field_name: str
    ) -> tuple[Any, str, bool]:
        return self._data.get(field_name), field_name, False

    def __call__(self) -> dict[str, Any]:
        return dict(self._data)


def _load_merged_toml_files(toml_files: tuple[Path, ...]) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for path in toml_files:
        if not path.is_file():
            continue
        with path.open("rb") as fh:
            parsed = tomllib.load(fh)
        merged = _deep_merge_dicts(merged, parsed)
    return merged


class _NonBlankEnvSettingsSource(EnvSettingsSource):
    """Omits blank/whitespace environment variables so lower-priority sources apply."""

    def _load_env_vars(self) -> Mapping[str, str | None]:
        raw = super()._load_env_vars()
        return {
            key: value
            for key, value in raw.items()
            if value is not None and value.strip()
        }


def load_config_from_toml_text(raw_text: str) -> AppConfig:
    """Parse TOML text into AppConfig while preserving environment variable overrides."""
    parsed = tomllib.loads(raw_text)
    token = _TOML_OVERRIDE.set(parsed)
    try:
        return AppConfig()
    finally:
        _TOML_OVERRIDE.reset(token)


class PersistenceSettings(BaseModel):
    db_path: Path = Field(default=APP_DIR / "archive.db")
    post_get_all_page_size: int = Field(default=10, ge=1, le=200)

    @field_validator("db_path", mode="before")
    @classmethod
    def _validate_db_path_not_blank(cls, value: Any) -> Any:
        # Reject blank strings before pathlib turns "" into Path(".").
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise ValueError("db_path cannot be blank.")
            return stripped
        return value


class EmbeddingSettings(BaseModel):
    model_name: str = Field(default=DEFAULT_EMBEDDING_MODEL)
    local_model_path: Path = Field(
        default_factory=lambda: default_local_model_path(DEFAULT_EMBEDDING_MODEL)
    )
    # PyTorch execution device: "auto" selects cuda -> mps -> cpu at runtime.
    device: EmbeddingDevice = "auto"

    @field_validator("model_name")
    @classmethod
    def _validate_model_name_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Embedding model_name must not be empty.")
        return stripped

    @model_validator(mode="before")
    @classmethod
    def _derive_local_model_path(cls, data: Any) -> Any:
        # Derive local_model_path from model_name when omitted or blank so the static type stays Path.
        if not isinstance(data, Mapping):
            return data
        raw_path = data.get("local_model_path")
        if raw_path is not None and not (
            isinstance(raw_path, str) and not raw_path.strip()
        ):
            return data
        model_name = data.get("model_name", DEFAULT_EMBEDDING_MODEL)
        if isinstance(model_name, str) and model_name.strip():
            return {
                **data,
                "local_model_path": default_local_model_path(model_name),
            }
        return data


class DraftingSettings(BaseModel):
    voice_examples_count: int = Field(default=3, ge=0, le=10)
    knowledge_examples_count: int = Field(default=5, ge=0, le=20)
    draft_history_limit: int = Field(default=5, ge=1, le=10)


_CAT_BUSINESS = "Business & Finance"

TREND_SOURCE_CATEGORIES: tuple[str, ...] = (
    _CAT_BUSINESS,
    "Technology",
    "Politics",
    "Science",
    "Sports",
    "Culture & Lifestyle",
)

DEFAULT_TREND_SOURCES: tuple[TrendSource, ...] = (
    TrendSource(
        name="CNBC",
        target="cnbc.com",
        category=_CAT_BUSINESS,
        enabled=True,
    ),
    TrendSource(
        name="AP News",
        target="apnews.com",
        category=_CAT_BUSINESS,
        enabled=False,
    ),
    TrendSource(
        name="EU-Startups",
        target="eu-startups.com",
        category=_CAT_BUSINESS,
        enabled=False,
    ),
    TrendSource(
        name="Ars Technica",
        target="arstechnica.com",
        category="Technology",
        enabled=True,
    ),
    TrendSource(
        name="TechCrunch",
        target="techcrunch.com",
        category="Technology",
        enabled=True,
    ),
    TrendSource(
        name="Tech.eu",
        target="tech.eu",
        category="Technology",
        enabled=False,
    ),
    TrendSource(
        name="Politico Europe",
        target="politico.eu",
        category="Politics",
        enabled=True,
    ),
    TrendSource(
        name="BBC News",
        target="bbc.com",
        category="Politics",
        enabled=False,
    ),
    TrendSource(
        name="Phys.org",
        target="phys.org",
        category="Science",
        enabled=False,
    ),
    TrendSource(
        name="ScienceDaily",
        target="sciencedaily.com",
        category="Science",
        enabled=False,
    ),
    TrendSource(
        name="ESPN",
        target="espn.com",
        category="Sports",
        enabled=False,
    ),
    TrendSource(
        name="The Guardian",
        target="theguardian.com",
        category="Culture & Lifestyle",
        enabled=True,
    ),
    TrendSource(
        name="NPR",
        target="npr.org",
        category="Culture & Lifestyle",
        enabled=False,
    ),
)


TREND_FRESHNESS_OPTIONS: tuple[tuple[int, str], ...] = (
    (1, "Past 24h"),
    (7, "Past week"),
    (30, "Past month"),
    (365, "Past year"),
    (0, "Any time"),
)


def freshness_label(recency_days: int) -> str:
    """Return a concise human-readable freshness label for a recency_days value."""
    for days, label in TREND_FRESHNESS_OPTIONS:
        if recency_days == days:
            return label
    return f"Last {recency_days}d"


def default_trend_sources() -> list[TrendSource]:
    return [source.model_copy() for source in DEFAULT_TREND_SOURCES]


class TrendsSettings(BaseModel):
    max_results: int = Field(default=5, ge=1, le=10)
    # 0 means "Any time" (no recency filter).
    recency_days: int = Field(default=30, ge=0, le=365)
    sources: list[TrendSource] = Field(default_factory=default_trend_sources)


class LlmSettings(BaseModel):
    api_key: SecretStr = Field(default_factory=lambda: SecretStr(""))
    model: str = Field(default="gemini/gemini-3.5-flash-lite")
    base_url: str = Field(default="")
    temperature: float = Field(default=0.65, ge=0.0, le=2.0)
    max_tokens: int = Field(default=4096, ge=128, le=65536)

    @field_validator("model")
    @classmethod
    def _validate_model_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("LLM model must not be empty.")
        return stripped

    @field_validator("temperature")
    @classmethod
    def _validate_provider_temperature(
        cls, value: float, info: ValidationInfo
    ) -> float:
        # Validate on `temperature` rather than at model level so Pydantic reports
        # loc=("writer_llm", "temperature"), mapping inline GUI errors automatically.
        # Relies on `model` being declared before `temperature`.
        model = info.data.get("model")
        if isinstance(model, str):
            spec = resolve_llm_provider(model)
            if spec is not None and value > spec.max_temperature:
                raise ValueError(
                    f"{spec.short_label} models require temperature between 0.0 and "
                    f"{spec.max_temperature}."
                )
        return value

    @property
    def has_api_key(self) -> bool:
        return bool(self.api_key.get_secret_value().strip())

    @property
    def requires_api_key(self) -> bool:
        spec = resolve_llm_provider(self.model)
        return spec.requires_api_key if spec is not None else True

    @property
    def is_configured(self) -> bool:
        return not self.requires_api_key or self.has_api_key

    @property
    def resolved_base_url(self) -> str:
        cleaned = self.base_url.strip()
        if cleaned:
            return cleaned
        spec = resolve_llm_provider(self.model)
        return spec.default_base_url if spec is not None else ""


class ResearcherLlmSettings(LlmSettings):
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)


class LoggingSettings(BaseModel):
    file_path: Path = Field(default=APP_DIR / "logs" / "lips-gui.log")
    max_size_mb: int = Field(default=2, ge=1, le=50)
    backup_count: int = Field(default=3, ge=1, le=10)

    @field_validator("file_path", mode="before")
    @classmethod
    def _validate_file_path_not_blank(cls, value: Any) -> Any:
        # Reject blank strings before pathlib turns "" into Path(".").
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise ValueError("file_path cannot be blank.")
            return stripped
        return value


class AppConfig(BaseSettings):
    storage: PersistenceSettings = Field(default_factory=PersistenceSettings)
    drafting: DraftingSettings = Field(default_factory=DraftingSettings)
    embedding: EmbeddingSettings = Field(default_factory=EmbeddingSettings)
    writer_llm: LlmSettings = Field(default_factory=LlmSettings)
    researcher_llm: ResearcherLlmSettings = Field(default_factory=ResearcherLlmSettings)
    trends: TrendsSettings = Field(default_factory=TrendsSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)

    model_config = SettingsConfigDict(env_nested_delimiter="__")

    @property
    def has_api_key(self) -> bool:
        return self.writer_llm.has_api_key

    @property
    def has_researcher_api_key(self) -> bool:
        return self.researcher_llm.has_api_key

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        override_data = _TOML_OVERRIDE.get()
        toml_data = (
            override_data
            if override_data is not None
            else _load_merged_toml_files(
                (resolve_config_path(), resolve_secrets_path())
            )
        )
        return (
            init_settings,
            _NonBlankEnvSettingsSource(settings_cls, env_nested_delimiter="__"),
            dotenv_settings,
            _MappingSettingsSource(settings_cls, toml_data),
        )


def _valid_nested_config_fields() -> dict[str, frozenset[str]]:
    fields_by_section: dict[str, frozenset[str]] = {}
    for section_name, field_info in AppConfig.model_fields.items():
        annotation = field_info.annotation
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            fields_by_section[section_name] = frozenset(annotation.model_fields)
    return fields_by_section


def detect_env_overrides(
    environ: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Return dotted config keys actively overridden by environment variables.

    Maps nested ``SECTION__FIELD`` variables to ``"section.field"`` and
    ``LIPS_CONFIG`` to ``"config_path"``.
    """
    env = os.environ if environ is None else environ
    valid_sections = _valid_nested_config_fields()
    overrides: dict[str, str] = {}

    for env_key, raw_value in env.items():
        if not raw_value.strip():
            continue

        if env_key == "LIPS_CONFIG":
            overrides["config_path"] = env_key
            continue

        parts = env_key.lower().split("__")
        if len(parts) != 2:
            continue
        section, field = parts
        if field in valid_sections.get(section, ()):
            overrides[f"{section}.{field}"] = env_key

    return overrides


class ConfigurationError(Exception):
    """Raised when required application configuration is missing or invalid."""

    def __init__(self, message: str, hint: str | None = None) -> None:
        super().__init__(message)
        self.hint = hint
