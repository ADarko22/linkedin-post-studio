import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import ParamSpec, TypeVar

from linkedin_post_studio.domain.post import Post, PostOrigin, PostStatus, count_words
from linkedin_post_studio.domain.post_helpers import extract_hashtags, sanitize_body
from linkedin_post_studio.use_case.linkedin_ingestion.model import (
    FieldError,
    MappingErrorCode,
    MappingFailure,
    RawPost,
)

###############################################################################################################
# Extract Deterministic UUID from url
# Matches the urn id after the string '<something>urn:li:<type>:'
_SHARE_LINK_SHA_REGEX = re.compile(
    r"^https://www\.linkedin\.com/feed/update/urn(?::|%3A)li(?::|%3A)[a-zA-Z]+(?::|%3A)(\d+)"
)


def extract_post_uuid(share_link: str) -> uuid.UUID:
    if not share_link.strip():
        field_error = FieldError(
            field="share_link", code=MappingErrorCode.INVALID_URL, message="Empty URL."
        )
        raise MappingFailure([field_error])

    match = _SHARE_LINK_SHA_REGEX.search(share_link)
    if not match:
        field_error = FieldError(
            field="share_link",
            code=MappingErrorCode.INVALID_URL,
            message="Cannot extract URN ID.",
        )
        raise MappingFailure([field_error])

    share_link_sha = match.groups()[0]
    return uuid.uuid5(uuid.NAMESPACE_URL, share_link_sha)


###############################################################################################################
# Extract Formatted & Sanitized body
def extract_formatted_body(share_commentary: str) -> str:
    """
    Cleans LinkedIn CSV per-line quote wrapping and line endings while preserving
    Unicode formatting (bold/italic), emojis, URLs, genuine quotes, and paragraph breaks.
    """
    if not share_commentary:
        return ""

    normalized = share_commentary.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")

    is_linkedin_multiline = (
        len(lines) > 1
        and lines[0].endswith('"')
        and lines[-1].startswith('"')
        and all(line.startswith('"') and line.endswith('"') for line in lines[1:-1])
    )
    if is_linkedin_multiline:
        lines[0] = lines[0][:-1]
        lines[1:-1] = [line[1:-1] for line in lines[1:-1]]
        lines[-1] = lines[-1][1:]

    cleaned_lines = [line.strip() for line in lines]
    formatted = "\n".join(cleaned_lines).strip()
    return re.sub(r"\n{3,}", "\n\n", formatted)


def extract_sanitized_body(share_commentary: str) -> str:
    """
    Normalizes unicode, strips multi-layered LinkedIn CSV quote artifacts,
    and cleans up redundant quotation marks and spacing.
    """
    return sanitize_body(share_commentary)


###############################################################################################################
# Extract UTC Datetime
def extract_utc_datetime(date: str) -> datetime:
    if not date.strip():
        field_error = FieldError(
            field="date",
            code=MappingErrorCode.INVALID_DATE_FORMAT,
            message="Empty Date.",
        )
        raise MappingFailure([field_error])

    try:
        return datetime.strptime(date.strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    except ValueError as exc:
        field_error = FieldError(
            field="date",
            code=MappingErrorCode.INVALID_DATE_FORMAT,
            message=f"Invalid Date format: {exc}.",
        )
        raise MappingFailure([field_error]) from exc


###############################################################################################################
# MAPPER
###############################################################################################################
P = ParamSpec("P")
T = TypeVar("T")


class ErrorCollector:
    def __init__(self) -> None:
        self.errors: list[FieldError] = []

    def capture(
        self, function: Callable[P, T], *args: P.args, **kwargs: P.kwargs
    ) -> T | None:
        try:
            return function(*args, **kwargs)
        except MappingFailure as failure:
            self.errors.extend(failure.errors)
            return None

    def raise_if_any(self) -> None:
        if self.errors:
            raise MappingFailure(self.errors)


def raw_post_to_post(raw_post: RawPost) -> Post:
    collector = ErrorCollector()

    post_uuid = collector.capture(
        function=extract_post_uuid, share_link=raw_post.share_link
    )
    post_datetime = collector.capture(function=extract_utc_datetime, date=raw_post.date)
    body = collector.capture(
        function=extract_formatted_body, share_commentary=raw_post.share_commentary
    )

    hashtags = (
        collector.capture(function=extract_hashtags, raw_body=body)
        if body is not None
        else None
    )

    collector.raise_if_any()

    assert (
        post_uuid is not None
        and post_datetime is not None
        and body is not None
        and hashtags is not None
    )

    return Post(
        id=post_uuid,
        url=raw_post.share_link,
        body=body,
        word_count=count_words(body),
        hashtags=hashtags,
        origin=PostOrigin.HUMAN,
        status=PostStatus.PUBLISHED,
        created_at=post_datetime,
        updated_at=post_datetime,
    )
