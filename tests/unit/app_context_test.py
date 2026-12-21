from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from linkedin_post_studio.adapters.embedding.embedding_generator import (
    is_embedding_model_cached,
)
from linkedin_post_studio.adapters.persistence.database import close_sqlite_connection
from linkedin_post_studio.app_context import AppContext, ContextBusyError
from linkedin_post_studio.config import (
    AppConfig,
    DraftingSettings,
    EmbeddingSettings,
    LlmSettings,
    PersistenceSettings,
)
from linkedin_post_studio.domain.post import Post


@pytest.fixture(autouse=True)
def _forbid_real_sentence_transformer(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("SentenceTransformer must not be loaded unexpectedly")

    monkeypatch.setattr(
        "linkedin_post_studio.adapters.embedding.embedding_generator.SentenceTransformer",
        _fail,
    )


def _make_config(tmp_path: Path, name: str, page_size: int) -> AppConfig:
    return AppConfig(
        storage=PersistenceSettings(
            db_path=tmp_path / f"{name}.db",
            post_get_all_page_size=page_size,
        ),
        drafting=DraftingSettings(),
        embedding=EmbeddingSettings(
            local_model_path=tmp_path / "models" / "all-MiniLM-L6-v2",
            device="auto",
        ),
        writer_llm=LlmSettings(temperature=0.5),
    )


def _warm_all_services(ctx: AppContext) -> dict[str, object]:
    """Populate all cached services without loading PyTorch weights."""
    return {
        "db_connection": ctx.db_connection,
        "unit_of_work": ctx.unit_of_work,
        "post_storage": ctx.post_storage,
        "embedding_storage": ctx.embedding_storage,
        "retriever": ctx.retriever,
        "embedding_generator": ctx.embedding_generator,
        "post_store_manager": ctx.post_store_manager,
        "draft_context_service": ctx.draft_context_service,
        "draft_service": ctx.draft_service,
        "trend_research_service": ctx.trend_research_service,
        "csv_importer": ctx.csv_importer,
        "insights_service": ctx.insights_service,
    }


def test_app_context_close_and_reload_config_invalidate_cached_services_and_close_db(
    tmp_path: Path,
) -> None:
    cfg1 = _make_config(tmp_path, "first", page_size=15)
    ctx = AppContext(config=cfg1, offline=True)

    uow1 = ctx.unit_of_work
    storage1 = ctx.post_storage
    emb_storage1 = ctx.embedding_storage
    retriever1 = ctx.retriever
    conn1 = ctx._db_connection
    assert conn1 is not None
    assert (tmp_path / "first.db").exists()

    cfg2 = _make_config(tmp_path, "second", page_size=30)
    ctx.reload_config(cfg2)

    assert ctx.config == cfg2
    assert ctx._db_connection is None
    with pytest.raises(sqlite3.ProgrammingError):
        conn1.execute("SELECT 1")

    assert ctx.unit_of_work is not uow1
    assert ctx.post_storage is not storage1
    assert ctx.embedding_storage is not emb_storage1
    assert ctx.retriever is not retriever1
    conn2 = ctx._db_connection
    assert conn2 is not None
    assert (tmp_path / "second.db").exists()

    # close() closes the active connection, invalidates cached services, and is idempotent
    storage2 = ctx.post_storage
    ctx.close()
    assert ctx._db_connection is None
    with pytest.raises(sqlite3.ProgrammingError):
        conn2.execute("SELECT 1")
    assert ctx.post_storage is not storage2

    ctx.close()
    assert ctx._db_connection is None


def test_close_sqlite_connection_ignores_cross_thread_programming_error() -> None:
    conn = MagicMock(spec=sqlite3.Connection)
    conn.close.side_effect = sqlite3.ProgrammingError("wrong thread")

    close_sqlite_connection(conn)

    conn.close.assert_called_once_with()


def test_reload_config_writer_llm_only_invalidates_draft_service(
    tmp_path: Path,
) -> None:
    cfg = _make_config(tmp_path, "app", page_size=15)
    ctx = AppContext(config=cfg, offline=True)
    try:
        cached = _warm_all_services(ctx)
        new_cfg = cfg.model_copy(
            update={
                "writer_llm": cfg.writer_llm.model_copy(update={"temperature": 0.9})
            }
        )

        ctx.reload_config(new_cfg)

        assert ctx.config == new_cfg
        assert "draft_service" not in ctx.__dict__
        assert ctx.__dict__["post_storage"] is cached["post_storage"]
        assert ctx.__dict__["draft_context_service"] is cached["draft_context_service"]
        assert ctx.__dict__["embedding_generator"] is cached["embedding_generator"]
        assert ctx._db_connection is cached["db_connection"]
        assert ctx._db_connection is not None
        assert tuple(ctx._db_connection.execute("SELECT 1").fetchone()) == (1,)
    finally:
        ctx.close()


def test_reload_config_drafting_only_invalidates_draft_context_service(
    tmp_path: Path,
) -> None:
    cfg = _make_config(tmp_path, "app", page_size=15)
    ctx = AppContext(config=cfg, offline=True)
    try:
        cached = _warm_all_services(ctx)
        new_cfg = cfg.model_copy(
            update={
                "drafting": cfg.drafting.model_copy(update={"voice_examples_count": 7})
            }
        )

        ctx.reload_config(new_cfg)

        assert "draft_context_service" not in ctx.__dict__
        assert ctx.__dict__["draft_service"] is cached["draft_service"]
        assert ctx.__dict__["post_storage"] is cached["post_storage"]
        assert ctx.__dict__["embedding_generator"] is cached["embedding_generator"]
    finally:
        ctx.close()


def test_reload_config_storage_page_size_preserves_db_and_services_and_notifies(
    tmp_path: Path,
) -> None:
    cfg = _make_config(tmp_path, "app", page_size=15)
    ctx = AppContext(config=cfg, offline=True)
    try:
        cached = _warm_all_services(ctx)
        events: list[tuple[AppConfig, set[str]]] = []
        ctx.subscribe_config_changed(
            lambda new_c, sections: events.append((new_c, set(sections)))
        )

        new_cfg = cfg.model_copy(
            update={
                "storage": cfg.storage.model_copy(update={"post_get_all_page_size": 40})
            }
        )
        ctx.reload_config(new_cfg)

        assert ctx._db_connection is cached["db_connection"]
        for name, instance in cached.items():
            if name == "db_connection":
                continue
            assert ctx.__dict__[name] is instance
        assert len(events) == 1
        assert events[0][0] == new_cfg
        assert "storage" in events[0][1]
    finally:
        ctx.close()


def test_reload_config_storage_db_path_closes_db_and_invalidates_db_dependents(
    tmp_path: Path,
) -> None:
    cfg = _make_config(tmp_path, "first", page_size=15)
    ctx = AppContext(config=cfg, offline=True)
    try:
        cached = _warm_all_services(ctx)
        old_conn = ctx._db_connection
        assert old_conn is not None
        new_cfg = cfg.model_copy(
            update={
                "storage": cfg.storage.model_copy(
                    update={"db_path": tmp_path / "other.db"}
                )
            }
        )

        ctx.reload_config(new_cfg)

        assert ctx._db_connection is None
        with pytest.raises(sqlite3.ProgrammingError):
            old_conn.execute("SELECT 1")

        for invalidated in (
            "unit_of_work",
            "post_storage",
            "embedding_storage",
            "retriever",
            "post_store_manager",
            "csv_importer",
            "draft_context_service",
            "insights_service",
        ):
            assert invalidated not in ctx.__dict__

        assert ctx.__dict__["draft_service"] is cached["draft_service"]
        assert ctx.__dict__["embedding_generator"] is cached["embedding_generator"]
    finally:
        ctx.close()


def test_reload_config_embedding_invalidates_embedding_dependents_only(
    tmp_path: Path,
) -> None:
    cfg = _make_config(tmp_path, "app", page_size=15)
    ctx = AppContext(config=cfg, offline=True)
    try:
        cached = _warm_all_services(ctx)
        new_cfg = cfg.model_copy(
            update={"embedding": cfg.embedding.model_copy(update={"device": "cpu"})}
        )

        ctx.reload_config(new_cfg)

        for invalidated in (
            "embedding_generator",
            "post_store_manager",
            "csv_importer",
            "draft_context_service",
            "trend_research_service",
            "insights_service",
        ):
            assert invalidated not in ctx.__dict__

        assert ctx._db_connection is cached["db_connection"]
        assert ctx.__dict__["draft_service"] is cached["draft_service"]
    finally:
        ctx.close()


def test_track_task_guards_reload_config_and_restores_busy_state(
    tmp_path: Path,
) -> None:
    cfg = _make_config(tmp_path, "app", page_size=15)
    llm_cfg = cfg.model_copy(
        update={"writer_llm": cfg.writer_llm.model_copy(update={"temperature": 0.9})}
    )
    db_cfg = _make_config(tmp_path, "other_db", page_size=15)
    ctx = AppContext(config=cfg, offline=True)
    try:
        events: list[AppConfig] = []
        ctx.subscribe_config_changed(lambda c, _sections: events.append(c))

        assert ctx.is_busy is False
        with ctx.track_task():
            assert ctx.is_busy is True
            with ctx.track_task():
                assert ctx.is_busy is True
            assert ctx.is_busy is True
            # Switching DB path while a task is active is blocked.
            with pytest.raises(ContextBusyError):
                ctx.reload_config(db_cfg)
            assert ctx.config == cfg
            assert events == []
            # Non-DB changes (e.g. LLM settings) hot-reload safely even while busy.
            changed = ctx.reload_config(llm_cfg)
            assert changed == frozenset({"writer_llm"})
            assert ctx.config == llm_cfg
            assert events == [llm_cfg]
        assert ctx.is_busy is False

        def _fail_inside_tracked_task() -> None:
            with ctx.track_task():
                assert ctx.is_busy is True
                raise RuntimeError("boom")

        with pytest.raises(RuntimeError, match="boom"):
            _fail_inside_tracked_task()
        assert ctx.is_busy is False
    finally:
        ctx.close()


def test_subscribe_config_changed_notifies_isolates_errors_and_unsubscribes(
    tmp_path: Path,
) -> None:
    cfg = _make_config(tmp_path, "app", page_size=15)
    ctx = AppContext(config=cfg, offline=True)
    try:
        received_a: list[tuple[AppConfig, set[str]]] = []
        received_b: list[tuple[AppConfig, set[str]]] = []

        def failing_listener(_c: AppConfig, _sections: object) -> None:
            raise RuntimeError("subscriber failure")

        unsub_fail = ctx.subscribe_config_changed(failing_listener)
        unsub_a = ctx.subscribe_config_changed(
            lambda c, sections: received_a.append((c, set(sections)))
        )
        unsub_b = ctx.subscribe_config_changed(
            lambda c, sections: received_b.append((c, set(sections)))
        )

        cfg2 = cfg.model_copy(
            update={
                "drafting": cfg.drafting.model_copy(update={"draft_history_limit": 8})
            }
        )
        ctx.reload_config(cfg2)

        assert received_a == [(cfg2, {"drafting"})]
        assert received_b == [(cfg2, {"drafting"})]

        # Unsubscribing stops future notifications and calling twice is a safe no-op
        unsub_a()
        unsub_a()

        cfg3 = cfg2.model_copy(
            update={
                "writer_llm": cfg2.writer_llm.model_copy(update={"temperature": 0.2})
            }
        )
        ctx.reload_config(cfg3)

        assert received_a == [(cfg2, {"drafting"})]
        assert received_b == [(cfg2, {"drafting"}), (cfg3, {"writer_llm"})]

        unsub_fail()
        unsub_b()
    finally:
        ctx.close()


def test_embedding_model_is_cached_reflects_disk_memory_and_reload(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg = _make_config(tmp_path, "cache_check", page_size=15)
    ctx = AppContext(config=cfg, offline=True)
    try:
        # Instantiating the lazy generator does not count as cached before weights load.
        assert ctx.embedding_generator.is_loaded is False
        assert ctx.embedding_model_is_cached() is False

        # Populating the local model directory makes it cached on disk.
        model_dir = cfg.embedding.local_model_path
        model_dir.mkdir(parents=True, exist_ok=True)
        (model_dir / "config.json").write_text("{}", encoding="utf-8")
        assert ctx.embedding_model_is_cached() is True

        # Reloading to an uncached model resets cached status to False.
        uncached_cfg = cfg.model_copy(
            update={
                "embedding": EmbeddingSettings(
                    model_name="BAAI/bge-small-en-v1.5",
                    local_model_path=tmp_path / "models" / "bge-small-en-v1.5",
                    device="cpu",
                )
            }
        )
        ctx.reload_config(uncached_cfg)
        assert ctx.embedding_generator.is_loaded is False
        assert ctx.embedding_model_is_cached() is False

        # Once loaded in memory, embedding_model_is_cached() returns True even without disk files.
        class _InMemoryTransformer:
            def __init__(self, *_args: Any, **_kwargs: Any) -> None:
                pass

            def save(self, _path: str) -> None:
                pass

            def encode(self, _text: str, **_kwargs: Any) -> list[float]:
                return [0.1, 0.2]

        monkeypatch.setattr(
            "linkedin_post_studio.adapters.embedding.embedding_generator.SentenceTransformer",
            _InMemoryTransformer,
        )
        ctx.embedding_generator.embed_text("hello")
        assert ctx.embedding_generator.is_loaded is True
        assert not is_embedding_model_cached(uncached_cfg.embedding)
        assert ctx.embedding_model_is_cached() is True

        # Changing the embedding model again drops the loaded generator and returns False.
        other_uncached_cfg = uncached_cfg.model_copy(
            update={
                "embedding": EmbeddingSettings(
                    model_name="intfloat/e5-small-v2",
                    local_model_path=tmp_path / "models" / "e5-small-v2",
                    device="cpu",
                )
            }
        )
        ctx.reload_config(other_uncached_cfg)
        assert ctx.embedding_model_is_cached() is False
    finally:
        ctx.close()


def test_csv_preview_and_delete_post_do_not_load_sentence_transformer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    st_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    class _FakeSentenceTransformer:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            st_calls.append((args, kwargs))

        def save(self, path: str) -> None:
            (Path(path) / "config.json").write_text("{}", encoding="utf-8")

        def encode(self, _text: str, **_kwargs: Any) -> list[float]:
            return [0.1, 0.2]

    monkeypatch.setattr(
        "linkedin_post_studio.adapters.embedding.embedding_generator.SentenceTransformer",
        _FakeSentenceTransformer,
    )

    cfg = _make_config(tmp_path, "lazy_emb", page_size=15)
    ctx = AppContext(config=cfg, offline=True)
    try:
        raw_csv = (
            "Date,ShareLink,ShareCommentary\n"
            "2026-03-15 10:00:00,https://www.linkedin.com/feed/update/urn%3Ali%3Ashare%3A7523857626154266624,Hello\n"
        )
        prepared = ctx.csv_importer.prepare_text(raw_csv)
        assert len(prepared.posts) == 1
        assert st_calls == []

        ctx.post_store_manager.delete_post(uuid4())
        assert st_calls == []

        # Saving a post loads SentenceTransformer on demand and persists the post.
        post = prepared.posts[0]
        ctx.post_store_manager.save_post(post)
        assert len(st_calls) == 1
        assert ctx.embedding_generator.is_loaded is True
        saved = ctx.post_storage.get(post.id)
        assert isinstance(saved, Post)
        assert saved.id == post.id
    finally:
        ctx.close()


def test_reload_config_invalidates_trend_research_service_only_for_researcher_or_trends(
    tmp_path: Path,
) -> None:
    cfg = _make_config(tmp_path, "app", page_size=15)
    ctx = AppContext(config=cfg, offline=True)
    try:
        draft_service = ctx.draft_service
        trend_service = ctx.trend_research_service

        # Unrelated section change preserves cached trend_research_service.
        drafting_cfg = cfg.model_copy(
            update={
                "drafting": cfg.drafting.model_copy(update={"voice_examples_count": 7})
            }
        )
        ctx.reload_config(drafting_cfg)
        assert ctx.__dict__["trend_research_service"] is trend_service

        # Changing researcher_llm invalidates trend_research_service without touching draft_service.
        researcher_cfg = drafting_cfg.model_copy(
            update={
                "researcher_llm": drafting_cfg.researcher_llm.model_copy(
                    update={"temperature": 0.7}
                )
            }
        )
        ctx.reload_config(researcher_cfg)
        assert "trend_research_service" not in ctx.__dict__
        assert ctx.__dict__["draft_service"] is draft_service

        rebuilt_service = ctx.trend_research_service
        assert rebuilt_service is not trend_service

        # Changing trends invalidates trend_research_service without touching draft_service.
        trends_cfg = researcher_cfg.model_copy(
            update={
                "trends": researcher_cfg.trends.model_copy(update={"max_results": 3})
            }
        )
        ctx.reload_config(trends_cfg)
        assert "trend_research_service" not in ctx.__dict__
        assert ctx.__dict__["draft_service"] is draft_service
    finally:
        ctx.close()


def test_posts_changed_listeners_notify_unsubscribe_and_isolate_errors(
    tmp_path: Path,
) -> None:
    cfg = _make_config(tmp_path, "app", page_size=15)
    ctx = AppContext(config=cfg, offline=True)
    calls: list[str] = []

    def _failing() -> None:
        raise RuntimeError("boom")

    try:
        unsub_ok = ctx.subscribe_posts_changed(lambda: calls.append("ok"))
        unsub_fail = ctx.subscribe_posts_changed(_failing)

        ctx.notify_posts_changed()
        assert calls == ["ok"]

        # Unsubscribe is idempotent and stops further notifications.
        unsub_ok()
        unsub_ok()
        unsub_fail()
        ctx.notify_posts_changed()
        assert calls == ["ok"]
    finally:
        ctx.close()
