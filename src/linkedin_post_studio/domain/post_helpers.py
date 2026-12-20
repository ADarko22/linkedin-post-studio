import re
import unicodedata
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal

from linkedin_post_studio.domain.drafting import Draft
from linkedin_post_studio.domain.post import (
    Post,
    PostOrigin,
    PostStatus,
    count_words,
)

_HASHTAG_REGEX = re.compile(r"(?<![^\s.,;!?)(])#([^\W\d_]\w*)(?=[\s.,;!?)(]|$)")
_URL_PATTERN = re.compile(r"https?://[^\s<>\"')\]]+")
_TRAILING_URL_PUNCTUATION = ".,;:!?"


def _build_unicode_maps() -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    bold_map: dict[str, str] = {}
    italic_map: dict[str, str] = {}
    bold_italic_map: dict[str, str] = {}
    for offset in range(26):
        upper = chr(ord("A") + offset)
        lower = chr(ord("a") + offset)
        bold_map[upper] = chr(0x1D5D4 + offset)
        bold_map[lower] = chr(0x1D5EE + offset)
        italic_map[upper] = chr(0x1D608 + offset)
        italic_map[lower] = chr(0x1D622 + offset)
        bold_italic_map[upper] = chr(0x1D63C + offset)
        bold_italic_map[lower] = chr(0x1D656 + offset)
    for offset in range(10):
        digit = chr(ord("0") + offset)
        bold_map[digit] = chr(0x1D7EC + offset)
        bold_italic_map[digit] = chr(0x1D7EC + offset)
    return bold_map, italic_map, bold_italic_map


_BOLD_MAP, _ITALIC_MAP, _BOLD_ITALIC_MAP = _build_unicode_maps()
_BOLD_VALUES = set(_BOLD_MAP.values()) | set(_BOLD_ITALIC_MAP.values())
_ITALIC_VALUES = set(_ITALIC_MAP.values()) | set(_BOLD_ITALIC_MAP.values())
_REVERSE_STYLE_MAP: dict[str, str] = {
    **{v: k for k, v in _BOLD_MAP.items()},
    **{v: k for k, v in _ITALIC_MAP.items()},
    **{v: k for k, v in _BOLD_ITALIC_MAP.items()},
}


def _to_plain_ascii_if_styled(ch: str) -> str:
    if ch in _REVERSE_STYLE_MAP:
        return _REVERSE_STYLE_MAP[ch]
    if ord(ch) >= 0x1D400:
        nfkd = unicodedata.normalize("NFKD", ch)
        if len(nfkd) == 1 and nfkd.isascii() and nfkd.isalnum():
            return nfkd
    return ch


def _char_styles(ch: str) -> tuple[bool, bool]:
    return (ch in _BOLD_VALUES, ch in _ITALIC_VALUES)


def _apply_char_styles(plain: str, *, bold: bool, italic: bool) -> str:
    if bold and italic:
        return _BOLD_ITALIC_MAP.get(plain, plain)
    if bold:
        return _BOLD_MAP.get(plain, plain)
    if italic:
        return _ITALIC_MAP.get(plain, plain)
    return plain


def to_unicode_bold(text: str) -> str:
    return "".join(_BOLD_MAP.get(_to_plain_ascii_if_styled(ch), ch) for ch in text)


def to_unicode_italic(text: str) -> str:
    return "".join(_ITALIC_MAP.get(_to_plain_ascii_if_styled(ch), ch) for ch in text)


def to_unicode_bold_italic(text: str) -> str:
    return "".join(
        _BOLD_ITALIC_MAP.get(_to_plain_ascii_if_styled(ch), ch) for ch in text
    )


def toggle_unicode_style(text: str, style: Literal["bold", "italic"]) -> str:
    target_map = _BOLD_MAP if style == "bold" else _ITALIC_MAP
    styleable = [ch for ch in text if _to_plain_ascii_if_styled(ch) in target_map]
    if not styleable:
        return text

    if style == "bold":
        turn_on = not all(_char_styles(ch)[0] for ch in styleable)
    else:
        turn_on = not all(_char_styles(ch)[1] for ch in styleable)

    out: list[str] = []
    for ch in text:
        plain = _to_plain_ascii_if_styled(ch)
        if plain not in _BOLD_MAP and plain not in _ITALIC_MAP:
            out.append(ch)
            continue
        is_bold, is_italic = _char_styles(ch)
        if style == "bold":
            is_bold = turn_on
        else:
            is_italic = turn_on
        out.append(_apply_char_styles(plain, bold=is_bold, italic=is_italic))
    return "".join(out)


def sanitize_body(raw_body: str) -> str:
    """Normalize Unicode look-alikes (NFKD) and strip CSV quote/spacing artifacts for search & embeddings."""
    if not raw_body:
        return ""

    normalized = unicodedata.normalize("NFKD", raw_body)
    cleaned = normalized.replace('""', '"').strip()

    processed_lines: list[str] = []
    for line in cleaned.splitlines():
        line = line.strip()
        line = re.sub(r'^["“”]+', "", line).strip()
        line = re.sub(r'["“”]+$', "", line).strip()
        if line:
            processed_lines.append(line)

    return "\n".join(processed_lines)


def extract_hashtags(raw_body: str) -> set[str]:
    normalized = unicodedata.normalize("NFKD", raw_body)
    hashtags = _HASHTAG_REGEX.findall(normalized)
    return {hashtag.lower() for hashtag in hashtags}


_MD_HEADING_RE = re.compile(r"(?m)^#{1,6}\s+(.+)$")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_MD_BOLD_ITALIC_RE = re.compile(r"\*\*\*(.+?)\*\*\*|___(.+?)___")
_MD_BOLD_RE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_MD_ITALIC_RE = re.compile(r"(?<!\*)\*([^*\n]+?)\*(?!\*)|(?<!\w)_([^_\n]+?)_(?!\w)")


def markdown_to_unicode(text: str) -> str:
    """Convert stray Markdown formatting (bold, italic, headings, links) to LinkedIn-native Unicode."""
    result = _MD_LINK_RE.sub(
        lambda m: (
            m.group(2) if m.group(1) == m.group(2) else f"{m.group(1)} ({m.group(2)})"
        ),
        text,
    )
    result = _MD_HEADING_RE.sub(lambda m: to_unicode_bold(m.group(1).strip()), result)
    result = _MD_BOLD_ITALIC_RE.sub(
        lambda m: to_unicode_bold_italic(
            m.group(1) if m.group(1) is not None else m.group(2)
        ),
        result,
    )
    result = _MD_BOLD_RE.sub(
        lambda m: to_unicode_bold(m.group(1) if m.group(1) is not None else m.group(2)),
        result,
    )
    result = _MD_ITALIC_RE.sub(
        lambda m: to_unicode_italic(
            m.group(1) if m.group(1) is not None else m.group(2)
        ),
        result,
    )
    return result


def create_post(
    body: str,
    *,
    origin: PostOrigin = PostOrigin.HUMAN,
    status: PostStatus = PostStatus.DRAFT,
    url: str | None = None,
    timestamp_provider: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Post:
    """Construct a new Post entity from text with derived word count and hashtags."""
    now = timestamp_provider().astimezone(UTC)
    return Post(
        id=uuid.uuid4(),
        url=url,
        body=body,
        word_count=count_words(body),
        hashtags=extract_hashtags(body),
        origin=origin,
        status=status,
        created_at=now,
        updated_at=now,
    )


def post_from_draft(
    draft: Draft,
    body_override: str | None = None,
    origin: PostOrigin = PostOrigin.AI_DRAFT,
    status: PostStatus = PostStatus.DRAFT,
    timestamp_provider: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Post:
    """Convert a Draft (optionally edited in the UI) into a new Post entity."""
    content = body_override if body_override is not None else draft.generated_content
    return create_post(
        content,
        origin=origin,
        status=status,
        timestamp_provider=timestamp_provider,
    )


def apply_post_body_edit(
    post: Post,
    raw_body: str,
    timestamp_provider: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Post:
    """Validate and apply an edited body to a Post, updating derived fields and origin."""
    body = raw_body.strip()
    if not body:
        raise ValueError("Post content cannot be empty.")
    now = timestamp_provider()
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("timestamp_provider must return a timezone-aware datetime.")
    post_origin = (
        PostOrigin.AI_EDIT if post.origin == PostOrigin.AI_DRAFT else post.origin
    )
    return post.model_copy(
        update={
            "body": body,
            "hashtags": extract_hashtags(body),
            "word_count": count_words(body),
            "origin": post_origin,
            "updated_at": now.astimezone(UTC),
        }
    )


def _append_text_segment(segments: list[tuple[bool, str]], text: str) -> None:
    if not text:
        return
    if segments and not segments[-1][0]:
        segments[-1] = (False, segments[-1][1] + text)
    else:
        segments.append((False, text))


def split_body_urls(body: str) -> list[tuple[bool, str]]:
    """Split text into ordered (is_url, segment) pairs, stripping trailing punctuation from URLs."""
    if not body:
        return []
    segments: list[tuple[bool, str]] = []
    last_end = 0
    for match in _URL_PATTERN.finditer(body):
        start, end = match.span()
        _append_text_segment(segments, body[last_end:start])
        raw_url = match.group(0)
        url = raw_url.rstrip(_TRAILING_URL_PUNCTUATION)
        trailing = raw_url[len(url) :]
        if url in ("http://", "https://"):
            _append_text_segment(segments, raw_url)
        else:
            segments.append((True, url))
            _append_text_segment(segments, trailing)
        last_end = end
    _append_text_segment(segments, body[last_end:])
    return segments
