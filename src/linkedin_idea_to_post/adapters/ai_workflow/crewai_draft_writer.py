from __future__ import annotations

import logging
from typing import Any

from linkedin_idea_to_post.adapters.ai_workflow.llm_errors import format_llm_error
from linkedin_idea_to_post.adapters.ai_workflow.prompt_helpers import (
    format_knowledge_examples,
    format_trend_context,
    format_voice_examples,
)
from linkedin_idea_to_post.adapters.ai_workflow.writer_crew import WriterCrew
from linkedin_idea_to_post.domain.drafting import (
    Draft,
    DraftGenerationError,
    DraftRequest,
    DraftWriter,
)
from linkedin_idea_to_post.domain.post_helpers import markdown_to_unicode

logger = logging.getLogger(__name__)


class CrewaiDraftWriter(DraftWriter):
    def __init__(self, llm: Any) -> None:
        self.llm = llm

    def write(self, request: DraftRequest) -> Draft:
        inputs: dict[str, Any] = {
            "idea": request.idea,
            "voice_examples": format_voice_examples(request),
            "knowledge_examples": format_knowledge_examples(request),
            "trend_context": format_trend_context(request),
            "target_word_count": request.context.target_word_count,
        }
        model = str(getattr(self.llm, "model", "") or "")

        try:
            crew_output = WriterCrew(self.llm).crew().kickoff(inputs=inputs)
        except Exception as exc:
            logger.warning("Draft generation failed for model %s", model, exc_info=exc)
            raise DraftGenerationError(format_llm_error(exc, model=model)) from exc

        content = markdown_to_unicode((getattr(crew_output, "raw", "") or "").strip())
        if not content:
            raise DraftGenerationError(
                "The model returned an empty draft. Please try again."
            )

        return Draft(idea=request.idea, generated_content=content)
