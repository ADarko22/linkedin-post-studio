from datetime import UTC, datetime
from enum import StrEnum
from typing import Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, field_validator, model_validator


def count_words(raw_body: str) -> int:
    return len(raw_body.split())


class UtcAwareBaseModel(BaseModel):
    created_at: AwareDatetime
    updated_at: AwareDatetime

    @field_validator("created_at", "updated_at", mode="after")
    @classmethod
    def convert_all_to_utc(cls, value: datetime) -> datetime:
        # This runs sequentially for each field listed above
        return value.astimezone(UTC)


class PostStatus(StrEnum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"


class PostOrigin(StrEnum):
    HUMAN = "HUMAN"
    AI_DRAFT = "AI_DRAFT"
    AI_EDIT = "AI_EDIT"


class Post(UtcAwareBaseModel):
    id: UUID
    url: str | None
    body: str
    word_count: int = 0
    hashtags: set[str]
    origin: PostOrigin
    status: PostStatus

    # fallback for old posts imported
    @model_validator(mode="after")
    def _populate_word_count(self) -> Self:
        if "word_count" not in self.model_fields_set:
            self.word_count = count_words(self.body)
        return self


class PostEmbedding(UtcAwareBaseModel):
    post_id: UUID
    embedding_model: str
    dimensions: int
    vector: list[float]


class ScoredPost(BaseModel):
    post: Post
    score: float
