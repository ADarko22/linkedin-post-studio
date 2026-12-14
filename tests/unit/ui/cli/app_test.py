from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner
from pydantic import SecretStr

from linkedin_idea_to_post.app_context import AppContext
from linkedin_idea_to_post.config import (
    AppConfig,
    ConfigurationError,
    EmbeddingSettings,
    PersistenceSettings,
    ResearcherLlmSettings,
    TrendsSettings,
)
from linkedin_idea_to_post.domain.insights import TopicCluster
from linkedin_idea_to_post.domain.query import ClusterSortField, SortDirection
from linkedin_idea_to_post.domain.trends import TrendResearchError, TrendSource
from linkedin_idea_to_post.ui.cli import app as cli_app


def test_cli_insights_passes_filters_sort_and_pagination(monkeypatch) -> None:
    mock_storage = MagicMock()
    mock_storage.get_clusters.return_value = [
        TopicCluster(key="python", label="#python", count=5),
    ]

    @contextmanager
    def fake_ctx(*, offline: bool = False):
        yield SimpleNamespace(post_storage=mock_storage)

    monkeypatch.setattr(cli_app, "_app_context", fake_ctx)

    runner = CliRunner()
    result = runner.invoke(
        cli_app.cli,
        ["insights", "--sort", "asc", "--limit", "10", "--page", "2"],
    )

    assert result.exit_code == 0
    assert "#python" in result.output
    query = mock_storage.get_clusters.call_args.args[0]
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
        ["research", "ai", "--recency-days", "0"],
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
