from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import SecretStr
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from linkedin_post_studio.config import AppConfig
from linkedin_post_studio.domain.insights import ClusterMode, TopicCluster
from linkedin_post_studio.domain.post import Post
from linkedin_post_studio.domain.post_helpers import split_body_urls
from linkedin_post_studio.domain.trends import (
    TrendItem,
    TrendResearchResult,
    TrendSource,
)


def format_body_for_rich(body: str, *, base_style: str = "") -> Text:
    text = Text()
    for is_url, segment in split_body_urls(body):
        if is_url:
            link_style = f"underline cyan link {segment}"
            if base_style:
                link_style = f"{base_style} {link_style}"
            text.append(segment, style=link_style)
        else:
            text.append(segment, style=base_style)
    return text


def _build_errors_table(
    title: str,
    border_style: str,
    rows: list[tuple[str, str, str, str]],
) -> Table:
    table = Table(
        title=f"[{border_style}]{title}[/{border_style}]",
        show_header=True,
        header_style=border_style,
    )
    table.add_column("Row", style="cyan", width=8, justify="right")
    table.add_column("Field", style="yellow", width=15)
    table.add_column("Error Code", style="magenta", width=22)
    table.add_column("Message", style="white")

    for row in rows:
        table.add_row(*row)
    return table


def _format_trend_source(source: TrendSource) -> str:
    cat = source.category.strip()
    category = f" [{cat}]" if cat else ""
    status = " [disabled]" if not source.enabled else ""
    return f"{source.name}{category} ({source.target}){status}"


def _format_config_value(value: Any) -> str:
    if isinstance(value, SecretStr):
        return "********" if value.get_secret_value().strip() else "—"
    if isinstance(value, list):
        if not value:
            return "—"
        if all(isinstance(item, TrendSource) for item in value):
            return ", ".join(_format_trend_source(item) for item in value)
    return str(value)


def render_config(console: Console, config: AppConfig) -> None:
    table = Table(
        title="[bold cyan]Application Configuration[/bold cyan]",
        show_header=True,
        header_style="bold magenta",
    )
    table.add_column("Section / Key", style="dim", width=20)
    table.add_column("Property", style="green")
    table.add_column("Value", style="yellow")

    for section_name in type(config).model_fields:
        section_model = getattr(config, section_name)
        for key in type(section_model).model_fields:
            value = getattr(section_model, key)
            table.add_row(section_name, key, Text(_format_config_value(value)))

    console.print(table)


def render_post_panel(
    console: Console,
    post: Post,
    *,
    title: str | None = None,
    border_style: str = "cyan",
) -> None:
    content = Text()
    content.append(f"ID: {post.id}\n", style="dim")
    content.append(
        f"Created: {post.created_at} | Updated: {post.updated_at}\n", style="dim"
    )
    content.append(f"Origin: {post.origin} | Status: {post.status}\n\n", style="dim")
    content.append_text(format_body_for_rich(post.body))
    console.print(Panel(content, title=title, border_style=border_style))


def render_dry_run_draft(console: Console, generated_content: str) -> None:
    content = format_body_for_rich(generated_content, base_style="dim")
    console.print(Panel(content, title="Generated Draft", border_style="dim"))


def render_import_summary(console: Console, result: Any) -> None:
    summary_text = (
        f"[bold]Valid posts:[/bold] [green]{len(result.posts)}[/green]\n"
        f"[bold]Parsing errors:[/bold] [red]{len(result.parsing_errors)}[/red]\n"
        f"[bold]Mapping errors:[/bold] [red]{len(result.mapping_errors)}[/red]"
    )
    console.print(Panel(summary_text, title="Import Summary", border_style="blue"))


def render_import_errors(console: Console, result: Any) -> None:
    if result.parsing_errors:
        console.print()
        parsing_rows = [err.to_str_tuple() for err in result.parsing_errors]
        console.print(
            _build_errors_table("Parsing Errors", "bold yellow", parsing_rows)
        )

    if result.mapping_errors:
        console.print()
        mapping_rows = [
            (str(map_err.raw_post.row), *field_err.to_str_tuple())
            for map_err in result.mapping_errors
            for field_err in map_err.errors
        ]
        console.print(_build_errors_table("Mapping Errors", "bold red", mapping_rows))


def render_topic_clusters(
    console: Console,
    clusters: list[TopicCluster],
    *,
    mode: ClusterMode = ClusterMode.HASHTAG,
) -> None:
    is_semantic = mode == ClusterMode.SEMANTIC
    if not clusters:
        empty_msg = (
            "[yellow]No semantic topic clusters found matching the criteria.[/yellow]"
            if is_semantic
            else "[yellow]No hashtags found matching the criteria.[/yellow]"
        )
        console.print(empty_msg)
        return

    title = (
        "[bold cyan]Posts Insights (Semantic Topics)[/bold cyan]"
        if is_semantic
        else "[bold cyan]Posts Insights (Hashtags)[/bold cyan]"
    )
    table = Table(title=title, show_header=True, header_style="bold magenta")
    table.add_column("Topic" if is_semantic else "Hashtag", style="cyan")
    table.add_column("Posts", style="green", justify="right")
    if is_semantic:
        table.add_column("Cohesion", style="yellow", justify="right")

    for cluster in clusters:
        if is_semantic:
            score_str = f"{cluster.score:.2f}" if cluster.score is not None else "-"
            table.add_row(cluster.label, str(cluster.count), score_str)
        else:
            table.add_row(cluster.label, str(cluster.count))

    console.print(table)


def render_trend_keywords(console: Console, query: str) -> None:
    cleaned = query.strip()
    if not cleaned:
        return
    line = Text("Trend keywords: ", style="bold dim")
    line.append(cleaned, style="cyan")
    console.print(line)


def render_trend_warnings(console: Console, warnings: Sequence[str]) -> None:
    for warning in warnings:
        warning_line = Text("Warning: ", style="bold yellow")
        warning_line.append(warning, style="yellow")
        console.print(warning_line)


def _build_trend_sources_section(item: TrendItem) -> Text | None:
    if item.evidence:
        sources_block = Text("Sources:", style="bold dim")
        for ev in item.evidence:
            sources_block.append(f"\n- {ev.title} ({ev.source_name}): ")
            sources_block.append_text(format_body_for_rich(ev.url))
        return sources_block
    if item.url:
        return format_body_for_rich(item.url)
    return None


def _build_trend_panel(idx: int, total: int, item: TrendItem) -> Panel:
    meta_parts = [p for p in (item.category.strip(), item.source_name.strip()) if p]
    if item.published_at:
        meta_parts.append(item.published_at)

    header = Text()
    header.append(f"{item.title}\n", style="bold")
    header.append(" | ".join(meta_parts), style="dim")
    sections: list[Text] = [header]

    for field_text in (item.summary.strip(), item.details.strip()):
        if field_text:
            sections.append(format_body_for_rich(field_text))

    takeaways = [pt.strip() for pt in item.key_takeaways if pt.strip()]
    if takeaways:
        takeaway_block = Text("Key Takeaways:", style="bold")
        for pt in takeaways:
            takeaway_block.append("\n• ")
            takeaway_block.append_text(format_body_for_rich(pt))
        sections.append(takeaway_block)

    if angle := item.linkedin_angle.strip():
        angle_block = Text("LinkedIn Angle: ", style="bold")
        angle_block.append_text(format_body_for_rich(angle))
        sections.append(angle_block)

    if sources_section := _build_trend_sources_section(item):
        sections.append(sources_section)

    return Panel(
        Text("\n\n").join(sections),
        title=f"Trend {idx} of {total}",
        border_style="cyan",
    )


def render_trend_result(console: Console, result: TrendResearchResult) -> None:
    render_trend_keywords(console, result.query)
    render_trend_warnings(console, result.warnings)

    if not result.items:
        console.print("[yellow]No trends found.[/yellow]")
        return

    total = len(result.items)
    for idx, item in enumerate(result.items, 1):
        console.print(_build_trend_panel(idx, total, item))
