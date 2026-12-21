from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, field_validator

from linkedin_post_studio.domain.post import PostOrigin, PostStatus
from linkedin_post_studio.domain.query import (
    ClusterSortField,
    SortDirection,
)

DEFAULT_CLUSTER_PAGE_SIZE = 20
DEFAULT_SIMILARITY_THRESHOLD = 0.20
DEFAULT_MIN_CLUSTER_SIZE = 2


class ClusterMode(StrEnum):
    HASHTAG = "hashtag"
    SEMANTIC = "semantic"


class TopicCluster(BaseModel):
    key: str
    label: str
    count: int
    mode: ClusterMode = ClusterMode.HASHTAG
    score: float | None = None
    post_ids: tuple[UUID, ...] = ()


class ClusterQuery(BaseModel):
    mode: ClusterMode = ClusterMode.HASHTAG
    origins: list[PostOrigin] = Field(default_factory=list)
    statuses: list[PostStatus] = Field(default_factory=list)
    created_from: AwareDatetime | None = None
    created_to: AwareDatetime | None = None
    sort_by: ClusterSortField = ClusterSortField.COUNT
    sort_direction: SortDirection = SortDirection.DESC
    limit: int = DEFAULT_CLUSTER_PAGE_SIZE
    page: int = 1
    similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD
    min_cluster_size: int = DEFAULT_MIN_CLUSTER_SIZE

    @field_validator("created_from", "created_to", mode="after")
    @classmethod
    def _normalize_dates_to_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value is not None else None
