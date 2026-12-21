from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import NoReturn

import click
from click.exceptions import Exit
from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from linkedin_post_studio.app_context import AppContext, build_app_context
from linkedin_post_studio.config import APP_NAME, ConfigurationError
from linkedin_post_studio.domain.drafting import DraftGenerationError, DraftRequest
from linkedin_post_studio.domain.insights import (
    DEFAULT_MIN_CLUSTER_SIZE,
    DEFAULT_SIMILARITY_THRESHOLD,
    ClusterMode,
    ClusterQuery,
)
from linkedin_post_studio.domain.post_helpers import post_from_draft
from linkedin_post_studio.domain.query import (
    ClusterSortField,
    MultiValueFilter,
    SortDirection,
)
from linkedin_post_studio.domain.storage import PostGetQuery
from linkedin_post_studio.domain.trends import TrendResearchError
from linkedin_post_studio.ui.cli.formatting import (
    render_config,
    render_dry_run_draft,
    render_import_errors,
    render_import_summary,
    render_post_panel,
    render_topic_clusters,
    render_trend_keywords,
    render_trend_result,
    render_trend_warnings,
)
from linkedin_post_studio.use_case.trends.keyword_extractor import (
    build_search_query,
    extract_trend_keywords,
    needs_keyword_extraction,
)

console = Console()


def _exit_with_error(
    prefix: str, message: str, exc: Exception, *, hint: str | None = None
) -> NoReturn:
    error_line = Text(prefix, style="bold red")
    error_line.append(message)
    console.print(error_line)
    if hint:
        console.print(Text(f"Hint: {hint}", style="dim"))
    raise Exit(code=1) from exc


_CONFIG_ERROR_PREFIX = "Configuration error: "


@contextmanager
def _app_context(*, offline: bool = False) -> Iterator[AppContext]:
    try:
        ctx = build_app_context(offline=offline)
    except ConfigurationError as exc:
        _exit_with_error(_CONFIG_ERROR_PREFIX, str(exc), exc, hint=exc.hint)

    try:
        yield ctx
    finally:
        ctx.close()


def _resolve_trend_query(raw_text: str, app: AppContext) -> str:
    if not needs_keyword_extraction(raw_text):
        return raw_text.strip()
    keywords = extract_trend_keywords(raw_text, app.embedding_generator)
    return build_search_query(keywords) or raw_text.strip()


@click.group()
@click.version_option(package_name=APP_NAME, prog_name="lips")
@click.pass_context
def cli(ctx: click.Context) -> None:
    """Import LinkedIn shares and turn ideas into new posts."""


@cli.command("show-config")
def show_config() -> None:
    """Show content of AppConfig."""
    with _app_context() as app:
        render_config(console, app.config)


@cli.command("draft")
@click.argument(
    "idea",
    type=str,
    required=True,
    help="The user's prompt.",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Only drafts the content of the post, without saving to storage.",
)
@click.option(
    "--offline",
    is_flag=True,
    help="No LLM is used. The draft is simply the prompt that would be sent to an LLM.",
)
@click.option(
    "--trends",
    is_flag=True,
    help="Research recent trends for the idea and include them as drafting context.",
)
def draft(idea: str, dry_run: bool, offline: bool, trends: bool) -> None:
    """Generate a post from the given idea and store it in the database."""
    with _app_context(offline=offline) as app:
        try:
            trend_result = None
            if trends:
                # Resolve researcher service before extracting keywords so config errors fail fast without loading embeddings.
                with console.status("[bold green]Researching trends...[/bold green]"):
                    trend_service = app.trend_research_service
                    trend_query = _resolve_trend_query(idea, app)
                    trend_result = trend_service.research(trend_query)
                render_trend_keywords(console, trend_result.query)
                render_trend_warnings(console, trend_result.warnings)
                if trend_result.items:
                    console.print(
                        Text(
                            f"Found {len(trend_result.items)} trend(s) for context.",
                            style="dim green",
                        )
                    )
                else:
                    console.print(
                        Text(
                            "No trends found; continuing without trend context.",
                            style="yellow",
                        )
                    )

            draft_context = app.draft_context_service.create_context(idea=idea)
            if trend_result is not None:
                draft_context.trend_items = trend_result.items
            draft_request = DraftRequest(idea=idea, context=draft_context)

            draft_post = app.draft_service.compose(draft_request)

            if dry_run:
                render_dry_run_draft(console, draft_post.generated_content)
            else:
                post = post_from_draft(draft_post)
                app.post_store_manager.save_post(post)
                render_post_panel(console, post, title="Generated Post")
        except ConfigurationError as exc:
            _exit_with_error(_CONFIG_ERROR_PREFIX, str(exc), exc, hint=exc.hint)
        except TrendResearchError as exc:
            _exit_with_error("Trend research failed: ", exc.message or str(exc), exc)
        except DraftGenerationError as exc:
            _exit_with_error("Draft generation failed: ", exc.message or str(exc), exc)


@cli.command("research")
@click.argument("query", type=str, required=True)
@click.option(
    "--source",
    multiple=True,
    type=str,
    help="Filter to specific configured source name(s).",
)
@click.option(
    "--max-results",
    type=click.IntRange(min=1, max=10),
    default=None,
    help="Maximum number of trend items to propose.",
)
@click.option(
    "--recency-days",
    type=click.IntRange(min=0, max=365),
    default=None,
    help="Lookback window in days (0 for any time).",
)
@click.option(
    "--offline",
    is_flag=True,
    help="Preview research without network or LLM calls.",
)
def research(
    query: str,
    source: tuple[str, ...],
    max_results: int | None,
    recency_days: int | None,
    offline: bool,
) -> None:
    """Research recent trends for a topic across configured web sources."""
    with _app_context(offline=offline) as app:
        try:
            with console.status("[bold green]Researching trends...[/bold green]"):
                trend_service = app.trend_research_service
                resolved_query = _resolve_trend_query(query, app)
                result = trend_service.research(
                    resolved_query,
                    source_names=source or None,
                    max_results=max_results,
                    recency_days=recency_days,
                )
            render_trend_result(console, result)
        except ConfigurationError as exc:
            _exit_with_error(_CONFIG_ERROR_PREFIX, str(exc), exc, hint=exc.hint)
        except TrendResearchError as exc:
            _exit_with_error("Trend research failed: ", exc.message or str(exc), exc)


@cli.command("import-csv")
@click.argument(
    "csv_path",
    type=click.Path(exists=True, readable=True, path_type=Path),
)
@click.option(
    "--commit",
    is_flag=True,
    help="Save parsed posts to storage, ignoring row errors.",
)
@click.option(
    "--verbose",
    "-v",
    is_flag=True,
    help="Display details of parsing and mapping errors if any occur.",
)
def import_csv(csv_path: Path, commit: bool, verbose: bool) -> None:
    """Import posts from a LinkedIn Shares CSV export."""
    with _app_context() as app:
        with console.status("[bold green]Parsing and validating CSV...[/bold green]"):
            result = app.csv_importer.prepare(csv_path)

        render_import_summary(console, result)

        if verbose:
            render_import_errors(console, result)

        if commit:
            with console.status(
                "[bold green]Committing posts to persistence...[/bold green]"
            ):
                commit_result = app.csv_importer.commit(result)

            console.print(
                Panel(
                    f"[bold green]Successfully committed {commit_result.committed_count} posts.[/bold green]",
                    title="Success",
                    border_style="green",
                )
            )
        else:
            console.print(
                "[bold dim]Use --commit flag to import posts to storage.[/bold dim]\n"
            )


@cli.command("list-posts")
@click.option(
    "--limit",
    "-n",
    type=click.IntRange(min=1),
    default=10,
    show_default=True,
    help="Max posts to show.",
)
@click.option(
    "--hashtag",
    "-t",
    multiple=True,
    help="Filter posts by hashtag (repeatable, matches any).",
)
@click.option(
    "--sort",
    type=click.Choice(["desc", "asc"], case_sensitive=False),
    default="desc",
    show_default=True,
    help="Sort posts by created_at descending or ascending.",
)
@click.option(
    "--interactive/--no-interactive",
    "-i/-I",
    default=True,
    help="Show posts interactively.",
)
def list_posts(
    limit: int,
    hashtag: tuple[str, ...],
    sort: str,
    interactive: bool,
) -> None:
    """List posts from persistence with optional hashtag filtering and interactive viewing."""
    with _app_context() as app:
        posts = app.post_storage.get_all(
            PostGetQuery(
                hashtags=MultiValueFilter(values=list(hashtag)),
                sort_direction=SortDirection(sort.lower()),
                limit=limit,
            )
        )

        if not posts:
            console.print("[yellow]No posts found in persistence.[/yellow]")
            return

        console.print(
            f"[bold cyan]Found {len(posts)} posts in persistence.[/bold cyan]\n"
        )

        if not interactive:
            for post in posts:
                render_post_panel(console, post)
            return

        console.print(
            "[yellow]Controls: Press [bold]ENTER[/bold] for next post, "
            "[bold]a[/bold] to show all remaining, or [bold]q[/bold] to quit.[/yellow]\n"
        )

        show_all = False
        for i, post in enumerate(posts, 1):
            render_post_panel(console, post, title=f"Post {i} of {len(posts)}")
            if show_all:
                continue

            char = click.getchar().lower()
            if char == "q":
                console.print("[yellow]Exited viewer.[/yellow]")
                break
            if char == "a":
                show_all = True


@cli.command("insights")
@click.option(
    "--mode",
    "-m",
    type=click.Choice(["hashtag", "semantic"], case_sensitive=False),
    default="hashtag",
    show_default=True,
    help="Cluster posts by hashtags or local semantic embeddings.",
)
@click.option(
    "--sort",
    type=click.Choice(["desc", "asc"], case_sensitive=False),
    default="desc",
    show_default=True,
    help="Sort clusters by post count descending or ascending.",
)
@click.option(
    "--limit",
    "-n",
    type=click.IntRange(min=1),
    default=20,
    show_default=True,
    help="Max clusters per page.",
)
@click.option(
    "--page",
    "-p",
    type=click.IntRange(min=1),
    default=1,
    show_default=True,
    help="Page number.",
)
@click.option(
    "--threshold",
    type=click.FloatRange(min=0.0, max=1.0),
    default=DEFAULT_SIMILARITY_THRESHOLD,
    show_default=True,
    help="Centered cosine similarity threshold for semantic clustering.",
)
@click.option(
    "--min-size",
    type=click.IntRange(min=2),
    default=DEFAULT_MIN_CLUSTER_SIZE,
    show_default=True,
    help="Minimum posts per semantic cluster.",
)
def insights(
    mode: str,
    sort: str,
    limit: int,
    page: int,
    threshold: float,
    min_size: int,
) -> None:
    """Show post counts grouped by hashtag or local semantic topic clusters."""
    cluster_mode = ClusterMode(mode.lower())
    with _app_context() as app:
        if cluster_mode == ClusterMode.SEMANTIC:
            stale = app.insights_service.count_stale_embeddings()
            if stale > 0:
                console.print(f"[dim]Updating embeddings for {stale} post(s)...[/dim]")
                app.post_store_manager.reembed_stale_posts(
                    app.config.embedding.model_name
                )
        clusters = app.insights_service.get_clusters(
            ClusterQuery(
                mode=cluster_mode,
                sort_by=ClusterSortField.COUNT,
                sort_direction=SortDirection(sort.lower()),
                limit=limit,
                page=page,
                similarity_threshold=threshold,
                min_cluster_size=min_size,
            )
        )
        render_topic_clusters(console, clusters, mode=cluster_mode)


if __name__ == "__main__":
    cli()
