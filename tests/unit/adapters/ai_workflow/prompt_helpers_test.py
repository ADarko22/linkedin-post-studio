import re

from linkedin_idea_to_post.adapters.ai_workflow.prompt_helpers import (
    format_knowledge_examples,
    format_trend_context,
    format_voice_examples,
    knowledge_stance_instruction,
    voice_tuning_instruction,
)
from linkedin_idea_to_post.domain.drafting import (
    DraftContext,
    DraftRequest,
    KnowledgeSelection,
    KnowledgeStance,
    VoiceSelection,
    VoiceTuning,
)
from linkedin_idea_to_post.domain.trends import TrendEvidence, TrendItem


def test_format_voice_examples_with_no_examples() -> None:
    context = DraftContext()
    request = DraftRequest(idea="", context=context)
    expected_formatted_voices = "No specific style examples provided. Use a clear, authentic, professional LinkedIn voice."
    assert format_voice_examples(request) == expected_formatted_voices


def test_format_voice_examples(post_factory) -> None:
    post1 = post_factory()
    post2 = post_factory()
    relevant_posts = {post.id: post for post in [post1, post2]}
    voice_selection1 = VoiceSelection(post_id=post1.id, tuning=VoiceTuning.MATCH_STYLE)
    voice_selection2 = VoiceSelection(
        post_id=post2.id, tuning=VoiceTuning.PUNCHY_HOOK_ONLY
    )
    context = DraftContext(
        relevant_posts=relevant_posts,
        voice_selections=[voice_selection1, voice_selection2],
    )

    request = DraftRequest(idea="", context=context)

    expected_formatted_voices = f"""<example index="1" tuning="{voice_selection1.tuning.value}">
How to apply this example: {voice_tuning_instruction(voice_selection1.tuning)}
Example text:
{post1.body.strip()}
</example>

<example index="2" tuning="{voice_selection2.tuning.value}">
How to apply this example: {voice_tuning_instruction(voice_selection2.tuning)}
Example text:
{post2.body.strip()}
</example>"""
    assert format_voice_examples(request) == expected_formatted_voices


def test_format_knowledge_examples_with_no_examples() -> None:
    context = DraftContext()
    request = DraftRequest(idea="", context=context)
    expected_formatted_knowledge = (
        "No prior posts provided for knowledge context. Rely on the core idea."
    )
    assert format_knowledge_examples(request) == expected_formatted_knowledge


def test_format_knowledge_examples(post_factory) -> None:
    post1 = post_factory()
    post2 = post_factory()
    relevant_posts = {post.id: post for post in [post1, post2]}
    knowledge_selection1 = KnowledgeSelection(
        post_id=post1.id, stance=KnowledgeStance.NEUTRAL
    )
    knowledge_selection2 = KnowledgeSelection(
        post_id=post2.id, stance=KnowledgeStance.EVOLVED_VIEW
    )
    context = DraftContext(
        relevant_posts=relevant_posts,
        knowledge_selections=[knowledge_selection1, knowledge_selection2],
    )

    request = DraftRequest(idea="", context=context)

    expected_formatted_knowledge = f"""<reference index="1" stance="{knowledge_selection1.stance.value}">
How to treat this post: {knowledge_stance_instruction(knowledge_selection1.stance)}
Content:
{post1.body.strip()}
</reference>

<reference index="2" stance="{knowledge_selection2.stance.value}">
How to treat this post: {knowledge_stance_instruction(knowledge_selection2.stance)}
Content:
{post2.body.strip()}
</reference>"""
    assert format_knowledge_examples(request) == expected_formatted_knowledge


def test_format_examples_preserves_unicode_formatting(post_factory) -> None:
    formatted_body = "🚀 𝗛𝗼𝗼𝗸\n\nSome 𝘪𝘵𝘢𝘭𝘪𝘤 insight."
    post = post_factory(body=formatted_body)
    request = DraftRequest(
        idea="test",
        context=DraftContext(
            relevant_posts={post.id: post},
            voice_selections=[
                VoiceSelection(post_id=post.id, tuning=VoiceTuning.MATCH_STYLE)
            ],
        ),
    )
    assert formatted_body in format_voice_examples(request)


def test_tasks_yaml_specifies_linkedin_native_unicode_formatting() -> None:
    from pathlib import Path

    tasks_path = (
        Path(__file__).resolve().parents[4]
        / "src"
        / "linkedin_idea_to_post"
        / "adapters"
        / "ai_workflow"
        / "config"
        / "tasks.yaml"
    )
    content = tasks_path.read_text(encoding="utf-8")
    assert "Unicode" in content
    assert "NEVER use Markdown" in content
    assert "𝗧𝗵𝗲 𝗸𝗲𝘆 𝘁𝗮𝗸𝗲𝗮𝘄𝗮𝘆:" in content


def test_every_voice_tuning_and_knowledge_stance_has_instruction() -> None:
    voice_instructions = [voice_tuning_instruction(t) for t in VoiceTuning]
    assert all(text.strip() for text in voice_instructions)
    assert len(set(voice_instructions)) == len(VoiceTuning)

    stance_instructions = [knowledge_stance_instruction(s) for s in KnowledgeStance]
    assert all(text.strip() for text in stance_instructions)
    assert len(set(stance_instructions)) == len(KnowledgeStance)
    assert "without taking sides" in knowledge_stance_instruction(
        KnowledgeStance.NEUTRAL
    )


def test_format_examples_strips_outer_whitespace(post_factory) -> None:
    post = post_factory(body="\n  First line\n\nSecond line  \n")
    request = DraftRequest(
        idea="test",
        context=DraftContext(
            relevant_posts={post.id: post},
            voice_selections=[
                VoiceSelection(post_id=post.id, tuning=VoiceTuning.MATCH_STYLE)
            ],
            knowledge_selections=[
                KnowledgeSelection(post_id=post.id, stance=KnowledgeStance.NEUTRAL)
            ],
        ),
    )
    assert "Example text:\nFirst line\n\nSecond line\n</example>" in (
        format_voice_examples(request)
    )
    assert "Content:\nFirst line\n\nSecond line\n</reference>" in (
        format_knowledge_examples(request)
    )


def test_format_trend_context_with_no_trends() -> None:
    request = DraftRequest(idea="test", context=DraftContext())

    formatted = format_trend_context(request)

    assert formatted.strip()
    assert "<trend" not in formatted


def test_format_trend_context_renders_indexed_items_and_optional_fields() -> None:
    trend_full = TrendItem(
        title="AI Coding Agents Reach Production",
        url="https://example.com/ai-agents",
        source_name="Engineering Weekly",
        published_at="2026-04-01",
        category="Technology",
        summary="  Teams report faster PR turnaround with scoped agents.  ",
        details="Organizations are moving past demos into gated CI workflows.",
        key_takeaways=[
            "Scoped tasks cut review time",
            "Human review remains mandatory",
        ],
        linkedin_angle="Contrast hype with real CI review bottlenecks.",
        evidence=[
            TrendEvidence(
                title="Scoped Agents in CI",
                url="https://example.com/ai-agents",
                source_name="Engineering Weekly",
                published_at="2026-04-01",
            ),
            TrendEvidence(
                title="EU AI Tooling Report",
                url="https://tech.eu/ai-tooling",
                source_name="Tech.eu",
            ),
        ],
    )
    trend_minimal = TrendItem(
        title="Minimal Trend Without Summary",
        url="https://example.com/minimal",
        source_name="Dev News",
        published_at=None,
        summary="   ",
    )
    request = DraftRequest(
        idea="test",
        context=DraftContext(trend_items=[trend_full, trend_minimal]),
    )

    formatted = format_trend_context(request)
    blocks = re.findall(r'<trend index="(\d+)">(.*?)</trend>', formatted, re.DOTALL)

    assert [idx for idx, _ in blocks] == ["1", "2"]

    first_block = blocks[0][1]
    assert "Title: AI Coding Agents Reach Production" in first_block
    assert "Area: Technology" in first_block
    assert "Source: Engineering Weekly" in first_block
    assert "Published: 2026-04-01" in first_block
    assert "URL: https://example.com/ai-agents" in first_block
    assert (
        "Summary: Teams report faster PR turnaround with scoped agents." in first_block
    )
    assert (
        "Details: Organizations are moving past demos into gated CI workflows."
        in first_block
    )
    assert "- Scoped tasks cut review time" in first_block
    assert (
        "LinkedIn Angle: Contrast hype with real CI review bottlenecks." in first_block
    )
    assert "https://tech.eu/ai-tooling" in first_block

    second_block = blocks[1][1]
    assert "Title: Minimal Trend Without Summary" in second_block
    assert "Source: Dev News" in second_block
    assert "URL: https://example.com/minimal" in second_block
    assert "Published:" not in second_block
    assert "Summary:" not in second_block
    assert "Details:" not in second_block
    assert "LinkedIn Angle:" not in second_block
