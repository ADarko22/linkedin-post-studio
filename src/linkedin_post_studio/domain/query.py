from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, field_validator

from linkedin_post_studio.domain.post import PostOrigin, PostStatus


class MatchMode(StrEnum):
    OR = "or"
    AND = "and"


class SortDirection(StrEnum):
    ASC = "asc"
    DESC = "desc"


class PostSortField(StrEnum):
    CREATED_AT = "created_at"
    UPDATED_AT = "updated_at"
    WORD_COUNT = "word_count"


class ClusterSortField(StrEnum):
    COUNT = "count"
    LABEL = "label"


class MultiValueFilter[T](BaseModel):
    values: list[T] = Field(default_factory=list)
    match_mode: MatchMode = MatchMode.OR

    @property
    def is_empty(self) -> bool:
        return len(self.values) == 0


DEFAULT_PAGE_SIZE = 50


class PostGetQuery(BaseModel):
    post_ids: list[UUID] = Field(default_factory=list)
    origins: list[PostOrigin] = Field(default_factory=list)
    statuses: list[PostStatus] = Field(default_factory=list)
    hashtags: MultiValueFilter[str] = Field(default_factory=MultiValueFilter)
    created_from: AwareDatetime | None = None
    created_to: AwareDatetime | None = None
    sort_by: PostSortField = PostSortField.CREATED_AT
    sort_direction: SortDirection = SortDirection.DESC
    limit: int = DEFAULT_PAGE_SIZE
    page: int = 1

    @field_validator("created_from", "created_to", mode="after")
    @classmethod
    def _normalize_dates_to_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value is not None else None


class HashtagQuery(BaseModel):
    hashtag_text: str | None
    limit: int = DEFAULT_PAGE_SIZE
    page: int = 1


def normalize_hashtag(raw: str) -> str:
    return raw.strip().lstrip("#").lower()


def normalize_hashtags(tags: Iterable[str]) -> list[str]:
    normalized = [normalize_hashtag(tag) for tag in tags]
    return list(dict.fromkeys(tag for tag in normalized if tag))
