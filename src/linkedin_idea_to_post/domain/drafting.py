from enum import StrEnum
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, Field

from linkedin_idea_to_post.domain.post import Post
from linkedin_idea_to_post.domain.trends import TrendItem


class VoiceTuning(StrEnum):
    MATCH_STYLE = "MATCH_STYLE"
    MORE_CONCISE = "MORE_CONCISE"
    MORE_EXPANDED = "MORE_EXPANDED"
    PUNCHY_HOOK_ONLY = "PUNCHY_HOOK_ONLY"


class KnowledgeStance(StrEnum):
    SUPPORTIVE = "SUPPORTIVE"
    CONTRARY = "CONTRARY"
    NEUTRAL = "NEUTRAL"
    EVOLVED_VIEW = "EVOLVED_VIEW"


class VoiceSelection(BaseModel):
    post_id: UUID
    tuning: VoiceTuning = VoiceTuning.MATCH_STYLE


class KnowledgeSelection(BaseModel):
    post_id: UUID
    stance: KnowledgeStance = KnowledgeStance.NEUTRAL


class DraftContext(BaseModel):
    relevant_posts: dict[UUID, Post] = Field(default_factory=dict)
    voice_selections: list[VoiceSelection] = Field(default_factory=list)
    knowledge_selections: list[KnowledgeSelection] = Field(default_factory=list)
    trend_items: list[TrendItem] = Field(default_factory=list)
    target_word_count: int = Field(default_factory=int)


class DraftRequest(BaseModel):
    idea: str
    context: DraftContext = Field(default_factory=DraftContext)


class Draft(BaseModel):
    idea: str
    generated_content: str


class DraftGenerationError(RuntimeError):
    """Raised when drafting fails due to LLM API, network, or output errors."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class DraftWriter(Protocol):
    def write(self, request: DraftRequest) -> Draft: ...
