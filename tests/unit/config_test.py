from __future__ import annotations

import os
import tomllib
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from linkedin_post_studio import config
from linkedin_post_studio.config import (
    APP_DIR,
    AppConfig,
    EmbeddingSettings,
    LlmSettings,
    PersistenceSettings,
    load_config_from_toml_text,
    resolve_config_path,
)

_CONFIG_ENV_VARS = frozenset(
    {
        "WRITER_LLM__API_KEY",
        "WRITER_LLM__MODEL",
        "WRITER_LLM__TEMPERATURE",
        "WRITER_LLM__MAX_TOKENS",
        "RESEARCHER_LLM__API_KEY",
        "RESEARCHER_LLM__MODEL",
        "RESEARCHER_LLM__TEMPERATURE",
        "RESEARCHER_LLM__MAX_TOKENS",
        "TRENDS__MAX_RESULTS",
        "TRENDS__RECENCY_DAYS",
        "TRENDS__SOURCES",
        "STORAGE__DB_PATH",
        "STORAGE__POST_GET_ALL_PAGE_SIZE",
        "DRAFTING__VOICE_EXAMPLES_COUNT",
        "DRAFTING__KNOWLEDGE_EXAMPLES_COUNT",
        "DRAFTING__DRAFT_HISTORY_LIMIT",
        "EMBEDDING__MODEL_NAME",
        "EMBEDDING__LOCAL_MODEL_PATH",
        "EMBEDDING__DEVICE",
        "LIPS_CONFIG",
    }
)


@pytest.fixture(autouse=True)
def _clear_config_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var_name in list(os.environ):
        if var_name.upper() in _CONFIG_ENV_VARS:
            monkeypatch.delenv(var_name, raising=False)


def test_resolve_config_path_priority(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)

    # Falls back to APP_DIR/config.toml (ignoring directories named config.toml)
    (tmp_path / "config.toml").mkdir()
    assert resolve_config_path() == APP_DIR / "config.toml"
    (tmp_path / "config.toml").rmdir()

    # CWD config.toml takes priority over APP_DIR
    cwd_file = tmp_path / "config.toml"
    cwd_file.write_text("", encoding="utf-8")
    assert resolve_config_path() == cwd_file.resolve()

    # LIPS_CONFIG takes priority over CWD and expands ~
    monkeypatch.setenv("LIPS_CONFIG", "~/custom-env.toml")
    assert resolve_config_path() == Path("~/custom-env.toml").expanduser()

    # Explicit path takes highest priority
    explicit = tmp_path / "explicit.toml"
    assert resolve_config_path(explicit) == explicit


def test_default_app_config_and_has_api_key() -> None:
    cfg = load_config_from_toml_text("")

    assert isinstance(cfg.writer_llm, LlmSettings)
    assert cfg.has_api_key is False
    assert cfg.writer_llm.has_api_key is False
    assert cfg.embedding.device == "auto"
    assert cfg.embedding.local_model_path == config.default_local_model_path(
        config.DEFAULT_EMBEDDING_MODEL
    )

    assert LlmSettings(api_key=SecretStr("   ")).has_api_key is False
    configured = load_config_from_toml_text('[writer_llm]\napi_key = "sk-test"\n')
    assert configured.has_api_key is True


def test_embedding_local_model_path_derivation_and_override(tmp_path: Path) -> None:
    # Auto-derives from model_name (stripping whitespace) when omitted or blank
    derived = EmbeddingSettings(model_name="  all-MiniLM-L6-v2  ")
    assert derived.model_name == "all-MiniLM-L6-v2"
    assert derived.local_model_path == APP_DIR / "models" / "all-MiniLM-L6-v2"

    for blank in ("", "   ", None):
        from_blank = EmbeddingSettings.model_validate(
            {"model_name": "all-MiniLM-L6-v2", "local_model_path": blank}
        )
        assert from_blank.local_model_path == APP_DIR / "models" / "all-MiniLM-L6-v2"

    # Respects explicit override
    custom_path = tmp_path / "custom-weights"
    explicit = EmbeddingSettings(
        model_name="BAAI/bge-large-en-v1.5",
        local_model_path=custom_path,
    )
    assert explicit.local_model_path == custom_path

    # Sanitizes traversal / special characters in model names
    assert (
        config.default_local_model_path("foo/..", base_dir=tmp_path)
        == tmp_path / "models" / "model"
    )
    assert (
        config.default_local_model_path("org/model:v1", base_dir=tmp_path)
        == tmp_path / "models" / "model_v1"
    )


def test_blank_paths_and_model_names_are_rejected() -> None:
    for blank in ("", "   "):
        with pytest.raises(ValidationError):
            PersistenceSettings(db_path=blank)  # type: ignore[arg-type]
        with pytest.raises(ValidationError):
            load_config_from_toml_text(f'[storage]\ndb_path = "{blank}"\n')
        with pytest.raises(ValidationError):
            EmbeddingSettings(model_name=blank)
        with pytest.raises(ValidationError):
            LlmSettings(model=blank)


def test_env_precedence_deep_merge_and_derived_embedding_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Disk config files must be ignored when loading from TOML text
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.toml").write_text(
        "[storage]\npost_get_all_page_size = 99\n", encoding="utf-8"
    )
    env_file = tmp_path / "env.toml"
    env_file.write_text("[drafting]\nvoice_examples_count = 99\n", encoding="utf-8")
    monkeypatch.setenv("LIPS_CONFIG", str(env_file))

    toml_text = (
        "[storage]\npost_get_all_page_size = 12\n\n"
        '[writer_llm]\napi_key = "toml-key"\ntemperature = 0.7\n\n'
        '[embedding]\ndevice = "cpu"\n'
    )

    # TOML wins over defaults when env vars are unset
    cfg_toml = load_config_from_toml_text(toml_text)
    assert cfg_toml.writer_llm.api_key.get_secret_value() == "toml-key"
    assert cfg_toml.storage.post_get_all_page_size == 12
    assert cfg_toml.drafting.voice_examples_count == 3

    # Nested env overrides TOML and deep-merges within sections
    monkeypatch.setenv("STORAGE__POST_GET_ALL_PAGE_SIZE", "77")
    monkeypatch.setenv("WRITER_LLM__API_KEY", "env-secret-key")
    monkeypatch.setenv("WRITER_LLM__MODEL", "openai/gpt-4o")
    monkeypatch.setenv("EMBEDDING__MODEL_NAME", "all-MiniLM-L6-v2")

    cfg = load_config_from_toml_text(toml_text)
    assert cfg.storage.post_get_all_page_size == 77
    assert cfg.writer_llm.api_key.get_secret_value() == "env-secret-key"
    assert cfg.writer_llm.model == "openai/gpt-4o"
    assert cfg.writer_llm.temperature == 0.7
    assert cfg.embedding.device == "cpu"
    assert cfg.embedding.model_name == "all-MiniLM-L6-v2"
    assert cfg.embedding.local_model_path == APP_DIR / "models" / "all-MiniLM-L6-v2"


def test_blank_env_vars_fall_back_with_parity_across_config_resolve_and_detect(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(config, "APP_DIR", tmp_path)
    monkeypatch.chdir(tmp_path)
    toml_text = '[writer_llm]\napi_key = "toml-key"\n'

    # Blank WRITER_LLM__API_KEY falls back to TOML and is not reported as an override
    monkeypatch.setenv("WRITER_LLM__API_KEY", "   ")
    assert config.detect_env_overrides() == {}
    assert (
        load_config_from_toml_text(toml_text).writer_llm.api_key.get_secret_value()
        == "toml-key"
    )
    assert AppConfig().has_api_key is False

    # Blank LIPS_CONFIG is ignored by both resolve_config_path and detect_env_overrides
    monkeypatch.setenv("LIPS_CONFIG", "   ")
    assert config.detect_env_overrides() == {}
    assert resolve_config_path() == tmp_path / "config.toml"


def test_researcher_api_key_is_independent_of_writer_api_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(config, "APP_DIR", tmp_path)
    monkeypatch.chdir(tmp_path)

    monkeypatch.setenv("WRITER_LLM__API_KEY", "sk-writer-only")
    writer_only = AppConfig()
    assert writer_only.has_api_key is True
    assert writer_only.has_researcher_api_key is False
    assert writer_only.researcher_llm.api_key.get_secret_value() == ""

    monkeypatch.setenv("RESEARCHER_LLM__API_KEY", "sk-researcher-only")
    both = AppConfig()
    assert both.has_api_key is True
    assert both.has_researcher_api_key is True
    assert both.writer_llm.api_key.get_secret_value() == "sk-writer-only"
    assert both.researcher_llm.api_key.get_secret_value() == "sk-researcher-only"
    assert both.researcher_llm.temperature == 0.2


def test_detect_env_overrides_case_insensitivity_and_noise_filtering() -> None:
    overrides = config.detect_env_overrides(
        {
            "STORAGE__DB_PATH": "/tmp/archive.db",
            "drafting__voice_examples_count": "6",
            "EMBEDDING__DEVICE": "mps",
            "writer_llm__api_key": "sk-lower",
            "RESEARCHER_LLM__API_KEY": "sk-researcher",
            "TRENDS__MAX_RESULTS": "8",
            "LIPS_CONFIG": "/tmp/custom.toml",
            "UNRELATED_ENV": "ignored",
            "STORAGE__NON_EXISTENT_FIELD": "ignored",
            "DRAFTING__DRAFT_HISTORY_LIMIT": "   ",
        }
    )

    assert overrides == {
        "storage.db_path": "STORAGE__DB_PATH",
        "drafting.voice_examples_count": "drafting__voice_examples_count",
        "embedding.device": "EMBEDDING__DEVICE",
        "writer_llm.api_key": "writer_llm__api_key",
        "researcher_llm.api_key": "RESEARCHER_LLM__API_KEY",
        "trends.max_results": "TRENDS__MAX_RESULTS",
        "config_path": "LIPS_CONFIG",
    }


def test_invalid_toml_and_schema_raise_errors() -> None:
    with pytest.raises(tomllib.TOMLDecodeError):
        load_config_from_toml_text("not = [valid toml")

    with pytest.raises(ValidationError):
        load_config_from_toml_text("[drafting]\ndraft_history_limit = 0\n")

    with pytest.raises(ValidationError):
        load_config_from_toml_text('[embedding]\ndevice = "tpu"\n')


@pytest.mark.parametrize(
    "anthropic_model",
    [
        "anthropic/claude-sonnet-4-6",
        "ANTHROPIC/claude-opus-4-6",
        "claude/claude-haiku-4-5",
        "claude-3-5-sonnet",
    ],
)
def test_anthropic_temperature_is_capped_at_one(anthropic_model: str) -> None:
    assert LlmSettings(model=anthropic_model, temperature=1.0).temperature == 1.0

    with pytest.raises(ValidationError) as exc_info:
        AppConfig.model_validate(
            {"writer_llm": {"model": anthropic_model, "temperature": 1.1}}
        )

    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == ("writer_llm", "temperature")
    assert (
        "Anthropic models require temperature between 0.0 and 1.0." in errors[0]["msg"]
    )


@pytest.mark.parametrize("model", ["gemini/gemini-2.5-flash", "openai/gpt-4.1-mini"])
def test_gemini_and_openai_accept_temperature_up_to_two(model: str) -> None:
    assert LlmSettings(model=model, temperature=2.0).temperature == 2.0

    with pytest.raises(ValidationError):
        LlmSettings(model=model, temperature=2.1)


def test_repo_config_toml_matches_defaults() -> None:
    repo_config_path = Path(__file__).resolve().parents[2] / "config.toml"
    cfg = load_config_from_toml_text(repo_config_path.read_text(encoding="utf-8"))

    assert cfg == load_config_from_toml_text("")
    assert cfg.embedding.device == "auto"


def test_resolve_llm_provider_handles_aliases_bare_prefixes_and_custom() -> None:
    from linkedin_post_studio.config import resolve_llm_provider

    assert (spec := resolve_llm_provider("google/gemini-4-neon")) is not None
    assert spec.id == "gemini"
    assert (spec := resolve_llm_provider("claude/claude-sonnet-5-5")) is not None
    assert spec.id == "anthropic"
    assert (spec := resolve_llm_provider("gpt-4o-mini")) is not None
    assert spec.id == "openai"
    assert (spec := resolve_llm_provider("o3-mini")) is not None
    assert spec.id == "openai"
    assert (spec := resolve_llm_provider("claude-3-5-sonnet")) is not None
    assert spec.id == "anthropic"
    assert (spec := resolve_llm_provider("ollama/claude-3")) is not None
    assert spec.id == "ollama"
    assert resolve_llm_provider("vllm/claude-3") is None
    assert resolve_llm_provider("custom-model") is None
    assert resolve_llm_provider("   ") is None


def test_llm_provider_specs_are_valid_and_include_default_model() -> None:
    seen_ids: set[str] = set()
    seen_aliases: set[str] = set()
    seen_models: set[str] = set()

    for spec in config.LLM_PROVIDER_SPECS:
        assert spec.id
        assert spec.id not in seen_ids
        seen_ids.add(spec.id)
        assert spec.id in spec.aliases
        assert 0.0 < spec.max_temperature <= 2.0
        for alias in spec.aliases:
            assert alias == alias.strip().lower()
            assert alias not in seen_aliases
            seen_aliases.add(alias)

        assert spec.models
        assert len(spec.models) == len(set(spec.models))
        for model_id in spec.models:
            assert model_id == model_id.strip()
            assert model_id
            assert "/" not in model_id
            assert model_id not in seen_models
            seen_models.add(model_id)
            if spec.bare_prefixes:
                assert config.resolve_llm_provider(model_id) is spec
            for alias in spec.aliases:
                assert config.resolve_llm_provider(f"{alias}/{model_id}") is spec

    default_model = LlmSettings().model
    default_spec = config.resolve_llm_provider(default_model)
    assert default_spec is not None
    assert "/" in default_model
    default_prefix, default_name = default_model.split("/", 1)
    assert default_prefix == default_spec.id
    assert default_name == default_spec.models[0]
