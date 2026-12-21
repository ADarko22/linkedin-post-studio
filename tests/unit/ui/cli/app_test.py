from __future__ import annotations

from collections.abc import Sequence
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner
from pydantic import SecretStr

from linkedin_post_studio.app_context import AppContext
from linkedin_post_studio.config import (
    AppConfig,
    ConfigurationError,
    EmbeddingSettings,
    PersistenceSettings,
    ResearcherLlmSettings,
    TrendsSettings,
)
from linkedin_post_studio.domain.drafting import (
    Draft,
    DraftContext,
    DraftGenerationError,
)
from linkedin_post_studio.domain.embedding import TextEmbedding
from linkedin_post_studio.domain.insights import TopicCluster
from linkedin_post_studio.domain.query import ClusterSortField, SortDirection
from linkedin_post_studio.domain.trends import (
    TrendItem,
    TrendResearchError,
    TrendResearchResult,
    TrendSource,
)
from linkedin_post_studio.ui.cli import app as cli_app


def test_cli_insights_passes_filters_sort_and_pagination(monkeypatch) -> None:
    from linkedin_post_studio.domain.insights import ClusterMode

    mock_insights = MagicMock()
    mock_insights.count_stale_embeddings.return_value = 2
    mock_insights.get_clusters.return_value = [
        TopicCluster(key="python", label="#python", count=5),
    ]
    mock_manager = MagicMock()
    mock_config = SimpleNamespace(
        embedding=SimpleNamespace(model_name="BAAI/bge-base-en-v1.5")
    )

    @contextmanager
    def fake_ctx(*, offline: bool = False):
        yield SimpleNamespace(
            insights_service=mock_insights,
            post_store_manager=mock_manager,
            config=mock_config,
        )

    monkeypatch.setattr(cli_app, "_app_context", fake_ctx)

    runner = CliRunner()
    result = runner.invoke(
        cli_app.cli,
        [
            "insights",
            "--mode",
            "semantic",
            "--threshold",
            "0.30",
            "--min-size",
            "3",
            "--sort",
            "asc",
            "--limit",
            "10",
            "--page",
            "2",
        ],
    )

    assert result.exit_code == 0
    assert "#python" in result.output
    mock_manager.reembed_stale_posts.assert_called_once_with("BAAI/bge-base-en-v1.5")
    query = mock_insights.get_clusters.call_args.args[0]
    assert query.mode == ClusterMode.SEMANTIC
    assert query.similarity_threshold == 0.30
    assert query.min_cluster_size == 3
    assert query.sort_by == ClusterSortField.COUNT
    assert query.sort_direction == SortDirection.ASC
    assert query.limit == 10
    assert query.page == 2


def test_cli_list_posts_passes_hashtag_and_sort(monkeypatch, post_factory) -> None:
    mock_storage = MagicMock()
    mock_storage.get_all.return_value = [post_factory(body="Hello #ai")]

    @contextmanager
    def fake_ctx(*, offline: bool = False):
        yield SimpleNamespace(post_storage=mock_storage)

    monkeypatch.setattr(cli_app, "_app_context", fake_ctx)

    runner = CliRunner()
    result = runner.invoke(
        cli_app.cli,
        ["list-posts", "-t", "ai", "--sort", "asc", "-n", "5", "-I"],
    )

    assert result.exit_code == 0
    query = mock_storage.get_all.call_args.args[0]
    assert query.hashtags.values == ["ai"]
    assert query.sort_direction == SortDirection.ASC
    assert query.limit == 5


def test_cli_list_posts_and_insights_reject_non_positive_pagination() -> None:
    runner = CliRunner()
    res_list = runner.invoke(
        cli_app.cli, ["list-posts", "--limit", "0", "--no-interactive"]
    )
    assert res_list.exit_code != 0

    res_insights_limit = runner.invoke(cli_app.cli, ["insights", "--limit", "0"])
    assert res_insights_limit.exit_code != 0

    res_insights_page = runner.invoke(cli_app.cli, ["insights", "--page", "0"])
    assert res_insights_page.exit_code != 0

    for args in (
        ["research", "ai", "--max-results", "0"],
        ["research", "ai", "--max-results", "11"],
        ["research", "ai", "--recency-days", "-1"],
        ["research", "ai", "--recency-days", "366"],
    ):
        assert runner.invoke(cli_app.cli, args).exit_code != 0


def test_cli_research_offline_renders_preview_without_network_or_llm(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    cfg = AppConfig(
        storage=PersistenceSettings(db_path=tmp_path / "archive.db"),
        embedding=EmbeddingSettings(local_model_path=tmp_path / "models"),
        researcher_llm=ResearcherLlmSettings(api_key=SecretStr("")),
        trends=TrendsSettings(
            sources=[TrendSource(name="TechCrunch", target="techcrunch.com")]
        ),
    )
    seen_offline: list[bool] = []

    @contextmanager
    def fake_ctx(*, offline: bool = False):
        seen_offline.append(offline)
        ctx = AppContext(config=cfg, offline=offline)
        try:
            yield ctx
        finally:
            ctx.close()

    monkeypatch.setattr(cli_app, "_app_context", fake_ctx)

    runner = CliRunner()
    result = runner.invoke(cli_app.cli, ["research", "AI coding agents", "--offline"])

    assert result.exit_code == 0
    assert seen_offline == [True]
    assert "Offline preview" in result.output
    assert "AI coding agents" in result.output
    assert "TechCrunch" in result.output


@pytest.mark.parametrize(
    ("error", "expected_snippets"),
    [
        (
            TrendResearchError("Unknown trend source(s): Foo."),
            ("Unknown trend source(s): Foo.",),
        ),
        (
            ConfigurationError(
                "Missing [researcher_llm] API key.",
                hint="Set RESEARCHER_LLM__API_KEY or [researcher_llm].api_key.",
            ),
            (
                "Missing [researcher_llm] API key.",
                "RESEARCHER_LLM__API_KEY",
                "[researcher_llm].api_key",
            ),
        ),
    ],
)
def test_cli_research_translates_errors_to_exit_code_one(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    expected_snippets: tuple[str, ...],
) -> None:
    mock_service = MagicMock()
    mock_service.research.side_effect = error

    @contextmanager
    def fake_ctx(*, offline: bool = False):
        yield SimpleNamespace(trend_research_service=mock_service)

    monkeypatch.setattr(cli_app, "_app_context", fake_ctx)

    runner = CliRunner()
    result = runner.invoke(cli_app.cli, ["research", "AI coding agents"])

    assert result.exit_code == 1
    assert "Traceback" not in result.output
    for snippet in expected_snippets:
        assert snippet in result.output


def test_cli_draft_without_trends_skips_trend_research(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_context_service = MagicMock()
    mock_context_service.create_context.return_value = DraftContext()
    mock_draft_service = MagicMock()
    mock_draft_service.compose.return_value = Draft(
        idea="AI coding agents",
        generated_content="Generated draft",
    )

    @contextmanager
    def fake_ctx(*, offline: bool = False):
        yield SimpleNamespace(
            draft_context_service=mock_context_service,
            draft_service=mock_draft_service,
        )

    monkeypatch.setattr(cli_app, "_app_context", fake_ctx)

    runner = CliRunner()
    result = runner.invoke(cli_app.cli, ["draft", "AI coding agents", "--dry-run"])

    assert result.exit_code == 0
    request = mock_draft_service.compose.call_args.args[0]
    assert request.context.trend_items == []


def test_cli_draft_with_trends_researches_before_context_and_attaches_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call_order: list[str] = []
    trend_item = TrendItem(
        title="Agents in 2026",
        url="https://techcrunch.com/agents",
        summary="Key agent developments.",
        source_name="TechCrunch",
    )
    trend_result = TrendResearchResult(
        query="AI coding agents",
        items=[trend_item],
        warnings=["Partial source timeout."],
    )

    def fake_research(query: str) -> TrendResearchResult:
        call_order.append("research")
        return trend_result

    def fake_create_context(*, idea: str) -> DraftContext:
        call_order.append("create_context")
        return DraftContext()

    mock_trends = MagicMock()
    mock_trends.research.side_effect = fake_research
    mock_context_service = MagicMock()
    mock_context_service.create_context.side_effect = fake_create_context
    mock_draft_service = MagicMock()
    mock_draft_service.compose.return_value = Draft(
        idea="AI coding agents",
        generated_content="Generated draft",
    )

    @contextmanager
    def fake_ctx(*, offline: bool = False):
        yield SimpleNamespace(
            trend_research_service=mock_trends,
            draft_context_service=mock_context_service,
            draft_service=mock_draft_service,
        )

    monkeypatch.setattr(cli_app, "_app_context", fake_ctx)

    runner = CliRunner()
    result = runner.invoke(
        cli_app.cli, ["draft", "AI coding agents", "--trends", "--dry-run"]
    )

    assert result.exit_code == 0
    assert call_order == ["research", "create_context"]
    mock_trends.research.assert_called_once_with("AI coding agents")
    mock_context_service.create_context.assert_called_once_with(idea="AI coding agents")
    assert "Partial source timeout." in result.output
    request = mock_draft_service.compose.call_args.args[0]
    assert request.context.trend_items == [trend_item]
    assert "Generated draft" in result.output


@pytest.mark.parametrize(
    ("error", "expected_snippets"),
    [
        (
            TrendResearchError("Search provider failed."),
            ("Search provider failed.",),
        ),
        (
            ConfigurationError(
                "Missing [researcher_llm] API key.",
                hint="Set RESEARCHER_LLM__API_KEY.",
            ),
            ("Missing [researcher_llm] API key.", "RESEARCHER_LLM__API_KEY"),
        ),
    ],
)
def test_cli_draft_with_trends_fails_fast_on_research_errors(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    expected_snippets: tuple[str, ...],
) -> None:
    mock_trends = MagicMock()
    mock_trends.research.side_effect = error
    mock_context_service = MagicMock()
    mock_draft_service = MagicMock()

    @contextmanager
    def fake_ctx(*, offline: bool = False):
        yield SimpleNamespace(
            trend_research_service=mock_trends,
            draft_context_service=mock_context_service,
            draft_service=mock_draft_service,
        )

    monkeypatch.setattr(cli_app, "_app_context", fake_ctx)

    runner = CliRunner()
    result = runner.invoke(cli_app.cli, ["draft", "AI coding agents", "--trends"])

    assert result.exit_code == 1
    assert "Traceback" not in result.output
    for snippet in expected_snippets:
        assert snippet in result.output
    mock_context_service.create_context.assert_not_called()
    mock_draft_service.compose.assert_not_called()


def test_cli_draft_with_trends_completes_when_no_items_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_trends = MagicMock()
    mock_trends.research.return_value = TrendResearchResult(
        query="AI coding agents",
        items=[],
    )
    mock_context_service = MagicMock()
    mock_context_service.create_context.return_value = DraftContext()
    mock_draft_service = MagicMock()
    mock_draft_service.compose.return_value = Draft(
        idea="AI coding agents",
        generated_content="Generated draft",
    )

    @contextmanager
    def fake_ctx(*, offline: bool = False):
        yield SimpleNamespace(
            trend_research_service=mock_trends,
            draft_context_service=mock_context_service,
            draft_service=mock_draft_service,
        )

    monkeypatch.setattr(cli_app, "_app_context", fake_ctx)

    runner = CliRunner()
    result = runner.invoke(
        cli_app.cli, ["draft", "AI coding agents", "--trends", "--dry-run"]
    )

    assert result.exit_code == 0
    mock_trends.research.assert_called_once_with("AI coding agents")
    request = mock_draft_service.compose.call_args.args[0]
    assert request.context.trend_items == []
    assert "Generated draft" in result.output


class _FakeKeywordEmbeddingGenerator:
    def __init__(self, phrase_vectors: dict[str, list[float]]) -> None:
        self._phrase_vectors = {k.lower(): v for k, v in phrase_vectors.items()}

    def embed_texts(self, texts: Sequence[str]) -> list[TextEmbedding]:
        embeddings: list[TextEmbedding] = []
        for text in texts:
            normalized = text.strip().lower()
            if normalized in self._phrase_vectors:
                vector = self._phrase_vectors[normalized]
            elif len(normalized.split()) > 2:
                vector = [1.0, 0.0]
            else:
                vector = [0.0, 1.0]
            embeddings.append(
                TextEmbedding(
                    vector=vector,
                    embedding_model="fake",
                    dimensions=len(vector),
                )
            )
        return embeddings


_LONG_MULTI_SENTENCE_IDEA = (
    "Teams shipping coding agents in production face prompt drift quickly.\n"
    "Adding automated evals and rag benchmarks keeps reliability high."
)
_KEYWORD_VECTORS = {
    "coding agents": [1.0, 0.0],
    "prompt drift": [0.95, 0.31],
    "evals": [0.85, 0.53],
    "rag": [0.75, 0.66],
}
_EXPECTED_COMBINED_QUERY = "coding agents OR prompt drift OR evals OR rag"


def test_cli_draft_with_trends_extracts_keywords_from_long_idea_and_prints_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_trends = MagicMock()
    mock_trends.research.side_effect = lambda query: TrendResearchResult(
        query=query,
        items=[
            TrendItem(
                title="Production Agent Evals",
                url="https://techcrunch.com/agent-evals",
                summary="How teams detect prompt drift.",
                source_name="TechCrunch",
            )
        ],
    )
    mock_context_service = MagicMock()
    mock_context_service.create_context.return_value = DraftContext()
    mock_draft_service = MagicMock()
    mock_draft_service.compose.return_value = Draft(
        idea=_LONG_MULTI_SENTENCE_IDEA,
        generated_content="Generated draft",
    )

    @contextmanager
    def fake_ctx(*, offline: bool = False):
        yield SimpleNamespace(
            embedding_generator=_FakeKeywordEmbeddingGenerator(_KEYWORD_VECTORS),
            trend_research_service=mock_trends,
            draft_context_service=mock_context_service,
            draft_service=mock_draft_service,
        )

    monkeypatch.setattr(cli_app, "_app_context", fake_ctx)

    runner = CliRunner()
    result = runner.invoke(
        cli_app.cli,
        ["draft", _LONG_MULTI_SENTENCE_IDEA, "--trends", "--dry-run"],
    )

    assert result.exit_code == 0
    mock_trends.research.assert_called_once_with(_EXPECTED_COMBINED_QUERY)
    mock_context_service.create_context.assert_called_once_with(
        idea=_LONG_MULTI_SENTENCE_IDEA
    )
    assert "Trend keywords:" in result.output
    for keyword in ("coding agents", "prompt drift", "evals", "rag"):
        assert keyword in result.output


def test_cli_research_extracts_keywords_from_long_idea_and_displays_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_trends = MagicMock()
    mock_trends.research.side_effect = lambda query, **kwargs: TrendResearchResult(
        query=query,
        items=[
            TrendItem(
                title="Production Agent Evals",
                url="https://techcrunch.com/agent-evals",
                summary="How teams detect prompt drift.",
                source_name="TechCrunch",
            )
        ],
    )

    @contextmanager
    def fake_ctx(*, offline: bool = False):
        yield SimpleNamespace(
            embedding_generator=_FakeKeywordEmbeddingGenerator(_KEYWORD_VECTORS),
            trend_research_service=mock_trends,
        )

    monkeypatch.setattr(cli_app, "_app_context", fake_ctx)

    runner = CliRunner()
    result = runner.invoke(cli_app.cli, ["research", _LONG_MULTI_SENTENCE_IDEA])

    assert result.exit_code == 0
    mock_trends.research.assert_called_once_with(
        _EXPECTED_COMBINED_QUERY,
        source_names=None,
        max_results=None,
        recency_days=None,
    )
    assert "Trend keywords:" in result.output
    assert _EXPECTED_COMBINED_QUERY in result.output


def test_cli_draft_renders_draft_generation_error_with_brackets_literally(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_context_service = MagicMock()
    mock_context_service.create_context.return_value = DraftContext()
    mock_draft_service = MagicMock()
    mock_draft_service.compose.side_effect = DraftGenerationError(
        "Rate limit exceeded for [writer_llm] model."
    )

    @contextmanager
    def fake_ctx(*, offline: bool = False):
        yield SimpleNamespace(
            draft_context_service=mock_context_service,
            draft_service=mock_draft_service,
        )

    monkeypatch.setattr(cli_app, "_app_context", fake_ctx)

    runner = CliRunner()
    result = runner.invoke(cli_app.cli, ["draft", "AI coding agents", "--dry-run"])

    assert result.exit_code == 1
    assert "Traceback" not in result.output
    assert "Draft generation failed:" in result.output
    assert "Rate limit exceeded for [writer_llm] model." in result.output
