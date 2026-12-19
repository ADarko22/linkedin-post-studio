from typing import Protocol

from pydantic import BaseModel, Field

from linkedin_post_studio.domain.embedding import TextEmbedding
from linkedin_post_studio.domain.post import PostOrigin, PostStatus, ScoredPost
from linkedin_post_studio.domain.query import MultiValueFilter, SortDirection

DEFAULT_MAX_RESULTS = 10


class BasePostSearchQuery(BaseModel):
    origins: list[PostOrigin] = Field(default_factory=list)
    statuses: list[PostStatus] = Field(default_factory=list)
    hashtags: MultiValueFilter[str] = Field(default_factory=MultiValueFilter)
    sort_direction: SortDirection = SortDirection.DESC
    limit: int = DEFAULT_MAX_RESULTS


class FullTextPostSearchQuery(BasePostSearchQuery):
    search_text: str


class VectorPostSearchQuery(BasePostSearchQuery):
    search_text_embedding: TextEmbedding


class PostRetriever(Protocol):
    def full_text_search(self, query: FullTextPostSearchQuery) -> list[ScoredPost]: ...

    def semantic_search(self, query: VectorPostSearchQuery) -> list[ScoredPost]: ...
