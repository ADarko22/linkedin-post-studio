from __future__ import annotations

import os
import tempfile
import tomllib
from pathlib import Path
from typing import Any, Literal

import tomli_w

from linkedin_idea_to_post.config import AppConfig

ApiKeyAction = Literal["keep", "set", "clear"]
_VALID_API_KEY_ACTIONS = frozenset({"keep", "set", "clear"})


def _atomic_write_toml(
    path: Path,
    data: dict[str, Any],
    *,
    mode: int | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = tomli_w.dumps(data)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            # Apply restrictive permissions before secret content is written or exposed.
            if mode is not None:
                os.chmod(tmp_path, mode)
            tmp_file.write(rendered)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise


def _load_toml_or_empty(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    with path.open("rb") as fh:
        return tomllib.load(fh)


def _validate_api_key_action(
    action: ApiKeyAction,
    new_key: str | None,
    *,
    action_param: str,
    key_param: str,
) -> str:
    if action not in _VALID_API_KEY_ACTIONS:
        raise ValueError(f"Unsupported {action_param}: {action!r}")

    cleaned_key = (new_key or "").strip()
    if action == "set" and not cleaned_key:
        raise ValueError(
            f"{key_param} must be non-empty when {action_param}='set'; "
            f"use {action_param}='clear' to remove the stored key."
        )
    return cleaned_key


def _apply_secret_action(
    data: dict[str, Any],
    section: str,
    action: ApiKeyAction,
    cleaned_key: str,
) -> None:
    if action == "keep":
        return
    if action == "set":
        section_data = data.get(section)
        if not isinstance(section_data, dict):
            section_data = {}
            data[section] = section_data
        section_data["api_key"] = cleaned_key
        return

    section_data = data.get(section)
    if isinstance(section_data, dict):
        section_data.pop("api_key", None)
        if not section_data:
            data.pop(section, None)


def save_config(
    config: AppConfig,
    config_path: Path,
    secrets_path: Path,
    *,
    api_key_action: ApiKeyAction = "keep",
    new_api_key: str | None = None,
    researcher_api_key_action: ApiKeyAction = "keep",
    new_researcher_api_key: str | None = None,
) -> None:
    """Persist non-secret settings to ``config_path`` and manage API keys in ``secrets_path``."""
    cleaned_writer_key = _validate_api_key_action(
        api_key_action,
        new_api_key,
        action_param="api_key_action",
        key_param="new_api_key",
    )
    cleaned_researcher_key = _validate_api_key_action(
        researcher_api_key_action,
        new_researcher_api_key,
        action_param="researcher_api_key_action",
        key_param="new_researcher_api_key",
    )

    if config_path.resolve() == secrets_path.resolve():
        raise ValueError("config_path and secrets_path must be distinct files.")

    config_payload: dict[str, Any] = config.model_dump(
        mode="json",
        exclude={"writer_llm": {"api_key"}, "researcher_llm": {"api_key"}},
    )
    _atomic_write_toml(config_path, config_payload)

    actions = (api_key_action, researcher_api_key_action)
    if all(action == "keep" for action in actions):
        return
    if not secrets_path.is_file() and "set" not in actions:
        return

    data = _load_toml_or_empty(secrets_path)
    _apply_secret_action(data, "writer_llm", api_key_action, cleaned_writer_key)
    _apply_secret_action(
        data, "researcher_llm", researcher_api_key_action, cleaned_researcher_key
    )
    if not data:
        secrets_path.unlink(missing_ok=True)
        return
    _atomic_write_toml(secrets_path, data, mode=0o600)
