from collections.abc import Mapping
from types import MappingProxyType

from linkedin_post_studio.domain.drafting import (
    DraftRequest,
    KnowledgeStance,
    VoiceTuning,
)
from linkedin_post_studio.domain.trends import TrendItem

VOICE_TUNING_INSTRUCTIONS: Mapping[VoiceTuning, str] = MappingProxyType(
    {
        VoiceTuning.MATCH_STYLE: "Follow its tone, pacing, and structure closely.",
        VoiceTuning.MORE_CONCISE: (
            "Adopt the voice and tone, but tighten sentences and cut fluff."
        ),
        VoiceTuning.MORE_EXPANDED: (
            "Keep the voice, but unpack points with a bit more room and detail."
        ),
        VoiceTuning.PUNCHY_HOOK_ONLY: (
            "Borrow the opening rhythm or cadence while letting the rest of the post flow naturally."
        ),
    }
)

KNOWLEDGE_STANCE_INSTRUCTIONS: Mapping[KnowledgeStance, str] = MappingProxyType(
    {
        KnowledgeStance.SUPPORTIVE: (
            "Make it evident that this post builds directly upon and reinforces the argument in that prior post."
        ),
        KnowledgeStance.CONTRARY: (
            "Make it evident that this post challenges, pushes back on, or offers a direct counter-perspective to that prior post."
        ),
        KnowledgeStance.NEUTRAL: (
            "Use as indirect factual or historical background context without taking a stance or explicitly debating it."
        ),
        KnowledgeStance.EVOLVED_VIEW: (
            "Draw on this as an earlier perspective and subtly show how your thinking has evolved since then (an indirect nod is fine)."
        ),
    }
)


def voice_tuning_instruction(tuning: VoiceTuning) -> str:
    """Return the LLM prompt instruction for a voice tuning mode."""
    return VOICE_TUNING_INSTRUCTIONS[tuning]


def knowledge_stance_instruction(stance: KnowledgeStance) -> str:
    """Return the LLM prompt instruction for a knowledge stance mode."""
    return KNOWLEDGE_STANCE_INSTRUCTIONS[stance]


def format_voice_examples(request: DraftRequest) -> str:
    """Format selected voice reference posts into prompt example blocks."""
    if not request.context.voice_selections:
        return (
            "No voice examples provided. Use the Baseline Voice defined in Section 1."
        )

    blocks: list[str] = []
    for idx, selection in enumerate(request.context.voice_selections, start=1):
        post = request.context.relevant_posts[selection.post_id]
        blocks.append(
            f'<example index="{idx}" tuning="{selection.tuning.value}">\n'
            f"How to apply this example: {voice_tuning_instruction(selection.tuning)}\n"
            f"Example text:\n{post.body.strip()}\n"
            "</example>"
        )
    return "\n\n".join(blocks)


def format_knowledge_examples(request: DraftRequest) -> str:
    """Format selected knowledge reference posts into prompt reference blocks."""
    if not request.context.knowledge_selections:
        return "No prior posts provided for knowledge context."

    blocks: list[str] = []
    for idx, selection in enumerate(request.context.knowledge_selections, start=1):
        post = request.context.relevant_posts[selection.post_id]
        blocks.append(
            f'<reference index="{idx}" stance="{selection.stance.value}">\n'
            f"How to treat this post: {knowledge_stance_instruction(selection.stance)}\n"
            f"Content:\n{post.body.strip()}\n"
            "</reference>"
        )
    return "\n\n".join(blocks)


def _format_extra_sources(item: TrendItem) -> list[str]:
    primary_url = item.url.strip()
    extra = [
        ev for ev in item.evidence if ev.url.strip() and ev.url.strip() != primary_url
    ]
    if not extra:
        return []
    lines = ["Additional Sources:"]
    for ev in extra:
        meta_parts = [
            p for p in (ev.source_name.strip(), (ev.published_at or "").strip()) if p
        ]
        meta = f" ({', '.join(meta_parts)})" if meta_parts else ""
        lines.append(f"- {ev.title.strip()}{meta}: {ev.url.strip()}")
    return lines


def _format_trend_item(idx: int, item: TrendItem) -> str:
    published = (item.published_at or "").strip()
    source_line = f"Source: {item.source_name.strip()}"
    if published:
        source_line = f"{source_line} | Published: {published}"

    lines = [f'<trend index="{idx}">', f"Title: {item.title.strip()}"]
    if area := item.category.strip():
        lines.append(f"Area: {area}")
    lines.extend([source_line, f"URL: {item.url.strip()}"])
    if summary := item.summary.strip():
        lines.append(f"Summary: {summary}")
    if details := item.details.strip():
        lines.append(f"Details: {details}")
    takeaways = [pt.strip() for pt in item.key_takeaways if pt.strip()]
    if takeaways:
        lines.append("Key Takeaways:")
        lines.extend(f"- {pt}" for pt in takeaways)
    if angle := item.linkedin_angle.strip():
        lines.append(f"LinkedIn Angle: {angle}")
    lines.extend(_format_extra_sources(item))
    lines.append("</trend>")
    return "\n".join(lines)


def format_trend_context(request: DraftRequest) -> str:
    """Format selected external trend briefs into prompt trend blocks."""
    if not request.context.trend_items:
        return "No external trends provided."
    return "\n\n".join(
        _format_trend_item(idx, item)
        for idx, item in enumerate(request.context.trend_items, start=1)
    )
