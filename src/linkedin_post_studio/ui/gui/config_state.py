"""Pure NiceGUI-free view/edit state machine for application configuration.

Responsibilities:
- Edit buffer isolation: snapshots active settings into ``form_values`` so in-progress
  edits can be validated or discarded without mutating the live ``AppConfig``.
- 12-factor env-lock enforcement: ignores UI mutations for fields overridden by
  environment variables so runtime env precedence is never silently clobbered.
- 3-state secret editing: tracks API key changes as ``keep``, ``set``, or ``clear``
  without ever populating secret material into form inputs.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import SecretStr, ValidationError

from linkedin_post_studio.app_context import AppContext, ContextBusyError
from linkedin_post_studio.config import (
    EMBEDDING_MODEL_PRESETS,
    LLM_PROVIDER_SPECS,
    TREND_FRESHNESS_OPTIONS,
    TREND_SOURCE_CATEGORIES,
    AppConfig,
    LlmSettings,
    detect_env_overrides,
    ensure_app_dirs,
    freshness_label,
    resolve_llm_provider,
    resolve_secrets_path,
)
from linkedin_post_studio.config_store import ApiKeyAction, save_config
from linkedin_post_studio.domain.trends import TrendSource, TrendSourceKind

logger = logging.getLogger(__name__)

LlmSection = Literal["writer_llm", "researcher_llm"]
LLM_SECTIONS: tuple[LlmSection, ...] = ("writer_llm", "researcher_llm")

_SECRET_HINTS = ("key", "secret", "token", "password")
_EMBEDDING_MODEL_FIELD = "embedding.model_name"
_EMBEDDING_LOCAL_PATH_FIELD = "embedding.local_model_path"
_TREND_SOURCES_FIELD = "trends.sources"
# Excluded from the generic form buffer: api_key fields use 3-state secret controls
# and local_model_path is read-only in the GUI.
_NON_FORM_FIELDS = frozenset(
    {*(f"{section}.api_key" for section in LLM_SECTIONS), _EMBEDDING_LOCAL_PATH_FIELD}
)

LLM_PROVIDERS: dict[str, str] = {spec.id: spec.label for spec in LLM_PROVIDER_SPECS}

LLM_MODELS_BY_PROVIDER: dict[str, tuple[str, ...]] = {
    spec.id: spec.models for spec in LLM_PROVIDER_SPECS
}

_PROVIDER_BY_ALIAS: dict[str, str] = {
    alias: spec.id for spec in LLM_PROVIDER_SPECS for alias in spec.aliases
}

DEVICE_OPTIONS: dict[str, str] = {
    "auto": "Auto (CUDA -> MPS -> CPU)",
    "mps": "Apple Silicon (MPS)",
    "cuda": "NVIDIA GPU (CUDA)",
    "cpu": "CPU",
}


def _canonical_provider(raw_provider: str) -> str:
    cleaned = raw_provider.strip().lower()
    return _PROVIDER_BY_ALIAS.get(cleaned, cleaned)


def provider_prefix(full_model: str | None) -> str:
    """Return the canonical provider ID for ``full_model``, or ``''``."""
    cleaned = (full_model or "").strip()
    if not cleaned:
        return ""
    if spec := resolve_llm_provider(cleaned):
        return spec.id
    if "/" in cleaned:
        raw_provider, _ = cleaned.split("/", 1)
        return raw_provider.strip().lower()
    return ""


def split_llm_model(full_model: str | None) -> tuple[str, str]:
    """Split a model ID into ``(provider, model_name)`` or ``('custom', raw)``."""
    cleaned = (full_model or "").strip()
    if not cleaned:
        return ("custom", "")
    spec = resolve_llm_provider(cleaned)
    if spec is not None:
        if "/" in cleaned:
            _, model_name = cleaned.split("/", 1)
            return (spec.id, model_name.strip())
        return (spec.id, cleaned)
    return ("custom", cleaned)


def join_llm_model(provider: str, model_name: str) -> str:
    """Combine provider and model name without double-prefixing full IDs."""
    cleaned_model = model_name.strip()
    if not cleaned_model:
        return ""
    if "/" in cleaned_model:
        raw_provider, raw_name = cleaned_model.split("/", 1)
        raw_provider = raw_provider.strip()
        raw_name = raw_name.strip()
        if not raw_provider or not raw_name or raw_name.endswith("/"):
            return ""
        spec = resolve_llm_provider(cleaned_model)
        canonical_prefix = spec.id if spec is not None else raw_provider
        return f"{canonical_prefix}/{raw_name}"
    canonical = _canonical_provider(provider)
    if canonical in LLM_PROVIDERS:
        return f"{canonical}/{cleaned_model}"
    return cleaned_model


def llm_models_for_provider(
    provider: str, current_model_name: str | None = None
) -> list[str]:
    """Return curated models for ``provider``, appending a custom model when present."""
    canonical = _canonical_provider(provider)
    models = list(LLM_MODELS_BY_PROVIDER.get(canonical, ()))
    cleaned = (current_model_name or "").strip()
    if cleaned and cleaned not in models:
        models.append(cleaned)
    return models


def embedding_model_options(current_model: str | None = None) -> dict[str, str]:
    """Return preset embedding model options, preserving an unlisted active model."""
    options = {
        preset.model_name: f"{preset.label} ({preset.size_hint})"
        for preset in EMBEDDING_MODEL_PRESETS
    }
    cleaned = (current_model or "").strip()
    if cleaned and cleaned not in options:
        options[cleaned] = f"{cleaned} (Custom)"
    return options


def group_trend_sources_by_category(
    sources: list[TrendSource],
) -> list[tuple[str, list[TrendSource]]]:
    """Group trend sources in curated area order, followed by custom areas and Other."""
    grouped: dict[str, list[TrendSource]] = {}
    for source in sources:
        label = source.category.strip() or "Other"
        grouped.setdefault(label, []).append(source)
    ordered_keys = [cat for cat in TREND_SOURCE_CATEGORIES if cat in grouped]
    ordered_keys.extend(
        cat for cat in grouped if cat not in TREND_SOURCE_CATEGORIES and cat != "Other"
    )
    if "Other" in grouped:
        ordered_keys.append("Other")
    return [(key, grouped[key]) for key in ordered_keys]


def trend_category_options(current: str) -> list[str]:
    """Return curated area labels, appending a non-empty custom category when present."""
    options = list(TREND_SOURCE_CATEGORIES)
    cleaned = current.strip()
    if cleaned and cleaned not in options:
        options.append(cleaned)
    return options


def trend_freshness_options(current_days: int) -> dict[str, str]:
    """Return freshness select options keyed by stringified days, preserving custom values."""
    options = {str(days): label for days, label in TREND_FRESHNESS_OPTIONS}
    key = str(current_days)
    if key not in options:
        options[key] = freshness_label(current_days)
    return options


def format_config_value(key: str, value: Any, *, reveal_secrets: bool) -> str:
    is_secret_str = isinstance(value, SecretStr)
    raw = value.get_secret_value() if is_secret_str else value
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return "—"
    is_secret = is_secret_str or any(hint in key.lower() for hint in _SECRET_HINTS)
    if is_secret and not reveal_secrets:
        return "••••••••"
    if isinstance(raw, (list, tuple, set)):
        return ", ".join(str(x) for x in raw)
    return str(raw)


def _copy_form_value(raw_value: Any) -> Any:
    if isinstance(raw_value, Path):
        return str(raw_value)
    if isinstance(raw_value, list):
        return [dict(item) if isinstance(item, dict) else item for item in raw_value]
    return raw_value


def _flatten_config(config: AppConfig) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for section_name, section_data in config.model_dump().items():
        if not isinstance(section_data, dict):
            continue
        for field_name, raw_value in section_data.items():
            field_key = f"{section_name}.{field_name}"
            if field_key in _NON_FORM_FIELDS:
                continue
            values[field_key] = _copy_form_value(raw_value)
    return values


def _clean_trend_sources(
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    cleaned_rows: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    for idx, row in enumerate(rows):
        name = str(row.get("name") or "").strip()
        target = str(row.get("target") or "").strip()
        category = str(row.get("category") or "").strip()
        if not name:
            errors[f"{_TREND_SOURCES_FIELD}.{idx}.name"] = "Source name is required."
        if not target:
            errors[f"{_TREND_SOURCES_FIELD}.{idx}.target"] = (
                "Source domain is required."
            )
        cleaned_rows.append(
            {**row, "name": name, "target": target, "category": category}
        )
    return cleaned_rows, errors


def _map_validation_errors(exc: ValidationError) -> dict[str, str]:
    errors: dict[str, str] = {}
    for err in exc.errors():
        loc = err.get("loc", ())
        key = ".".join(str(part) for part in loc) if loc else "__all__"
        if key in errors:
            continue
        msg = str(err.get("msg", "Invalid value"))
        errors[key] = msg.removeprefix("Value error, ")
    return errors


def llm_settings(config: AppConfig, section: LlmSection) -> LlmSettings:
    settings: LlmSettings = getattr(config, section)
    return settings


@dataclass
class ConfigState:
    """Pure view/edit state machine and validation for application configuration."""

    resolved_path: Path
    secrets_path: Path = field(default_factory=resolve_secrets_path)
    reveal_secrets: bool = False
    mode: Literal["view", "edit"] = "view"
    env_overrides: dict[str, str] = field(default_factory=dict)
    form_values: dict[str, Any] = field(default_factory=dict)
    api_key_inputs: dict[LlmSection, str] = field(
        default_factory=lambda: dict.fromkeys(LLM_SECTIONS, "")
    )
    clear_api_keys: dict[LlmSection, bool] = field(
        default_factory=lambda: dict.fromkeys(LLM_SECTIONS, False)
    )
    field_errors: dict[str, str] = field(default_factory=dict)

    def _reset_secret_inputs(self) -> None:
        self.api_key_inputs = dict.fromkeys(LLM_SECTIONS, "")
        self.clear_api_keys = dict.fromkeys(LLM_SECTIONS, False)

    def toggle_secrets(self) -> bool:
        self.reveal_secrets = not self.reveal_secrets
        return self.reveal_secrets

    @staticmethod
    def status_pill(config: AppConfig) -> tuple[str, Literal["ready", "warning"]]:
        if config.writer_llm.is_configured:
            return ("Ready", "ready")
        return ("API Key Required", "warning")

    def is_env_locked(self, field_key: str) -> bool:
        return field_key in self.env_overrides

    def env_badge_text(self, field_key: str) -> str | None:
        env_var = self.env_overrides.get(field_key)
        return f"Set via {env_var}" if env_var else None

    def sync_env_overrides(self, env_overrides: dict[str, str]) -> None:
        self.env_overrides = dict(env_overrides)

    def enter_edit(self, config: AppConfig) -> None:
        """Snapshot ``config`` into an isolated edit buffer (idempotent while editing)."""
        # Idempotent guard: re-renders or repeated clicks must not wipe unsaved edits.
        if self.mode == "edit":
            return
        self.form_values = _flatten_config(config)
        # Never pre-fill secrets into password inputs; blank means "keep existing".
        self._reset_secret_inputs()
        self.field_errors = {}
        self.mode = "edit"

    def cancel_edit(self) -> None:
        self.mode = "view"
        self.form_values = {}
        self._reset_secret_inputs()
        self.field_errors = {}

    def set_field(self, field_key: str, value: Any) -> None:
        # Ignore edits to env-locked fields so runtime env overrides stay authoritative.
        if self.is_env_locked(field_key):
            return
        self.form_values[field_key] = value
        self.field_errors.pop(field_key, None)

    def trend_sources(self) -> list[dict[str, Any]]:
        raw = self.form_values.get(_TREND_SOURCES_FIELD)
        return raw if isinstance(raw, list) else []

    def add_trend_source(self) -> None:
        if self.is_env_locked(_TREND_SOURCES_FIELD):
            return
        sources = self.form_values.setdefault(_TREND_SOURCES_FIELD, [])
        sources.append(
            {
                "name": "",
                "target": "",
                "category": "",
                "kind": TrendSourceKind.WEB_DOMAIN.value,
                "enabled": True,
            }
        )
        self.field_errors.pop(_TREND_SOURCES_FIELD, None)

    def update_trend_source(self, index: int, field_name: str, value: Any) -> None:
        if self.is_env_locked(_TREND_SOURCES_FIELD):
            return
        sources = self.trend_sources()
        if not (0 <= index < len(sources)):
            return
        if field_name == "enabled":
            sources[index][field_name] = bool(value)
        else:
            sources[index][field_name] = "" if value is None else value
        self.field_errors.pop(f"{_TREND_SOURCES_FIELD}.{index}.{field_name}", None)
        self.field_errors.pop(_TREND_SOURCES_FIELD, None)

    def remove_trend_source(self, index: int) -> None:
        if self.is_env_locked(_TREND_SOURCES_FIELD):
            return
        sources = self.trend_sources()
        if not (0 <= index < len(sources)):
            return
        sources.pop(index)
        prefix = f"{_TREND_SOURCES_FIELD}."
        self.field_errors = {
            k: v
            for k, v in self.field_errors.items()
            if k != _TREND_SOURCES_FIELD and not k.startswith(prefix)
        }

    def select_provider(
        self,
        new_provider: str,
        active_config: AppConfig,
        section: LlmSection = "writer_llm",
    ) -> tuple[list[str], str | None]:
        """Switch LLM provider, restoring the active model when returning to its provider."""
        model_field = f"{section}.model"
        if self.is_env_locked(model_field):
            cur_provider, cur_model = split_llm_model(
                str(self.form_values.get(model_field) or "")
            )
            return (
                llm_models_for_provider(cur_provider, cur_model or None),
                cur_model or None,
            )
        active_llm = llm_settings(active_config, section)
        active_provider, active_model = split_llm_model(active_llm.model)
        preserved = (
            active_model if new_provider == active_provider and active_model else None
        )
        options = llm_models_for_provider(new_provider, preserved)
        selected_model = preserved or (options[0] if options else "")
        self.set_field(model_field, join_llm_model(new_provider, selected_model))
        # Clear stale local/custom base_url when switching to a hosted provider so it cannot
        # silently persist once the Base URL input is hidden.
        base_url_field = f"{section}.base_url"
        if new_provider == active_provider:
            self.set_field(base_url_field, active_llm.base_url)
        elif new_provider not in ("ollama", "custom"):
            self.set_field(base_url_field, "")
        return (options, selected_model or None)

    def select_model(
        self,
        current_provider: str,
        raw_model: str | None,
        section: LlmSection = "writer_llm",
    ) -> tuple[str, list[str], str | None]:
        """Apply a model selection or custom ID, canonicalizing cross-provider entries."""
        model_field = f"{section}.model"
        if self.is_env_locked(model_field):
            cur_provider, cur_model = split_llm_model(
                str(self.form_values.get(model_field) or "")
            )
            return (
                cur_provider,
                llm_models_for_provider(cur_provider, cur_model or None),
                cur_model or None,
            )
        selected_model = (raw_model or "").strip()
        full_model = join_llm_model(current_provider, selected_model)
        self.set_field(model_field, full_model)
        if "/" in selected_model and full_model:
            resolved_provider, resolved_model = split_llm_model(full_model)
            if resolved_provider != current_provider and resolved_provider not in (
                "ollama",
                "custom",
            ):
                self.set_field(f"{section}.base_url", "")
            options = llm_models_for_provider(resolved_provider, resolved_model or None)
            return (resolved_provider, options, resolved_model or None)
        options = llm_models_for_provider(current_provider, selected_model or None)
        return (current_provider, options, selected_model or None)

    def set_api_key_input(
        self, value: str | None, section: LlmSection = "writer_llm"
    ) -> None:
        api_key_field = f"{section}.api_key"
        if self.is_env_locked(api_key_field):
            return
        cleaned = "" if value is None else value
        self.api_key_inputs[section] = cleaned
        if cleaned.strip():
            self.clear_api_keys[section] = False
        self.field_errors.pop(api_key_field, None)

    def set_clear_api_key(
        self, clear: bool, section: LlmSection = "writer_llm"
    ) -> None:
        api_key_field = f"{section}.api_key"
        if self.is_env_locked(api_key_field):
            return
        self.clear_api_keys[section] = bool(clear)
        if self.clear_api_keys[section]:
            self.api_key_inputs[section] = ""
        self.field_errors.pop(api_key_field, None)

    def provider_changed(
        self, active_config: AppConfig, section: LlmSection = "writer_llm"
    ) -> bool:
        """True when editing a different LLM provider without a new API key yet."""
        active_llm = llm_settings(active_config, section)
        if not active_llm.has_api_key:
            return False
        model_field = f"{section}.model"
        api_key_field = f"{section}.api_key"
        if self.is_env_locked(model_field) or self.is_env_locked(api_key_field):
            return False
        if self.clear_api_keys[section] or (self.api_key_inputs[section] or "").strip():
            return False
        current = self.form_values.get(model_field)
        if current is None or not str(current).strip():
            return False
        current_spec = resolve_llm_provider(str(current))
        if current_spec is not None and not current_spec.requires_api_key:
            return False
        return provider_prefix(str(current)) != provider_prefix(active_llm.model)

    def embedding_model_changed(self, active_config: AppConfig) -> bool:
        if self.is_env_locked(_EMBEDDING_MODEL_FIELD):
            return False
        current = self.form_values.get(_EMBEDDING_MODEL_FIELD)
        if current is None:
            return False
        cleaned = str(current).strip()
        if not cleaned:
            return False
        return cleaned != active_config.embedding.model_name.strip()

    def resolve_api_key_action(
        self, section: LlmSection = "writer_llm"
    ) -> tuple[ApiKeyAction, str | None]:
        """Resolve the 3-state secret action: ``keep``, ``set``, or ``clear``."""
        if self.is_env_locked(f"{section}.api_key"):
            return ("keep", None)
        if self.clear_api_keys[section]:
            return ("clear", None)
        cleaned = (self.api_key_inputs[section] or "").strip()
        if cleaned:
            return ("set", cleaned)
        # Empty input intentionally means "keep" because existing secrets are never pre-filled.
        return ("keep", None)

    def _merge_form_fields(self, payload: dict[str, Any]) -> None:
        for section_name, section_data in payload.items():
            if not isinstance(section_data, dict):
                continue
            for field_name in section_data:
                field_key = f"{section_name}.{field_name}"
                # Skip non-form and env-locked fields so active/env values pass through intact.
                if field_key in _NON_FORM_FIELDS or self.is_env_locked(field_key):
                    continue
                if field_key in self.form_values:
                    section_data[field_name] = _copy_form_value(
                        self.form_values[field_key]
                    )

    def _apply_api_key_actions(self, payload: dict[str, Any]) -> None:
        for section in LLM_SECTIONS:
            action, new_key = self.resolve_api_key_action(section)
            if action == "set" and new_key is not None:
                payload[section]["api_key"] = SecretStr(new_key)
            elif action == "clear":
                payload[section]["api_key"] = SecretStr("")

    def validate_and_build(
        self, active_config: AppConfig
    ) -> tuple[AppConfig | None, dict[str, str]]:
        """Merge editable form fields onto ``active_config`` and validate via Pydantic."""
        payload: dict[str, Any] = active_config.model_dump()
        self._merge_form_fields(payload)

        source_errors: dict[str, str] = {}
        raw_sources = payload["trends"].get("sources")
        if not self.is_env_locked(_TREND_SOURCES_FIELD) and isinstance(
            raw_sources, list
        ):
            payload["trends"]["sources"], source_errors = _clean_trend_sources(
                raw_sources
            )

        if self.embedding_model_changed(active_config) and not self.is_env_locked(
            _EMBEDDING_LOCAL_PATH_FIELD
        ):
            # Pass "" instead of popping: AppConfig (BaseSettings) deep-merges omitted keys
            # from config.toml on disk, whereas "" wins in init_settings and triggers
            # EmbeddingSettings._derive_local_model_path for the newly selected model.
            payload["embedding"]["local_model_path"] = ""

        self._apply_api_key_actions(payload)

        try:
            built = AppConfig.model_validate(payload)
        except ValidationError as exc:
            errors = {**_map_validation_errors(exc), **source_errors}
            self.field_errors = errors
            return (None, dict(errors))

        if source_errors:
            self.field_errors = source_errors
            return (None, dict(source_errors))

        self.field_errors = {}
        return (built, {})


NotificationTone = Literal["positive", "warning", "negative"]

_BUSY_WARNING = (
    "A background task is running. Wait for it to finish before applying "
    "configuration changes."
)
_SAVED_BUT_BUSY_WARNING = (
    "Settings were saved to disk, but a background task started before "
    "they could be applied. Retry Save once the task completes."
)


@dataclass(frozen=True)
class SaveResult:
    """Outcome of validating, persisting, and applying a configuration edit."""

    ok: bool
    message: str
    tone: NotificationTone


def apply_config_save(ctx: AppContext, state: ConfigState) -> SaveResult:
    """Validate, persist, and hot-reload edited configuration without NiceGUI coupling."""
    # Re-scan env overrides right before validation so vars set mid-edit remain locked.
    state.sync_env_overrides(detect_env_overrides())
    built, _errors = state.validate_and_build(ctx.config)
    if built is None:
        return SaveResult(
            ok=False,
            message="Please fix the highlighted configuration errors.",
            tone="negative",
        )

    if ctx.is_busy and built.storage.db_path != ctx.config.storage.db_path:
        return SaveResult(ok=False, message=_BUSY_WARNING, tone="warning")

    # Verify/create target directories before writing config or secrets on disk so an
    # unwritable path fails cleanly without leaving broken settings persisted.
    try:
        ensure_app_dirs(built)
    except OSError as exc:
        return SaveResult(
            ok=False,
            message=f"Failed to prepare configuration directories: {exc}",
            tone="negative",
        )

    writer_action, new_writer_key = state.resolve_api_key_action("writer_llm")
    researcher_action, new_researcher_key = state.resolve_api_key_action(
        "researcher_llm"
    )
    try:
        save_config(
            built,
            state.resolved_path,
            state.secrets_path,
            api_key_action=writer_action,
            new_api_key=new_writer_key,
            researcher_api_key_action=researcher_action,
            new_researcher_api_key=new_researcher_key,
        )
    except (OSError, ValueError) as exc:
        return SaveResult(
            ok=False,
            message=f"Failed to save configuration: {exc}",
            tone="negative",
        )

    try:
        ctx.reload_config(built)
    except ContextBusyError:
        return SaveResult(ok=False, message=_SAVED_BUT_BUSY_WARNING, tone="warning")
    except Exception as exc:
        logger.exception("Failed to reload configuration after saving to disk")
        return SaveResult(
            ok=False,
            message=f"Settings were saved to disk, but failed to reload: {exc}",
            tone="negative",
        )

    state.cancel_edit()
    return SaveResult(
        ok=True,
        message="Configuration saved and applied.",
        tone="positive",
    )
