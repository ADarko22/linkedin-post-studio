from io import StringIO
from pathlib import Path

from pydantic import SecretStr
from rich.console import Console

from linkedin_post_studio.config import (
    AppConfig,
    LlmSettings,
    PersistenceSettings,
    ResearcherLlmSettings,
    TrendsSettings,
)
from linkedin_post_studio.domain.insights import ClusterMode, TopicCluster
from linkedin_post_studio.domain.trends import (
    TrendEvidence,
    TrendItem,
    TrendResearchResult,
    TrendSource,
)
from linkedin_post_studio.ui.cli.formatting import (
    format_body_for_rich,
    render_config,
    render_dry_run_draft,
    render_post_panel,
    render_topic_clusters,
    render_trend_result,
)


def test_format_body_for_rich_preserves_brackets_unicode_and_links() -> None:
    body = "🚀 𝗛𝗼𝗼𝗸 [not-markup]\n\nSee https://example.com/path?a=1."
    rich_text = format_body_for_rich(body)
    assert rich_text.plain == body
    assert any(
        "link https://example.com/path?a=1" in str(span.style)
        for span in rich_text.spans
    )


def test_render_post_panel_and_dry_run_draft_handle_unicode_and_brackets(
    post_factory,
) -> None:
    post = post_factory(body="🚀 𝗛𝗼𝗼𝗸 [/red] https://example.com\n\nSecond paragraph.")
    buffer = StringIO()
    console = Console(file=buffer, force_terminal=False, width=100)

    render_post_panel(console, post, title="Post")
    render_dry_run_draft(console, post.body)

    output = buffer.getvalue()
    assert "🚀 𝗛𝗼𝗼𝗸 [/red] https://example.com" in output
    assert "Second paragraph." in output


def test_render_topic_clusters_renders_tables_and_empty_messages() -> None:
    empty_buf = StringIO()
    empty_console = Console(file=empty_buf, force_terminal=False, width=80)
    render_topic_clusters(empty_console, [])
    assert "No hashtags found" in empty_buf.getvalue()

    buf = StringIO()
    console = Console(file=buf, force_terminal=False, width=80)
    render_topic_clusters(
        console,
        [
            TopicCluster(key="ai", label="#ai", count=12),
            TopicCluster(key="python", label="#python", count=7),
        ],
    )
    output = buf.getvalue()
    assert "#ai" in output
    assert "12" in output
    assert "#python" in output
    assert "7" in output

    sem_buf = StringIO()
    sem_console = Console(file=sem_buf, force_terminal=False, width=80)
    render_topic_clusters(
        sem_console,
        [
            TopicCluster(
                key="semantic:00000001",
                label="AI Agents",
                count=5,
                mode=ClusterMode.SEMANTIC,
                score=0.84,
            )
        ],
        mode=ClusterMode.SEMANTIC,
    )
    sem_output = sem_buf.getvalue()
    assert "Semantic Topics" in sem_output
    assert "AI Agents" in sem_output
    assert "0.84" in sem_output


def test_render_config_masks_non_empty_api_key() -> None:
    raw_writer_secret = "sk-top-secret-12345"
    raw_researcher_secret = "sk-researcher-secret-67890"
    cfg = AppConfig(
        writer_llm=LlmSettings(api_key=SecretStr(raw_writer_secret)),
        researcher_llm=ResearcherLlmSettings(api_key=SecretStr(raw_researcher_secret)),
    )
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, width=120)

    render_config(console, cfg)

    output = buf.getvalue()
    assert raw_writer_secret not in output
    assert raw_researcher_secret not in output
    api_key_lines = [line for line in output.splitlines() if "api_key" in line]
    assert len(api_key_lines) == 2
    assert all("*" in line for line in api_key_lines)


def test_render_config_handles_empty_api_key_cleanly() -> None:
    cfg = AppConfig(
        writer_llm=LlmSettings(api_key=SecretStr("")),
        researcher_llm=ResearcherLlmSettings(api_key=SecretStr("")),
    )
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, width=120)

    render_config(console, cfg)

    output = buf.getvalue()
    assert "writer_llm" in output
    assert "researcher_llm" in output
    api_key_lines = [line for line in output.splitlines() if "api_key" in line]
    assert len(api_key_lines) == 2
    assert all("*" not in line and "—" in line for line in api_key_lines)


def test_render_config_preserves_brackets_in_values() -> None:
    bracketed_path = Path("/tmp/[red]workspace[/red]/archive.db")
    cfg = AppConfig(storage=PersistenceSettings(db_path=bracketed_path))
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, width=140)

    render_config(console, cfg)

    output = buf.getvalue()
    assert str(bracketed_path) in output


def test_render_config_renders_trend_sources_readably() -> None:
    cfg = AppConfig(
        trends=TrendsSettings(
            sources=[
                TrendSource(
                    name="Tech.eu",
                    target="tech.eu",
                    category="Technology",
                ),
                TrendSource(
                    name="Phys.org",
                    target="phys.org",
                    category="Science",
                    enabled=False,
                ),
                TrendSource(name="Custom Blog", target="custom.example"),
            ]
        )
    )
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, width=160)

    render_config(console, cfg)

    output = buf.getvalue()
    assert "Tech.eu [Technology] (tech.eu)" in output
    assert "Phys.org [Science] (phys.org) [disabled]" in output
    assert "Custom Blog (custom.example)" in output
    assert "[]" not in output
    assert "{'name':" not in output
    assert "TrendSource(" not in output


def test_render_trend_result_renders_items_warnings_and_empty_state() -> None:
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, width=140)
    result = TrendResearchResult(
        query="AI coding agents",
        items=[
            TrendItem(
                title="Agents in Production [v2]",
                url="https://techcrunch.com/agents",
                summary="Adoption accelerates across engineering teams.",
                source_name="TechCrunch",
                published_at="2026-04-10",
                category="Technology",
                details="Engineering orgs standardize agent sandboxes.",
                key_takeaways=["Sandboxed CI runs grew 3x"],
                linkedin_angle="Share your team's guardrail checklist.",
                evidence=[
                    TrendEvidence(
                        title="Sandboxed Agents",
                        url="https://techcrunch.com/agents",
                        source_name="TechCrunch",
                        published_at="2026-04-10",
                    )
                ],
            )
        ],
        warnings=["arXiv: could not fetch results."],
    )

    render_trend_result(console, result)

    output = buf.getvalue()
    assert "Agents in Production [v2]" in output
    assert "Technology" in output
    assert "TechCrunch" in output
    assert "Adoption accelerates across engineering teams." in output
    assert "Engineering orgs standardize agent sandboxes." in output
    assert "Sandboxed CI runs grew 3x" in output
    assert "Share your team's guardrail checklist." in output
    assert "https://techcrunch.com/agents" in output
    assert "arXiv: could not fetch results." in output

    empty_buf = StringIO()
    empty_console = Console(file=empty_buf, force_terminal=False, width=100)
    render_trend_result(
        empty_console,
        TrendResearchResult(
            query="obscure topic",
            items=[],
            warnings=["TechCrunch: could not fetch results."],
        ),
    )

    empty_output = empty_buf.getvalue()
    assert "no " in empty_output.lower()
    assert "found" in empty_output.lower()
    assert "TechCrunch: could not fetch results." in empty_output


def test_render_trend_result_displays_searched_query_and_preserves_brackets() -> None:
    query = '("coding agents" OR [red]evals[/red])'
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, width=140)
    render_trend_result(
        console,
        TrendResearchResult(
            query=query,
            items=[
                TrendItem(
                    title="Agents in Production",
                    url="https://techcrunch.com/agents",
                    summary="Adoption accelerates.",
                    source_name="TechCrunch",
                )
            ],
        ),
    )

    output = buf.getvalue()
    assert "Trend keywords:" in output
    assert query in output

    empty_buf = StringIO()
    empty_console = Console(file=empty_buf, force_terminal=False, width=140)
    render_trend_result(
        empty_console,
        TrendResearchResult(query="obscure [topic]", items=[]),
    )

    empty_output = empty_buf.getvalue()
    assert "Trend keywords:" in empty_output
    assert "obscure [topic]" in empty_output
