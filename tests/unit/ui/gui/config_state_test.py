from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from pydantic import SecretStr

from linkedin_post_studio.app_context import AppContext
from linkedin_post_studio.config import (
    AppConfig,
    DraftingSettings,
    EmbeddingSettings,
    LlmSettings,
    PersistenceSettings,
    ResearcherLlmSettings,
    default_local_model_path,
)
from linkedin_post_studio.ui.gui import config_state as config_state_mod
from linkedin_post_studio.ui.gui.config_state import (
    LLM_MODELS_BY_PROVIDER,
    ConfigState,
    apply_config_save,
    embedding_model_options,
    format_config_value,
    join_llm_model,
    llm_models_for_provider,
    split_llm_model,
    trend_freshness_options,
)


def _make_config(
    tmp_path: Path,
    *,
    api_key: str = "existing-key",
    researcher_api_key: str = "",
    model: str = "gemini/gemini-3.5-flash-lite",
    researcher_model: str = "gemini/gemini-3.5-flash-lite",
    embedding_model: str = "BAAI/bge-large-en-v1.5",
    local_model_path: Path | None = None,
) -> AppConfig:
    return AppConfig(
        storage=PersistenceSettings(
            db_path=tmp_path / "archive.db",
            post_get_all_page_size=10,
        ),
        drafting=DraftingSettings(
            voice_examples_count=3,
            knowledge_examples_count=5,
            draft_history_limit=5,
        ),
        embedding=EmbeddingSettings(
            model_name=embedding_model,
            local_model_path=(
                local_model_path
                if local_model_path is not None
                else default_local_model_path(embedding_model)
            ),
            device="auto",
        ),
        writer_llm=LlmSettings(
            api_key=SecretStr(api_key),
            model=model,
            temperature=0.5,
            max_tokens=4096,
        ),
        researcher_llm=ResearcherLlmSettings(
            api_key=SecretStr(researcher_api_key),
            model=researcher_model,
        ),
    )


def test_format_config_value_masks_and_reveals_secret_str() -> None:
    secret = SecretStr("secret123")
    empty_secret = SecretStr("")

    assert format_config_value("api_key", secret, reveal_secrets=False) == "••••••••"
    assert format_config_value("api_key", secret, reveal_secrets=True) == "secret123"
    assert format_config_value("api_key", empty_secret, reveal_secrets=False) == "—"
    assert format_config_value("api_key", empty_secret, reveal_secrets=True) == "—"
    assert format_config_value("api_key", "plain", reveal_secrets=False) == "••••••••"
    assert format_config_value("api_key", "plain", reveal_secrets=True) == "plain"
    assert format_config_value("tags", ["a", "b"], reveal_secrets=False) == "a, b"
    assert format_config_value("optional", None, reveal_secrets=False) == "—"
    assert format_config_value("optional", "   ", reveal_secrets=False) == "—"
    assert format_config_value("api_key", SecretStr("   "), reveal_secrets=False) == "—"


def test_config_state_toggle_secrets(tmp_path: Path) -> None:
    toml_path = tmp_path / "config.toml"
    state = ConfigState(resolved_path=toml_path)
    assert state.resolved_path == toml_path
    assert state.reveal_secrets is False
    assert state.toggle_secrets() is True
    assert state.toggle_secrets() is False


def test_enter_edit_and_cancel_edit_lifecycle_and_idempotency(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    state = ConfigState(resolved_path=tmp_path / "config.toml")
    assert state.mode == "view"

    state.enter_edit(cfg)
    assert state.mode == "edit"
    assert state.form_values["writer_llm.model"] == cfg.writer_llm.model
    assert (
        state.form_values["storage.post_get_all_page_size"]
        == cfg.storage.post_get_all_page_size
    )
    assert state.form_values["embedding.model_name"] == cfg.embedding.model_name
    assert "embedding.local_model_path" not in state.form_values
    assert "writer_llm.api_key" not in state.form_values
    assert "researcher_llm.api_key" not in state.form_values
    assert state.api_key_inputs["writer_llm"] == ""
    assert state.clear_api_keys["writer_llm"] is False

    # Re-entering edit mode while already editing must preserve in-progress edits.
    state.set_field("writer_llm.temperature", 1.2)
    state.api_key_inputs["writer_llm"] = "draft-key"
    state.clear_api_keys["writer_llm"] = True
    state.field_errors["writer_llm.model"] = "invalid"
    state.enter_edit(cfg)
    assert state.mode == "edit"
    assert state.form_values["writer_llm.temperature"] == 1.2
    assert state.api_key_inputs["writer_llm"] == "draft-key"
    assert state.clear_api_keys["writer_llm"] is True

    state.cancel_edit()
    assert state.mode == "view"
    assert state.field_errors == {}
    assert state.api_key_inputs["writer_llm"] == ""
    assert state.clear_api_keys["writer_llm"] is False


def test_embedding_model_switch_derives_local_path_via_validate_and_build(
    tmp_path: Path,
) -> None:
    custom_path = tmp_path / "custom-embedding-dir"
    cfg = _make_config(tmp_path, local_model_path=custom_path)
    state = ConfigState(resolved_path=tmp_path / "config.toml")
    state.enter_edit(cfg)
    assert state.embedding_model_changed(cfg) is False

    # Unchanged model_name must preserve a custom local_model_path on build.
    state.set_field("embedding.model_name", cfg.embedding.model_name)
    assert state.embedding_model_changed(cfg) is False
    built, errors = state.validate_and_build(cfg)
    assert errors == {}
    assert built is not None
    assert built.embedding.local_model_path == custom_path

    # Switching model_name lets EmbeddingSettings derive the matching cache folder.
    state.set_field("embedding.model_name", "all-MiniLM-L6-v2")
    assert state.embedding_model_changed(cfg) is True
    built, errors = state.validate_and_build(cfg)
    assert errors == {}
    assert built is not None
    assert built.embedding.model_name == "all-MiniLM-L6-v2"
    assert built.embedding.local_model_path == default_local_model_path(
        "all-MiniLM-L6-v2"
    )

    # Blank or env-locked model_name must not flag an embedding model change.
    state.set_field("embedding.model_name", "   ")
    assert state.embedding_model_changed(cfg) is False
    model_locked = ConfigState(
        resolved_path=tmp_path / "config.toml",
        env_overrides={"embedding.model_name": "EMBEDDING__MODEL_NAME"},
    )
    model_locked.enter_edit(cfg)
    model_locked.form_values["embedding.model_name"] = "all-MiniLM-L6-v2"
    assert model_locked.embedding_model_changed(cfg) is False

    # When local_model_path is env-locked, switching model_name must preserve it.
    locked_path = tmp_path / "locked-model"
    locked_cfg = _make_config(tmp_path, local_model_path=locked_path)
    locked_state = ConfigState(
        resolved_path=tmp_path / "config.toml",
        env_overrides={"embedding.local_model_path": "EMBEDDING__LOCAL_MODEL_PATH"},
    )
    locked_state.enter_edit(locked_cfg)
    locked_state.set_field("embedding.model_name", "all-MiniLM-L6-v2")
    assert locked_state.embedding_model_changed(locked_cfg) is True
    built, errors = locked_state.validate_and_build(locked_cfg)
    assert errors == {}
    assert built is not None
    assert built.embedding.model_name == "all-MiniLM-L6-v2"
    assert built.embedding.local_model_path == locked_path


def test_env_locked_field_protection(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path, model="gemini/gemini-2.5-pro")
    state = ConfigState(
        resolved_path=tmp_path / "config.toml",
        env_overrides={"writer_llm.model": "WRITER_LLM__MODEL"},
    )

    assert state.is_env_locked("writer_llm.model") is True
    assert state.is_env_locked("writer_llm.temperature") is False
    badge = state.env_badge_text("writer_llm.model")
    assert badge is not None
    assert "WRITER_LLM__MODEL" in badge
    assert state.env_badge_text("writer_llm.temperature") is None

    state.enter_edit(cfg)
    state.set_field("writer_llm.model", "other")
    state.set_field("writer_llm.temperature", 0.9)
    built, errors = state.validate_and_build(cfg)
    assert errors == {}
    assert built is not None
    assert built.writer_llm.model == "gemini/gemini-2.5-pro"
    assert built.writer_llm.temperature == 0.9


def test_api_key_edit_semantics_and_env_lock(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path, api_key="existing-secret")
    state = ConfigState(resolved_path=tmp_path / "config.toml")
    state.enter_edit(cfg)

    # Blank or None input keeps existing key.
    state.set_api_key_input("   ")
    assert state.resolve_api_key_action() == ("keep", None)
    state.set_api_key_input(None)
    assert state.api_key_inputs["writer_llm"] == ""
    assert state.resolve_api_key_action() == ("keep", None)
    state.api_key_inputs["writer_llm"] = None  # type: ignore[assignment]
    assert state.resolve_api_key_action() == ("keep", None)
    built, errors = state.validate_and_build(cfg)
    assert errors == {}
    assert built is not None
    assert built.writer_llm.api_key.get_secret_value() == "existing-secret"

    # Mutators enforce mutual exclusion between new input and clear flag.
    state.set_clear_api_key(True)
    assert state.clear_api_keys["writer_llm"] is True
    assert state.api_key_inputs["writer_llm"] == ""
    # Mutators clear stale writer_llm.api_key field errors.
    state.field_errors["writer_llm.api_key"] = "stale error"
    state.set_api_key_input("  new-secret-key  ")
    assert "writer_llm.api_key" not in state.field_errors
    assert state.clear_api_keys["writer_llm"] is False
    assert state.resolve_api_key_action() == ("set", "new-secret-key")
    built, errors = state.validate_and_build(cfg)
    assert errors == {}
    assert built is not None
    assert built.writer_llm.api_key.get_secret_value() == "new-secret-key"

    # set_clear_api_key(True) clears any drafted api_key_inputs and stale errors.
    state.field_errors["writer_llm.api_key"] = "stale error"
    state.set_clear_api_key(True)
    assert "writer_llm.api_key" not in state.field_errors
    assert state.api_key_inputs["writer_llm"] == ""
    assert state.clear_api_keys["writer_llm"] is True
    assert state.resolve_api_key_action() == ("clear", None)
    built, errors = state.validate_and_build(cfg)
    assert errors == {}
    assert built is not None
    assert built.writer_llm.api_key.get_secret_value() == ""

    # Env-locked API key always resolves to keep.
    locked = ConfigState(
        resolved_path=tmp_path / "config.toml",
        env_overrides={"writer_llm.api_key": "WRITER_LLM__API_KEY"},
    )
    locked.enter_edit(cfg)
    locked.api_key_inputs["writer_llm"] = "attempted-override"
    locked.clear_api_keys["writer_llm"] = True
    assert locked.resolve_api_key_action() == ("keep", None)
    built, errors = locked.validate_and_build(cfg)
    assert errors == {}
    assert built is not None
    assert built.writer_llm.api_key.get_secret_value() == "existing-secret"


def test_validate_and_build_valid_and_invalid_field_error_mapping(
    tmp_path: Path,
) -> None:
    cfg = _make_config(tmp_path)
    state = ConfigState(resolved_path=tmp_path / "config.toml")
    state.enter_edit(cfg)

    state.set_field("writer_llm.temperature", 0.8)
    state.set_field("storage.post_get_all_page_size", 25.0)
    state.set_field("drafting.voice_examples_count", 4)
    built, errors = state.validate_and_build(cfg)
    assert errors == {}
    assert state.field_errors == {}
    assert built is not None
    assert built.writer_llm.temperature == 0.8
    assert built.storage.post_get_all_page_size == 25
    assert isinstance(built.storage.post_get_all_page_size, int)
    assert built.drafting.voice_examples_count == 4

    # NiceGUI ui.number boundary values (non-integer float, None, empty string) map to field_errors.
    state.set_field("storage.post_get_all_page_size", 25.5)
    state.set_field("drafting.voice_examples_count", None)
    state.set_field("writer_llm.max_tokens", "")
    built, errors = state.validate_and_build(cfg)
    assert built is None
    assert "storage.post_get_all_page_size" in errors
    assert "drafting.voice_examples_count" in errors
    assert "writer_llm.max_tokens" in errors
    assert state.field_errors == errors

    state.set_field("writer_llm.temperature", 5.0)
    state.set_field("storage.post_get_all_page_size", 0)
    state.set_field("writer_llm.model", "   ")
    built, errors = state.validate_and_build(cfg)
    assert built is None
    assert "writer_llm.temperature" in errors
    assert "storage.post_get_all_page_size" in errors
    assert "writer_llm.model" in errors
    assert state.field_errors == errors


def test_split_join_and_provider_model_catalog() -> None:
    assert split_llm_model("openai/gpt-6.2-sol") == ("openai", "gpt-6.2-sol")
    assert split_llm_model("claude/claude-sonnet-5-5") == (
        "anthropic",
        "claude-sonnet-5-5",
    )
    assert split_llm_model("google/gemini-4-neon") == ("gemini", "gemini-4-neon")
    assert split_llm_model("gpt-4o-mini") == ("openai", "gpt-4o-mini")
    assert split_llm_model("claude-3-5-sonnet") == ("anthropic", "claude-3-5-sonnet")
    assert split_llm_model("ollama/llama3") == ("ollama", "llama3")
    assert split_llm_model("vllm/llama3") == ("custom", "vllm/llama3")
    assert split_llm_model("bare-model") == ("custom", "bare-model")
    assert split_llm_model("   ") == ("custom", "")
    assert split_llm_model(None) == ("custom", "")

    assert join_llm_model("openai", "gpt-6.2-sol") == "openai/gpt-6.2-sol"
    assert join_llm_model("openai", "openai/gpt-4o") == "openai/gpt-4o"
    assert join_llm_model("gemini", "anthropic/claude-opus-5-5") == (
        "anthropic/claude-opus-5-5"
    )
    assert join_llm_model("gemini", "claude/claude-sonnet-5-5") == (
        "anthropic/claude-sonnet-5-5"
    )
    assert join_llm_model("custom", "ollama/llama3") == "ollama/llama3"
    assert join_llm_model("gemini", "   ") == ""
    assert join_llm_model("openai", "openai/") == ""
    assert join_llm_model("openai", "openai/   ") == ""
    assert join_llm_model("custom", "/llama3") == ""
    assert join_llm_model("custom", "/") == ""

    assert llm_models_for_provider("gemini") == list(LLM_MODELS_BY_PROVIDER["gemini"])
    assert llm_models_for_provider("openai", "gpt-6.2-sol") == list(
        LLM_MODELS_BY_PROVIDER["openai"]
    )
    with_custom = llm_models_for_provider("openai", "gpt-4o")
    assert with_custom[-1] == "gpt-4o"
    assert len(with_custom) == len(LLM_MODELS_BY_PROVIDER["openai"]) + 1
    assert llm_models_for_provider("custom", "ollama/llama3") == ["ollama/llama3"]


def test_provider_changed_reminder_and_env_locks(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path, model="gemini/gemini-3.5-flash-lite")
    state = ConfigState(resolved_path=tmp_path / "config.toml")
    state.enter_edit(cfg)

    # Same provider (initial or another Gemini model) does not trigger reminder.
    assert state.provider_changed(cfg) is False
    state.set_field("writer_llm.model", "gemini/gemini-4-neon")
    assert state.provider_changed(cfg) is False

    # Switching provider triggers reminder until a new API key is entered or cleared.
    state.set_field("writer_llm.model", "openai/gpt-6.2-sol")
    assert state.provider_changed(cfg) is True
    state.set_clear_api_key(True)
    assert state.provider_changed(cfg) is False
    state.set_clear_api_key(False)
    assert state.provider_changed(cfg) is True
    state.set_api_key_input("sk-new-key")
    assert state.provider_changed(cfg) is False
    state.set_api_key_input("")
    assert state.provider_changed(cfg) is True

    # Bare known model names still detect cross-provider switches accurately.
    bare_cfg = _make_config(tmp_path, model="gpt-4o-mini")
    bare_state = ConfigState(resolved_path=tmp_path / "config.toml")
    bare_state.enter_edit(bare_cfg)
    bare_state.set_field("writer_llm.model", "openai/gpt-6.2-sol")
    assert bare_state.provider_changed(bare_cfg) is False
    bare_state.set_field("writer_llm.model", "claude-3-5-sonnet")
    assert bare_state.provider_changed(bare_cfg) is True

    # Env-locked API key suppresses the reminder.
    locked_key = ConfigState(
        resolved_path=tmp_path / "config.toml",
        env_overrides={"writer_llm.api_key": "WRITER_LLM__API_KEY"},
    )
    locked_key.enter_edit(cfg)
    locked_key.set_field("writer_llm.model", "anthropic/claude-sonnet-5-5")
    assert locked_key.provider_changed(cfg) is False

    # Fresh setup with no saved API key never warns about mismatched key.
    no_key_cfg = _make_config(
        tmp_path, api_key="", model="gemini/gemini-3.5-flash-lite"
    )
    no_key_state = ConfigState(resolved_path=tmp_path / "config.toml")
    no_key_state.enter_edit(no_key_cfg)
    no_key_state.set_field("writer_llm.model", "openai/gpt-6.2-sol")
    assert no_key_state.provider_changed(no_key_cfg) is False

    # Custom-to-custom provider switch compares normalized raw provider prefixes.
    custom_cfg = _make_config(tmp_path, model="ollama/llama3")
    custom_state = ConfigState(resolved_path=tmp_path / "config.toml")
    custom_state.enter_edit(custom_cfg)
    custom_state.set_field("writer_llm.model", "ollama/phi4")
    assert custom_state.provider_changed(custom_cfg) is False
    custom_state.set_field("writer_llm.model", "mistral/large")
    assert custom_state.provider_changed(custom_cfg) is True


def test_model_options_custom_llm_model_and_status_pill(tmp_path: Path) -> None:
    preset_model = LlmSettings().model
    cfg_ready = _make_config(tmp_path, api_key="secret", model=preset_model)
    cfg_missing_key = _make_config(tmp_path, api_key="", model=preset_model)

    provider, model_name = split_llm_model(preset_model)
    assert model_name in llm_models_for_provider(provider)

    custom_embedding = "org/custom-embedder"
    assert (
        embedding_model_options(custom_embedding)[custom_embedding]
        == f"{custom_embedding} (Custom)"
    )

    custom_model = "anthropic/claude-sonnet-4-20250514"
    state = ConfigState(resolved_path=tmp_path / "config.toml")
    state.enter_edit(cfg_ready)
    state.set_field("writer_llm.model", custom_model)
    built, errors = state.validate_and_build(cfg_ready)
    assert errors == {}
    assert built is not None
    assert built.writer_llm.model == custom_model

    state.set_field("writer_llm.model", None)
    built, errors = state.validate_and_build(cfg_ready)
    assert built is None
    assert "writer_llm.model" in errors

    assert state.status_pill(cfg_ready) == ("Ready", "ready")
    assert state.status_pill(cfg_missing_key) == ("API Key Required", "warning")

    cfg_ollama = _make_config(tmp_path, api_key="", model="ollama/llama3.2")
    assert state.status_pill(cfg_ollama) == ("Ready", "ready")

    switch_state = ConfigState(resolved_path=tmp_path / "config.toml")
    switch_state.enter_edit(cfg_ready)
    switch_state.set_field("writer_llm.model", "ollama/llama3.2")
    assert switch_state.provider_changed(cfg_ready) is False

    # Switching from Ollama with a custom base_url to a hosted provider clears stale base_url.
    switch_state.set_field("writer_llm.base_url", "http://127.0.0.1:11435")
    switch_state.select_provider("openai", cfg_ready)
    assert switch_state.form_values["writer_llm.base_url"] == ""


def test_apply_config_save_happy_path_persists_and_reloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config_state_mod, "detect_env_overrides", lambda: {})
    cfg = _make_config(
        tmp_path,
        researcher_api_key="existing-researcher-key",
        local_model_path=default_local_model_path(
            "BAAI/bge-large-en-v1.5", base_dir=tmp_path
        ),
    )
    ctx = AppContext(config=cfg)
    toml_path = tmp_path / "config.toml"
    secrets_path = tmp_path / "secrets.toml"
    state = ConfigState(resolved_path=toml_path, secrets_path=secrets_path)
    state.enter_edit(cfg)
    state.set_field("writer_llm.temperature", 0.9)
    state.set_api_key_input("new-secret-key")

    result = apply_config_save(ctx, state)

    assert result.ok is True
    assert result.tone == "positive"
    assert state.mode == "view"
    assert ctx.config.writer_llm.temperature == 0.9
    assert ctx.config.writer_llm.api_key.get_secret_value() == "new-secret-key"
    assert (
        ctx.config.researcher_llm.api_key.get_secret_value()
        == "existing-researcher-key"
    )
    assert ctx.config.trends.sources == cfg.trends.sources

    saved_cfg = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    saved_secrets = tomllib.loads(secrets_path.read_text(encoding="utf-8"))
    assert saved_cfg["writer_llm"]["temperature"] == 0.9
    assert "api_key" not in saved_cfg["writer_llm"]
    assert "api_key" not in saved_cfg["researcher_llm"]
    assert saved_cfg["trends"]["sources"] == [
        source.model_dump() for source in cfg.trends.sources
    ]
    assert saved_secrets["writer_llm"]["api_key"] == "new-secret-key"


def test_apply_config_save_busy_guard_blocks_db_switch_but_allows_llm_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config_state_mod, "detect_env_overrides", lambda: {})
    cfg = _make_config(
        tmp_path,
        local_model_path=default_local_model_path(
            "BAAI/bge-large-en-v1.5", base_dir=tmp_path
        ),
    )
    ctx = AppContext(config=cfg)
    toml_path = tmp_path / "config.toml"
    secrets_path = tmp_path / "secrets.toml"
    state = ConfigState(resolved_path=toml_path, secrets_path=secrets_path)
    state.enter_edit(cfg)
    state.set_field("storage.db_path", str(tmp_path / "other.db"))

    with ctx.track_task():
        blocked = apply_config_save(ctx, state)

    assert blocked.ok is False
    assert blocked.tone == "warning"
    assert state.mode == "edit"
    assert not toml_path.exists()
    assert not secrets_path.exists()
    assert ctx.config.storage.db_path == cfg.storage.db_path

    # Non-DB changes (e.g. switching LLM temperature/model) save cleanly while busy.
    state.cancel_edit()
    state.enter_edit(cfg)
    state.set_field("writer_llm.temperature", 1.1)
    with ctx.track_task():
        allowed = apply_config_save(ctx, state)

    assert allowed.ok is True
    assert ctx.config.writer_llm.temperature == 1.1


def test_apply_config_save_ensure_app_dirs_failure_preserves_disk_and_edit_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config_state_mod, "detect_env_overrides", lambda: {})
    cfg = _make_config(
        tmp_path,
        local_model_path=default_local_model_path(
            "BAAI/bge-large-en-v1.5", base_dir=tmp_path
        ),
    )
    ctx = AppContext(config=cfg)
    toml_path = tmp_path / "config.toml"
    secrets_path = tmp_path / "secrets.toml"
    state = ConfigState(resolved_path=toml_path, secrets_path=secrets_path)
    state.enter_edit(cfg)
    state.set_field("writer_llm.temperature", 1.1)

    def _boom(_config: AppConfig) -> None:
        raise OSError("read-only filesystem")

    monkeypatch.setattr(config_state_mod, "ensure_app_dirs", _boom)

    result = apply_config_save(ctx, state)

    assert result.ok is False
    assert result.tone == "negative"
    assert "read-only filesystem" in result.message
    assert state.mode == "edit"
    assert not toml_path.exists()
    assert not secrets_path.exists()
    assert ctx.config.writer_llm.temperature == 0.5


def test_apply_config_save_invalid_form_blocks_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config_state_mod, "detect_env_overrides", lambda: {})
    cfg = _make_config(
        tmp_path,
        local_model_path=default_local_model_path(
            "BAAI/bge-large-en-v1.5", base_dir=tmp_path
        ),
    )
    ctx = AppContext(config=cfg)
    toml_path = tmp_path / "config.toml"
    secrets_path = tmp_path / "secrets.toml"
    state = ConfigState(resolved_path=toml_path, secrets_path=secrets_path)
    state.enter_edit(cfg)
    state.set_field("writer_llm.temperature", 9.0)

    result = apply_config_save(ctx, state)

    assert result.ok is False
    assert result.tone == "negative"
    assert state.mode == "edit"
    assert "writer_llm.temperature" in state.field_errors
    assert not toml_path.exists()
    assert not secrets_path.exists()
    assert ctx.config.writer_llm.temperature == 0.5


def test_select_provider_preserves_unlisted_active_model_on_switch_back(
    tmp_path: Path,
) -> None:
    cfg = _make_config(tmp_path, model="openai/gpt-4o")
    state = ConfigState(resolved_path=tmp_path / "config.toml")
    state.enter_edit(cfg)

    options, selected = state.select_provider("gemini", cfg)
    assert options == list(LLM_MODELS_BY_PROVIDER["gemini"])
    assert selected == LLM_MODELS_BY_PROVIDER["gemini"][0]
    assert state.form_values["writer_llm.model"] == f"gemini/{selected}"

    back_options, back_selected = state.select_provider("openai", cfg)
    assert back_selected == "gpt-4o"
    assert "gpt-4o" in back_options
    assert state.form_values["writer_llm.model"] == "openai/gpt-4o"


def test_select_model_canonicalizes_aliases_and_cross_provider_entries(
    tmp_path: Path,
) -> None:
    cfg = _make_config(tmp_path, model="gemini/gemini-3.5-flash-lite")
    state = ConfigState(resolved_path=tmp_path / "config.toml")
    state.enter_edit(cfg)

    provider, options, model = state.select_model("gemini", "claude/claude-sonnet-5-5")
    assert provider == "anthropic"
    assert model == "claude-sonnet-5-5"
    assert "claude-sonnet-5-5" in options
    assert state.form_values["writer_llm.model"] == "anthropic/claude-sonnet-5-5"

    custom_provider, custom_options, custom_model = state.select_model(
        "anthropic", "vllm/llama3"
    )
    assert custom_provider == "custom"
    assert custom_options == ["vllm/llama3"]
    assert custom_model == "vllm/llama3"
    assert state.form_values["writer_llm.model"] == "vllm/llama3"


def test_apply_config_save_reload_failure_reports_disk_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config_state_mod, "detect_env_overrides", lambda: {})
    cfg = _make_config(
        tmp_path,
        local_model_path=default_local_model_path(
            "BAAI/bge-large-en-v1.5", base_dir=tmp_path
        ),
    )
    ctx = AppContext(config=cfg)

    def _fail_reload(_new_cfg: AppConfig) -> frozenset[str]:
        raise RuntimeError("reload exploded")

    monkeypatch.setattr(ctx, "reload_config", _fail_reload)
    toml_path = tmp_path / "config.toml"
    secrets_path = tmp_path / "secrets.toml"
    state = ConfigState(resolved_path=toml_path, secrets_path=secrets_path)
    state.enter_edit(cfg)
    state.set_field("writer_llm.temperature", 0.9)

    result = apply_config_save(ctx, state)

    assert result.ok is False
    assert result.tone == "negative"
    assert "saved to disk" in result.message
    assert "reload exploded" in result.message
    assert toml_path.exists()
    assert state.mode == "edit"


def test_researcher_secret_edit_lifecycle_isolated_from_writer(tmp_path: Path) -> None:
    cfg = _make_config(
        tmp_path,
        api_key="writer-existing",
        researcher_api_key="researcher-existing",
    )
    state = ConfigState(resolved_path=tmp_path / "config.toml")
    state.enter_edit(cfg)

    assert state.resolve_api_key_action() == ("keep", None)
    assert state.resolve_api_key_action(section="researcher_llm") == ("keep", None)

    # Researcher key input and writer clear flag stay independent.
    state.field_errors["researcher_llm.api_key"] = "stale error"
    state.set_api_key_input("  new-researcher-key  ", section="researcher_llm")
    assert "researcher_llm.api_key" not in state.field_errors
    assert state.resolve_api_key_action(section="researcher_llm") == (
        "set",
        "new-researcher-key",
    )
    assert state.resolve_api_key_action() == ("keep", None)

    state.set_api_key_input("new-writer-key")
    state.set_clear_api_key(True, section="researcher_llm")
    assert state.resolve_api_key_action() == ("set", "new-writer-key")
    assert state.resolve_api_key_action(section="researcher_llm") == ("clear", None)

    built, errors = state.validate_and_build(cfg)
    assert errors == {}
    assert built is not None
    assert built.writer_llm.api_key.get_secret_value() == "new-writer-key"
    assert built.researcher_llm.api_key.get_secret_value() == ""

    # Re-entering edit while already editing must preserve researcher secret edits.
    state.enter_edit(cfg)
    assert state.resolve_api_key_action(section="researcher_llm") == ("clear", None)

    # cancel_edit resets researcher secret state alongside writer state.
    state.cancel_edit()
    assert state.resolve_api_key_action() == ("keep", None)
    assert state.resolve_api_key_action(section="researcher_llm") == ("keep", None)


def test_researcher_llm_provider_model_and_env_locks_isolated_from_writer(
    tmp_path: Path,
) -> None:
    cfg = _make_config(
        tmp_path,
        api_key="writer-key",
        researcher_api_key="researcher-key",
        model="gemini/gemini-3.5-flash-lite",
        researcher_model="openai/gpt-4o",
    )
    state = ConfigState(resolved_path=tmp_path / "config.toml")
    state.enter_edit(cfg)

    # Switching researcher provider/model does not touch writer state.
    _, selected = state.select_provider("gemini", cfg, section="researcher_llm")
    assert state.form_values["researcher_llm.model"] == f"gemini/{selected}"
    assert state.form_values["writer_llm.model"] == "gemini/gemini-3.5-flash-lite"
    assert state.provider_changed(cfg, section="researcher_llm") is True
    assert state.provider_changed(cfg) is False

    state.select_model("gemini", "claude/claude-sonnet-5-5", section="researcher_llm")
    assert state.form_values["researcher_llm.model"] == "anthropic/claude-sonnet-5-5"
    assert state.form_values["writer_llm.model"] == "gemini/gemini-3.5-flash-lite"

    # Researcher without an active key never raises provider_changed even if writer has a key.
    no_researcher_key_cfg = _make_config(
        tmp_path,
        api_key="writer-key",
        researcher_api_key="",
        researcher_model="openai/gpt-4o",
    )
    no_key_state = ConfigState(resolved_path=tmp_path / "config.toml")
    no_key_state.enter_edit(no_researcher_key_cfg)
    no_key_state.select_provider(
        "gemini", no_researcher_key_cfg, section="researcher_llm"
    )
    assert (
        no_key_state.provider_changed(no_researcher_key_cfg, section="researcher_llm")
        is False
    )

    # Env locks on researcher_llm block researcher mutations while leaving writer editable.
    locked = ConfigState(
        resolved_path=tmp_path / "config.toml",
        env_overrides={
            "researcher_llm.model": "RESEARCHER_LLM__MODEL",
            "researcher_llm.api_key": "RESEARCHER_LLM__API_KEY",
        },
    )
    locked.enter_edit(cfg)
    locked.select_provider("gemini", cfg, section="researcher_llm")
    locked.select_model(
        "openai", "anthropic/claude-sonnet-5-5", section="researcher_llm"
    )
    locked.set_api_key_input("blocked-key", section="researcher_llm")
    locked.set_clear_api_key(True, section="researcher_llm")
    assert locked.resolve_api_key_action(section="researcher_llm") == ("keep", None)
    assert locked.provider_changed(cfg, section="researcher_llm") is False

    locked.select_provider("openai", cfg)
    assert locked.provider_changed(cfg) is True
    locked.set_api_key_input("writer-updated")

    built, errors = locked.validate_and_build(cfg)
    assert errors == {}
    assert built is not None
    assert built.researcher_llm.model == "openai/gpt-4o"
    assert built.researcher_llm.api_key.get_secret_value() == "researcher-key"
    assert built.writer_llm.model.startswith("openai/")
    assert built.writer_llm.api_key.get_secret_value() == "writer-updated"


def test_apply_config_save_persists_researcher_settings_and_secret_actions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config_state_mod, "detect_env_overrides", lambda: {})
    cfg = _make_config(
        tmp_path,
        api_key="writer-key",
        researcher_api_key="",
        local_model_path=default_local_model_path(
            "BAAI/bge-large-en-v1.5", base_dir=tmp_path
        ),
    )
    ctx = AppContext(config=cfg)
    toml_path = tmp_path / "config.toml"
    secrets_path = tmp_path / "secrets.toml"
    secrets_path.write_text('[writer_llm]\napi_key = "writer-key"\n', encoding="utf-8")
    state = ConfigState(resolved_path=toml_path, secrets_path=secrets_path)

    # 1. Set researcher key + settings while keeping writer key untouched.
    state.enter_edit(ctx.config)
    state.set_field("researcher_llm.model", "openai/gpt-6.2-sol")
    state.set_field("researcher_llm.temperature", 0.4)
    state.set_api_key_input("researcher-secret-1", section="researcher_llm")

    result = apply_config_save(ctx, state)
    assert result.ok is True
    assert ctx.config.researcher_llm.model == "openai/gpt-6.2-sol"
    assert ctx.config.researcher_llm.temperature == 0.4
    assert ctx.config.researcher_llm.api_key.get_secret_value() == "researcher-secret-1"
    assert ctx.config.writer_llm.api_key.get_secret_value() == "writer-key"

    saved_cfg = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    saved_secrets = tomllib.loads(secrets_path.read_text(encoding="utf-8"))
    assert saved_cfg["researcher_llm"]["model"] == "openai/gpt-6.2-sol"
    assert saved_cfg["researcher_llm"]["temperature"] == 0.4
    assert "api_key" not in saved_cfg["writer_llm"]
    assert "api_key" not in saved_cfg["researcher_llm"]
    assert saved_secrets["writer_llm"]["api_key"] == "writer-key"
    assert saved_secrets["researcher_llm"]["api_key"] == "researcher-secret-1"

    # 2. Keep researcher key while updating researcher settings and rotating writer key.
    state.enter_edit(ctx.config)
    state.set_field("researcher_llm.temperature", 0.1)
    state.set_api_key_input("writer-key-2")

    result = apply_config_save(ctx, state)
    assert result.ok is True
    assert ctx.config.researcher_llm.temperature == 0.1
    assert ctx.config.researcher_llm.api_key.get_secret_value() == "researcher-secret-1"
    assert ctx.config.writer_llm.api_key.get_secret_value() == "writer-key-2"

    saved_secrets = tomllib.loads(secrets_path.read_text(encoding="utf-8"))
    assert saved_secrets["writer_llm"]["api_key"] == "writer-key-2"
    assert saved_secrets["researcher_llm"]["api_key"] == "researcher-secret-1"

    # 3. Clear researcher key without removing writer key or leaking secrets to config.toml.
    state.enter_edit(ctx.config)
    state.set_clear_api_key(True, section="researcher_llm")

    result = apply_config_save(ctx, state)
    assert result.ok is True
    assert ctx.config.researcher_llm.api_key.get_secret_value() == ""
    assert ctx.config.writer_llm.api_key.get_secret_value() == "writer-key-2"

    saved_cfg = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    saved_secrets = tomllib.loads(secrets_path.read_text(encoding="utf-8"))
    assert "api_key" not in saved_cfg["writer_llm"]
    assert "api_key" not in saved_cfg["researcher_llm"]
    assert saved_secrets["writer_llm"]["api_key"] == "writer-key-2"
    assert "researcher_llm" not in saved_secrets


def test_trend_sources_edit_buffer_isolation_and_env_lock(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    original_sources = [source.model_copy() for source in cfg.trends.sources]
    state = ConfigState(resolved_path=tmp_path / "config.toml")
    state.enter_edit(cfg)

    new_idx = len(original_sources)
    state.add_trend_source()
    state.update_trend_source(0, "enabled", False)
    state.update_trend_source(new_idx, "name", "InfoQ")
    state.update_trend_source(new_idx, "target", "infoq.com")
    state.remove_trend_source(1)

    # Active config must remain untouched while editing the buffer.
    assert cfg.trends.sources == original_sources
    buffered = state.form_values["trends.sources"]
    assert len(buffered) == len(original_sources)
    assert buffered[0]["enabled"] is False
    assert buffered[-1]["name"] == "InfoQ"
    assert buffered[-1]["target"] == "infoq.com"
    assert buffered[-1]["enabled"] is True

    # Env-locked trends.sources ignores add, update, and remove mutations.
    locked = ConfigState(
        resolved_path=tmp_path / "config.toml",
        env_overrides={"trends.sources": "TRENDS__SOURCES"},
    )
    locked.enter_edit(cfg)
    snapshot_before = [dict(row) for row in locked.form_values["trends.sources"]]
    locked.add_trend_source()
    locked.update_trend_source(0, "name", "Blocked")
    locked.remove_trend_source(0)

    assert locked.form_values["trends.sources"] == snapshot_before
    built, errors = locked.validate_and_build(cfg)
    assert errors == {}
    assert built is not None
    assert built.trends.sources == original_sources


def test_trend_sources_validation_trimming_and_apply_config_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config_state_mod, "detect_env_overrides", lambda: {})
    cfg = _make_config(
        tmp_path,
        local_model_path=default_local_model_path(
            "BAAI/bge-large-en-v1.5", base_dir=tmp_path
        ),
    )
    ctx = AppContext(config=cfg)
    toml_path = tmp_path / "config.toml"
    secrets_path = tmp_path / "secrets.toml"
    state = ConfigState(resolved_path=toml_path, secrets_path=secrets_path)
    state.enter_edit(cfg)

    new_idx = len(cfg.trends.sources)
    state.update_trend_source(0, "name", "   ")
    state.add_trend_source()
    state.update_trend_source(new_idx, "target", "   ")

    built, errors = state.validate_and_build(cfg)
    assert built is None
    assert "trends.sources.0.name" in errors
    assert f"trends.sources.{new_idx}.name" in errors
    assert f"trends.sources.{new_idx}.target" in errors
    assert state.field_errors == errors

    # Editing a row clears only its matching field error; removing clears that row's errors.
    state.update_trend_source(0, "name", "  Euronews Business  ")
    state.update_trend_source(0, "target", "  euronews.com  ")
    state.update_trend_source(0, "category", "  Business & Finance  ")
    assert "trends.sources.0.name" not in state.field_errors
    assert f"trends.sources.{new_idx}.name" in state.field_errors
    assert f"trends.sources.{new_idx}.target" in state.field_errors

    state.remove_trend_source(new_idx)
    assert f"trends.sources.{new_idx}.name" not in state.field_errors
    assert f"trends.sources.{new_idx}.target" not in state.field_errors

    # Add a valid source with extra whitespace and blank optional category; update trends scalars.
    state.add_trend_source()
    assert state.trend_sources()[-1]["category"] == ""
    state.update_trend_source(new_idx, "name", "  InfoQ  ")
    state.update_trend_source(new_idx, "target", "  infoq.com  ")
    state.update_trend_source(new_idx, "category", "   ")
    state.update_trend_source(new_idx, "enabled", False)
    state.set_field("trends.max_results", 7)
    state.set_field("trends.recency_days", 14)

    result = apply_config_save(ctx, state)
    assert result.ok is True
    assert state.mode == "view"
    assert ctx.config.trends.max_results == 7
    assert ctx.config.trends.recency_days == 14
    assert ctx.config.trends.sources[0].name == "Euronews Business"
    assert ctx.config.trends.sources[0].target == "euronews.com"
    assert ctx.config.trends.sources[0].category == "Business & Finance"
    assert ctx.config.trends.sources[-1].name == "InfoQ"
    assert ctx.config.trends.sources[-1].target == "infoq.com"
    assert ctx.config.trends.sources[-1].category == ""
    assert ctx.config.trends.sources[-1].enabled is False

    saved_cfg = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    assert saved_cfg["trends"]["max_results"] == 7
    assert saved_cfg["trends"]["recency_days"] == 14
    assert saved_cfg["trends"]["sources"][0]["name"] == "Euronews Business"
    assert saved_cfg["trends"]["sources"][0]["category"] == "Business & Finance"
    assert saved_cfg["trends"]["sources"][-1]["name"] == "InfoQ"
    assert saved_cfg["trends"]["sources"][-1]["target"] == "infoq.com"
    assert saved_cfg["trends"]["sources"][-1]["category"] == ""
    assert saved_cfg["trends"]["sources"][-1]["enabled"] is False


def test_trend_freshness_options_includes_any_time_and_preserves_custom_days() -> None:
    default_opts = trend_freshness_options(30)
    assert default_opts["0"] == "Any time"
    assert default_opts["30"] == "Past month"

    custom_opts = trend_freshness_options(14)
    assert custom_opts["14"] == "Last 14d"
    assert custom_opts["0"] == "Any time"
