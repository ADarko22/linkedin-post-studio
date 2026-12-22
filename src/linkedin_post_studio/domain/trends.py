from collections.abc import Callable
from enum import StrEnum
from threading import Event
from typing import Protocol

from pydantic import BaseModel, Field


class TrendSourceKind(StrEnum):
    WEB_DOMAIN = "web_domain"


class TrendSource(BaseModel):
    name: str
    target: str
    category: str = ""
    kind: TrendSourceKind = TrendSourceKind.WEB_DOMAIN
    enabled: bool = True


class TrendEvidence(BaseModel):
    title: str
    url: str
    source_name: str
    published_at: str | None = None


class TrendItem(BaseModel):
    title: str
    url: str
    summary: str = ""
    source_name: str
    published_at: str | None = None
    category: str = ""
    details: str = ""
    key_takeaways: list[str] = Field(default_factory=list)
    linkedin_angle: str = ""
    evidence: list[TrendEvidence] = Field(default_factory=list)


class TrendResearchRequest(BaseModel):
    query: str
    sources: list[TrendSource]
    max_results: int = Field(default=5, ge=1, le=10)
    # 0 means "Any time" (no recency restriction).
    recency_days: int = Field(default=30, ge=0, le=365)


class TrendResearchResult(BaseModel):
    query: str
    items: list[TrendItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TrendResearchError(RuntimeError):
    """Raised when trend research cannot complete."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class TrendSearchTool(Protocol):
    """Tool protocol for fetching raw trend items from configured sources."""

    def search(self, request: TrendResearchRequest) -> TrendResearchResult: ...


class TrendResearcher(Protocol):
    """Agent protocol for researching a topic and proposing curated trend items."""

    def research(
        self,
        request: TrendResearchRequest,
        *,
        cancel_event: Event | None = None,
        partial_items: dict[str, TrendItem] | None = None,
        on_progress: Callable[[str], None] | None = None,
    ) -> TrendResearchResult: ...
