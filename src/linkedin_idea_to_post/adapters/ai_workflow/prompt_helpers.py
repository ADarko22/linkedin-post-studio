from collections.abc import Mapping
from types import MappingProxyType

from linkedin_idea_to_post.domain.drafting import (
    DraftRequest,
    KnowledgeStance,
    VoiceTuning,
)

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
            "Build upon and reinforce the points or angle in that post."
        ),
        KnowledgeStance.CONTRARY: (
            "Challenge, push back on, or offer a counter-perspective to that post."
        ),
        KnowledgeStance.NEUTRAL: (
            "Treat it purely as factual or historical background or context without taking sides or arguing against it."
        ),
        KnowledgeStance.EVOLVED_VIEW: (
            "Acknowledge the earlier post as a past take and show how your thinking has shifted since then."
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
        return "No specific style examples provided. Use a clear, authentic, professional LinkedIn voice."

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
        return "No prior posts provided for knowledge context. Rely on the core idea."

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


def format_trend_context(request: DraftRequest) -> str:
    """Format selected external trend items into prompt trend blocks."""
    if not request.context.trend_items:
        return "No external trends provided."

    blocks: list[str] = []
    for idx, item in enumerate(request.context.trend_items, start=1):
        published = (item.published_at or "").strip()
        source_line = f"Source: {item.source_name.strip()}"
        if published:
            source_line = f"{source_line} | Published: {published}"

        lines = [
            f'<trend index="{idx}">',
            f"Title: {item.title.strip()}",
            source_line,
            f"URL: {item.url.strip()}",
        ]
        summary = item.summary.strip()
        if summary:
            lines.append(f"Summary: {summary}")
        lines.append("</trend>")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
