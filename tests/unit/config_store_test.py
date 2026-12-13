from __future__ import annotations

import os
import stat
import tomllib
from pathlib import Path

import pytest
from pydantic import SecretStr

from linkedin_idea_to_post import config
from linkedin_idea_to_post.config import (
    AppConfig,
    DraftingSettings,
    EmbeddingSettings,
    LlmSettings,
    PersistenceSettings,
    ResearcherLlmSettings,
    resolve_secrets_path,
)
from linkedin_idea_to_post.config_store import save_config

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
        "LI2P_CONFIG",
    }
)


@pytest.fixture(autouse=True)
def _clear_config_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var_name in list(os.environ):
        if var_name.upper() in _CONFIG_ENV_VARS:
            monkeypatch.delenv(var_name, raising=False)


def test_resolve_secrets_path_defaults_to_app_dir_and_respects_explicit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    app_dir = tmp_path / "app-data"
    cwd_dir = tmp_path / "workspace"
    cwd_dir.mkdir()
    (cwd_dir / "config.toml").write_text("", encoding="utf-8")
    (cwd_dir / "secrets.toml").write_text("", encoding="utf-8")

    monkeypatch.setattr(config, "APP_DIR", app_dir)
    monkeypatch.chdir(cwd_dir)

    assert resolve_secrets_path() == app_dir / "secrets.toml"

    explicit = tmp_path / "custom-secrets.toml"
    assert resolve_secrets_path(explicit) == explicit


def test_save_config_excludes_api_key_from_config_and_writes_0600_secrets(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.toml"
    secrets_path = tmp_path / "secrets.toml"
    cfg = AppConfig(
        storage=PersistenceSettings(
            db_path=tmp_path / "archive.db",
            post_get_all_page_size=25,
        ),
        drafting=DraftingSettings(
            voice_examples_count=4,
            knowledge_examples_count=6,
            draft_history_limit=5,
        ),
        embedding=EmbeddingSettings(
            model_name="all-MiniLM-L6-v2",
            local_model_path=tmp_path / "models" / "all-MiniLM-L6-v2",
            device="cpu",
        ),
        writer_llm=LlmSettings(
            api_key=SecretStr("sk-in-memory-secret"),
            model="openai/gpt-4o",
            temperature=0.6,
            max_tokens=2048,
        ),
    )

    save_config(
        cfg,
        config_path,
        secrets_path,
        api_key_action="set",
        new_api_key="sk-persisted-secret",
    )

    raw_config = config_path.read_text(encoding="utf-8")
    assert "sk-in-memory-secret" not in raw_config
    assert "sk-persisted-secret" not in raw_config

    parsed_config = tomllib.loads(raw_config)
    assert "api_key" not in parsed_config.get("writer_llm", {})
    assert parsed_config["storage"]["db_path"] == str(tmp_path / "archive.db")
    assert parsed_config["storage"]["post_get_all_page_size"] == 25
    assert parsed_config["drafting"]["voice_examples_count"] == 4
    assert parsed_config["drafting"]["knowledge_examples_count"] == 6
    assert parsed_config["drafting"]["draft_history_limit"] == 5
    assert parsed_config["embedding"]["model_name"] == "all-MiniLM-L6-v2"
    assert parsed_config["embedding"]["device"] == "cpu"
    assert parsed_config["writer_llm"]["model"] == "openai/gpt-4o"
    assert parsed_config["writer_llm"]["temperature"] == 0.6
    assert parsed_config["writer_llm"]["max_tokens"] == 2048

    assert secrets_path.is_file()
    assert stat.S_IMODE(secrets_path.stat().st_mode) == 0o600
    parsed_secrets = tomllib.loads(secrets_path.read_text(encoding="utf-8"))
    assert parsed_secrets["writer_llm"]["api_key"] == "sk-persisted-secret"


def test_save_config_keep_preserves_and_clear_removes_secret(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    secrets_path = tmp_path / "secrets.toml"
    cfg = AppConfig()

    # Clear on missing secrets file is a safe no-op
    save_config(cfg, config_path, secrets_path, api_key_action="clear")
    assert not secrets_path.exists()

    # Set, then keep leaves existing secrets.toml untouched
    save_config(
        cfg,
        config_path,
        secrets_path,
        api_key_action="set",
        new_api_key="sk-existing",
    )
    saved_secrets_text = secrets_path.read_text(encoding="utf-8")

    save_config(cfg, config_path, secrets_path, api_key_action="keep")
    assert secrets_path.read_text(encoding="utf-8") == saved_secrets_text

    # Clear removes stored secret key
    save_config(cfg, config_path, secrets_path, api_key_action="clear")
    if secrets_path.exists():
        raw_secrets = secrets_path.read_text(encoding="utf-8")
        assert "sk-existing" not in raw_secrets
        parsed_secrets = tomllib.loads(raw_secrets)
        assert not parsed_secrets.get("writer_llm", {}).get("api_key", "")


def test_save_config_atomic_write_keeps_original_and_cleans_temp_on_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config_dir = tmp_path / "cfg"
    config_dir.mkdir()
    config_path = config_dir / "config.toml"
    secrets_path = tmp_path / "secrets.toml"

    original_text = "[storage]\npost_get_all_page_size = 11\n"
    config_path.write_text(original_text, encoding="utf-8")

    def _fail_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        raise OSError("simulated atomic replace failure")

    monkeypatch.setattr(os, "replace", _fail_replace)

    with pytest.raises(OSError, match="simulated atomic replace failure"):
        save_config(AppConfig(), config_path, secrets_path, api_key_action="keep")

    assert config_path.read_text(encoding="utf-8") == original_text
    assert [p.name for p in config_dir.iterdir()] == ["config.toml"]


def test_app_config_merges_config_and_secrets_with_env_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config_path = tmp_path / "custom-config.toml"
    secrets_path = tmp_path / "secrets.toml"
    config_path.write_text(
        '[writer_llm]\nmodel = "openai/gpt-4o"\ntemperature = 0.8\n',
        encoding="utf-8",
    )
    secrets_path.write_text(
        '[writer_llm]\napi_key = "sk-from-secrets"\n',
        encoding="utf-8",
    )

    monkeypatch.setattr(config, "APP_DIR", tmp_path)
    monkeypatch.setenv("LI2P_CONFIG", str(config_path))

    merged = AppConfig()
    assert merged.writer_llm.model == "openai/gpt-4o"
    assert merged.writer_llm.temperature == 0.8
    assert merged.writer_llm.api_key.get_secret_value() == "sk-from-secrets"
    assert merged.has_api_key is True

    monkeypatch.setenv("WRITER_LLM__API_KEY", "sk-from-env")
    overridden = AppConfig()
    assert overridden.writer_llm.api_key.get_secret_value() == "sk-from-env"
    assert overridden.writer_llm.model == "openai/gpt-4o"
    assert overridden.writer_llm.temperature == 0.8


def test_save_config_validates_inputs_before_writing(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    secrets_path = tmp_path / "secrets.toml"
    cfg = AppConfig()

    with pytest.raises(ValueError, match="Unsupported api_key_action"):
        save_config(
            cfg,
            config_path,
            secrets_path,
            api_key_action="invalid",  # type: ignore[arg-type]
        )
    assert not config_path.exists()
    assert not secrets_path.exists()

    for blank_key in (None, "", "   "):
        with pytest.raises(ValueError, match="new_api_key must be non-empty"):
            save_config(
                cfg,
                config_path,
                secrets_path,
                api_key_action="set",
                new_api_key=blank_key,
            )
    assert not config_path.exists()
    assert not secrets_path.exists()

    same_path = tmp_path / "same.toml"
    with pytest.raises(ValueError, match="must be distinct files"):
        save_config(cfg, same_path, tmp_path / "." / "same.toml", api_key_action="keep")
    assert not same_path.exists()


def test_save_config_manages_researcher_api_key_independently_and_excludes_both_from_config(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.toml"
    secrets_path = tmp_path / "secrets.toml"
    cfg = AppConfig(
        writer_llm=LlmSettings(api_key=SecretStr("sk-writer-in-memory")),
        researcher_llm=ResearcherLlmSettings(
            api_key=SecretStr("sk-researcher-in-memory")
        ),
    )

    save_config(
        cfg,
        config_path,
        secrets_path,
        api_key_action="set",
        new_api_key="sk-writer-persisted",
        researcher_api_key_action="set",
        new_researcher_api_key="sk-researcher-persisted",
    )

    raw_config = config_path.read_text(encoding="utf-8")
    for secret in (
        "sk-writer-in-memory",
        "sk-researcher-in-memory",
        "sk-writer-persisted",
        "sk-researcher-persisted",
    ):
        assert secret not in raw_config

    parsed_config = tomllib.loads(raw_config)
    assert "api_key" not in parsed_config.get("writer_llm", {})
    assert "api_key" not in parsed_config.get("researcher_llm", {})

    assert secrets_path.is_file()
    assert stat.S_IMODE(secrets_path.stat().st_mode) == 0o600
    parsed_secrets = tomllib.loads(secrets_path.read_text(encoding="utf-8"))
    assert parsed_secrets["writer_llm"]["api_key"] == "sk-writer-persisted"
    assert parsed_secrets["researcher_llm"]["api_key"] == "sk-researcher-persisted"

    save_config(
        cfg,
        config_path,
        secrets_path,
        api_key_action="keep",
        researcher_api_key_action="clear",
    )

    assert secrets_path.is_file()
    assert stat.S_IMODE(secrets_path.stat().st_mode) == 0o600
    raw_after_clear = secrets_path.read_text(encoding="utf-8")
    assert "sk-researcher-persisted" not in raw_after_clear
    parsed_after_clear = tomllib.loads(raw_after_clear)
    assert parsed_after_clear["writer_llm"]["api_key"] == "sk-writer-persisted"
    assert not parsed_after_clear.get("researcher_llm", {}).get("api_key", "")
