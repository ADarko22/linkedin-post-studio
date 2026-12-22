from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING

from linkedin_post_studio.adapters.ai_workflow.crewai_draft_writer import (
    CrewaiDraftWriter,
)
from linkedin_post_studio.adapters.ai_workflow.crewai_trend_researcher import (
    CrewaiTrendResearcher,
)
from linkedin_post_studio.adapters.ai_workflow.llm_factory import build_llm
from linkedin_post_studio.adapters.embedding.embedding_generator import (
    PyTorchEmbeddingGenerator,
    is_embedding_model_cached,
)
from linkedin_post_studio.adapters.persistence.database import (
    close_sqlite_connection,
    create_sqlite_connection,
)
from linkedin_post_studio.adapters.persistence.sqlite_post_embedding_storage import (
    SQLitePostEmbeddingStorage,
)
from linkedin_post_studio.adapters.persistence.sqlite_post_retrieval import (
    SqlitePostRetriever,
)
from linkedin_post_studio.adapters.persistence.sqlite_post_storage import (
    SqlitePostStorage,
)
from linkedin_post_studio.adapters.persistence.sqllite_unit_of_work import (
    SqliteUnitOfWork,
)
from linkedin_post_studio.adapters.web_research.google_news_rss_tool import (
    GoogleNewsRssSearchTool,
)
from linkedin_post_studio.config import AppConfig, ensure_app_dirs
from linkedin_post_studio.use_case.drafting.draft_context_service import (
    DraftContextService,
)
from linkedin_post_studio.use_case.drafting.draft_service import DraftService
from linkedin_post_studio.use_case.insights.insights_service import InsightsService
from linkedin_post_studio.use_case.linkedin_ingestion.csv_importer import CsvImporter
from linkedin_post_studio.use_case.linkedin_ingestion.csv_parser import CsvParser
from linkedin_post_studio.use_case.post_management.post_post_management_service import (
    PostStoreManagementService,
)
from linkedin_post_studio.use_case.trends.trend_research_service import (
    TrendResearchService,
)

if TYPE_CHECKING:
    import sqlite3


logger = logging.getLogger(__name__)

ConfigChangeCallback = Callable[[AppConfig, frozenset[str]], None]
PostsChangeCallback = Callable[[], None]

_DB_DEPENDENT_SERVICES: tuple[str, ...] = (
    "unit_of_work",
    "post_storage",
    "embedding_storage",
    "retriever",
    "post_store_manager",
    "csv_importer",
    "draft_context_service",
    "insights_service",
)
_EMBEDDING_DEPENDENT_SERVICES: tuple[str, ...] = (
    "embedding_generator",
    "post_store_manager",
    "csv_importer",
    "draft_context_service",
    "trend_research_service",
    "insights_service",
)


class ContextBusyError(RuntimeError):
    """Raised when configuration reload is attempted while background tasks are active."""

    def __init__(
        self,
        message: str = "Cannot apply configuration while a background task is running.",
    ) -> None:
        super().__init__(message)


def diff_config_sections(old: AppConfig, new: AppConfig) -> frozenset[str]:
    """Return the names of top-level AppConfig sections whose values differ."""
    return frozenset(
        section
        for section in AppConfig.model_fields
        if getattr(old, section) != getattr(new, section)
    )


@dataclass
class AppContext:
    """Resolved application services and adapters shared across CLI, GUI, and MCP."""

    config: AppConfig
    offline: bool = False
    _db_connection: sqlite3.Connection | None = field(default=None, repr=False)
    _active_tasks: int = field(default=0, init=False, repr=False)
    _task_lock: threading.Lock = field(
        default_factory=threading.Lock, init=False, repr=False
    )
    _config_listeners: list[ConfigChangeCallback] = field(
        default_factory=list, init=False, repr=False
    )
    _posts_listeners: list[PostsChangeCallback] = field(
        default_factory=list, init=False, repr=False
    )

    def __post_init__(self) -> None:
        ensure_app_dirs(self.config)

    @property
    def db_connection(self) -> sqlite3.Connection:
        # Note: for a long-lived server with concurrent requests (i.e. mcp) should become a per-thread connection
        if self._db_connection is None:
            self._db_connection = create_sqlite_connection(settings=self.config.storage)
        return self._db_connection

    @cached_property
    def unit_of_work(self) -> SqliteUnitOfWork:
        return SqliteUnitOfWork(db_connection=self.db_connection)

    @cached_property
    def post_storage(self) -> SqlitePostStorage:
        return SqlitePostStorage(db_connection=self.db_connection)

    @cached_property
    def embedding_storage(self) -> SQLitePostEmbeddingStorage:
        return SQLitePostEmbeddingStorage(db_connection=self.db_connection)

    @cached_property
    def retriever(self) -> SqlitePostRetriever:
        return SqlitePostRetriever(db_connection=self.db_connection)

    def embedding_model_is_cached(self) -> bool:
        generator = self.__dict__.get("embedding_generator")
        if generator is not None and generator.is_loaded:
            return True
        return is_embedding_model_cached(self.config.embedding)

    @cached_property
    def embedding_generator(self) -> PyTorchEmbeddingGenerator:
        return PyTorchEmbeddingGenerator(self.config.embedding)

    @cached_property
    def post_store_manager(self) -> PostStoreManagementService:
        return PostStoreManagementService(
            embedding_generator=self.embedding_generator,
            unit_of_work=self.unit_of_work,
            post_storage=self.post_storage,
            embedding_storage=self.embedding_storage,
        )

    @cached_property
    def draft_context_service(self) -> DraftContextService:
        return DraftContextService(
            settings=self.config.drafting,
            retriever=self.retriever,
            embedding_generator=self.embedding_generator,
        )

    @cached_property
    def draft_service(self) -> DraftService:
        llm = build_llm(llm_settings=self.config.writer_llm, offline=self.offline)
        writer = CrewaiDraftWriter(llm=llm)
        return DraftService(
            writer=writer,
        )

    @cached_property
    def trend_research_service(self) -> TrendResearchService:
        llm = build_llm(
            llm_settings=self.config.researcher_llm,
            offline=self.offline,
            env_var_hint="RESEARCHER_LLM__API_KEY",
        )
        researcher = CrewaiTrendResearcher(
            llm=llm,
            search_tool=GoogleNewsRssSearchTool(),
            offline=self.offline,
        )
        return TrendResearchService(
            researcher=researcher,
            settings=self.config.trends,
            embedding_generator=None if self.offline else self.embedding_generator,
        )

    @cached_property
    def csv_importer(self) -> CsvImporter:
        return CsvImporter(
            parser=CsvParser(),
            post_store_manager=self.post_store_manager,
        )

    @cached_property
    def insights_service(self) -> InsightsService:
        # Only use the local embedder for label reranking when already cached and online;
        # otherwise fall back cleanly to pure c-TF-IDF without triggering a model download.
        embedder = (
            self.embedding_generator
            if not self.offline and self.embedding_model_is_cached()
            else None
        )
        return InsightsService(
            post_storage=self.post_storage,
            embedding_storage=self.embedding_storage,
            embedding_model=self.config.embedding.model_name,
            embedding_generator=embedder,
        )

    @property
    def is_busy(self) -> bool:
        with self._task_lock:
            return self._active_tasks > 0

    @contextmanager
    def track_task(self) -> Iterator[None]:
        with self._task_lock:
            self._active_tasks += 1
        try:
            yield
        finally:
            with self._task_lock:
                self._active_tasks -= 1

    def subscribe_config_changed(
        self, callback: ConfigChangeCallback
    ) -> Callable[[], None]:
        """Register a listener notified after config reloads; returns an idempotent unsubscribe closure."""
        with self._task_lock:
            self._config_listeners.append(callback)
        active = True

        def unsubscribe() -> None:
            nonlocal active
            with self._task_lock:
                if not active:
                    return
                active = False
                try:
                    self._config_listeners.remove(callback)
                except ValueError:
                    pass

        return unsubscribe

    def subscribe_posts_changed(
        self, callback: PostsChangeCallback
    ) -> Callable[[], None]:
        """Register a listener notified when stored posts change; returns an idempotent unsubscribe closure."""
        with self._task_lock:
            self._posts_listeners.append(callback)
        active = True

        def unsubscribe() -> None:
            nonlocal active
            with self._task_lock:
                if not active:
                    return
                active = False
                try:
                    self._posts_listeners.remove(callback)
                except ValueError:
                    pass

        return unsubscribe

    def notify_posts_changed(self) -> None:
        """Notify all registered listeners that stored posts were created, updated, or deleted."""
        with self._task_lock:
            listeners = list(self._posts_listeners)
        for listener in listeners:
            try:
                listener()
            except Exception:
                logger.exception("Posts change listener %r failed", listener)

    def _close_db_connection(self) -> None:
        if self._db_connection is not None:
            try:
                close_sqlite_connection(self._db_connection)
            finally:
                self._db_connection = None

    def _invalidate_cached_services(self, names: Iterable[str] | None = None) -> None:
        if names is not None:
            for name in names:
                self.__dict__.pop(name, None)
            return
        for cls in type(self).__mro__:
            for attr, descriptor in cls.__dict__.items():
                if isinstance(descriptor, cached_property):
                    self.__dict__.pop(attr, None)

    def close(self) -> None:
        with self._task_lock:
            try:
                self._close_db_connection()
            finally:
                self._invalidate_cached_services()

    def reload_config(self, new_config: AppConfig) -> frozenset[str]:
        with self._task_lock:
            db_path_changed = self.config.storage.db_path != new_config.storage.db_path
            # Only closing the live SQLite connection is unsafe during an active background task.
            if self._active_tasks > 0 and db_path_changed:
                raise ContextBusyError()

            changed = diff_config_sections(self.config, new_config)
            ensure_app_dirs(new_config)

            to_invalidate: set[str] = set()
            if db_path_changed:
                self._close_db_connection()
                to_invalidate.update(_DB_DEPENDENT_SERVICES)
            if "embedding" in changed:
                to_invalidate.update(_EMBEDDING_DEPENDENT_SERVICES)
            if "drafting" in changed:
                to_invalidate.add("draft_context_service")
            if "writer_llm" in changed:
                to_invalidate.add("draft_service")
            if "researcher_llm" in changed or "trends" in changed:
                to_invalidate.add("trend_research_service")

            self._invalidate_cached_services(to_invalidate)
            self.config = new_config
            listeners = list(self._config_listeners) if changed else []

        # Notify outside _task_lock so listeners can safely inspect context state.
        for listener in listeners:
            try:
                listener(new_config, changed)
            except Exception:
                logger.exception("Config change listener %r failed", listener)

        return changed


def build_app_context(*, offline: bool = False) -> AppContext:
    """Load configuration and construct the application context."""
    config = AppConfig()
    return AppContext(config=config, offline=offline)
