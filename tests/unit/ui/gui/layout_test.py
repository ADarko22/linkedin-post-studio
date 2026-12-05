from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, get_args

import pytest

from linkedin_idea_to_post.app_context import AppContext
from linkedin_idea_to_post.config import (
    AppConfig,
    EmbeddingSettings,
    PersistenceSettings,
)
from linkedin_idea_to_post.ui.gui import layout
from linkedin_idea_to_post.ui.gui.styles import LayoutClass


class _FakeNotification:
    def __init__(
        self,
        message: str,
        *,
        is_deleted: bool = False,
        dismiss_error: Exception | None = None,
        **kwargs: Any,
    ) -> None:
        self.message, self.kwargs, self.is_deleted = message, kwargs, is_deleted
        self.dismiss_calls = 0
        self._dismiss_error = dismiss_error

    def dismiss(self) -> None:
        self.dismiss_calls += 1
        if self._dismiss_error is not None:
            raise self._dismiss_error


def _make_ctx(tmp_path: Path, model_name: str, *, cached: bool) -> AppContext:
    model_dir = tmp_path / "models" / "test-model"
    if cached:
        model_dir.mkdir(parents=True, exist_ok=True)
        (model_dir / "config.json").write_text("{}", encoding="utf-8")
    cfg = AppConfig(
        storage=PersistenceSettings(db_path=tmp_path / "layout.db"),
        embedding=EmbeddingSettings(model_name=model_name, local_model_path=model_dir),
    )
    return AppContext(config=cfg, offline=True)


def _stub_notifications(
    monkeypatch: pytest.MonkeyPatch, **opts: Any
) -> list[_FakeNotification]:
    created: list[_FakeNotification] = []

    def _create(message: str, **kwargs: Any) -> _FakeNotification:
        notif = _FakeNotification(message, **opts, **kwargs)
        created.append(notif)
        return notif

    monkeypatch.setattr(layout.ui, "notification", _create)
    return created


def test_run_with_embedding_feedback_cached_skips_notification_and_tracks_busy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    created = _stub_notifications(monkeypatch)
    ctx = _make_ctx(tmp_path, "BAAI/bge-large-en-v1.5", cached=True)
    observed_busy: list[bool] = []
    try:

        def _work() -> str:
            observed_busy.append(ctx.is_busy)
            return "ok"

        assert asyncio.run(layout.run_with_embedding_feedback(ctx, _work)) == "ok"
        assert observed_busy == [True]
        assert ctx.is_busy is False
        assert created == []
    finally:
        ctx.close()


@pytest.mark.parametrize(
    ("model_name", "expected_message"),
    [
        (
            "BAAI/bge-small-en-v1.5",
            "Downloading embedding model BAAI/bge-small-en-v1.5 (~130 MB) on first use...",
        ),
        (
            "custom/my-embedder",
            "Downloading embedding model custom/my-embedder on first use...",
        ),
    ],
)
def test_run_with_embedding_feedback_uncached_shows_and_dismisses_spinner(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    model_name: str,
    expected_message: str,
) -> None:
    created = _stub_notifications(monkeypatch)
    ctx = _make_ctx(tmp_path, model_name, cached=False)
    try:
        assert asyncio.run(layout.run_with_embedding_feedback(ctx, lambda: 42)) == 42
        assert len(created) == 1
        assert created[0].message == expected_message
        assert created[0].kwargs == {"spinner": True, "timeout": None, "type": "info"}
        assert created[0].dismiss_calls == 1
    finally:
        ctx.close()


@pytest.mark.parametrize(
    ("opts", "expected_dismiss_calls"),
    [
        ({}, 1),
        ({"dismiss_error": RuntimeError("client deleted")}, 1),
        ({"is_deleted": True}, 0),
    ],
)
def test_run_with_embedding_feedback_dismisses_cleanly_on_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    opts: dict[str, Any],
    expected_dismiss_calls: int,
) -> None:
    created = _stub_notifications(monkeypatch, **opts)
    ctx = _make_ctx(tmp_path, "all-MiniLM-L6-v2", cached=False)
    try:

        def _boom() -> None:
            raise ValueError("download failed")

        with pytest.raises(ValueError, match="download failed"):
            asyncio.run(layout.run_with_embedding_feedback(ctx, _boom))
        assert len(created) == 1
        assert created[0].dismiss_calls == expected_dismiss_calls
    finally:
        ctx.close()


def test_modal_size_literal_matches_modal_widths() -> None:
    assert set(get_args(layout.ModalSize)) == set(LayoutClass.MODAL_WIDTHS)
