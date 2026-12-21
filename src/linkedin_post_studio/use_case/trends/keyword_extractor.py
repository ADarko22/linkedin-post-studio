from __future__ import annotations

import re
from collections.abc import Sequence

from linkedin_post_studio.domain.embedding import EmbeddingGenerator
from linkedin_post_studio.domain.post_helpers import sanitize_body
from linkedin_post_studio.use_case.trends.ranking import cosine_similarity

_FAST_PATH_MAX_WORDS = 8
_MAX_CANDIDATES = 150
_MULTI_SENTENCE_RE = re.compile(r"[.!?]\s+\S")
_CLAUSE_SPLIT_RE = re.compile(r"[\n.!?,;:()\[\]{}#]+")
_HASHTAG_RE = re.compile(r"(?<!\w)#([a-z0-9][a-z0-9_-]*)")
_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[-_'][a-z0-9]+)*")

_STOPWORDS = frozenset(
    {
        "a",
        "about",
        "above",
        "after",
        "again",
        "against",
        "all",
        "also",
        "am",
        "an",
        "and",
        "any",
        "are",
        "aren't",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "can't",
        "could",
        "did",
        "didn't",
        "do",
        "does",
        "doesn't",
        "doing",
        "don't",
        "down",
        "during",
        "each",
        "few",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "herself",
        "him",
        "himself",
        "his",
        "how",
        "i'm",
        "i've",
        "if",
        "in",
        "into",
        "is",
        "isn't",
        "it",
        "it's",
        "its",
        "itself",
        "just",
        "me",
        "more",
        "most",
        "my",
        "myself",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "off",
        "on",
        "once",
        "only",
        "or",
        "other",
        "our",
        "ours",
        "out",
        "over",
        "own",
        "same",
        "she",
        "should",
        "so",
        "some",
        "such",
        "than",
        "that",
        "that's",
        "the",
        "their",
        "theirs",
        "them",
        "then",
        "there",
        "there's",
        "these",
        "they",
        "they're",
        "this",
        "those",
        "through",
        "to",
        "too",
        "under",
        "until",
        "up",
        "very",
        "was",
        "wasn't",
        "we",
        "we're",
        "we've",
        "were",
        "weren't",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "without",
        "won't",
        "would",
        "you",
        "you're",
        "your",
        "yours",
    }
)


def _clause_phrases(clause: str) -> list[str]:
    tokens = _TOKEN_RE.findall(clause)
    valid = [len(token) >= 2 and token not in _STOPWORDS for token in tokens]
    phrases: list[str] = []
    for index, token in enumerate(tokens):
        if not valid[index]:
            continue
        phrases.append(token)
        if index + 1 < len(tokens) and valid[index + 1]:
            phrases.append(f"{token} {tokens[index + 1]}")
    return phrases


def extract_phrases(lowered_text: str) -> list[str]:
    """Extract unigram and bigram content phrases from lowercase text."""
    phrases: list[str] = []
    for clause in _CLAUSE_SPLIT_RE.split(lowered_text):
        phrases.extend(_clause_phrases(clause))
    return phrases


def _extract_candidates(cleaned: str) -> list[str]:
    lowered = cleaned.lower()
    seen: set[str] = set()
    candidates: list[str] = []

    def add(phrase: str) -> None:
        if phrase not in seen and len(candidates) < _MAX_CANDIDATES:
            seen.add(phrase)
            candidates.append(phrase)

    # Prioritize explicit hashtags before the cap so trailing tags are preserved.
    for match in _HASHTAG_RE.finditer(lowered):
        tag = match.group(1)
        if len(tag) >= 2 and tag not in _STOPWORDS:
            add(tag)

    for phrase in extract_phrases(lowered):
        add(phrase)

    return candidates


def phrases_overlap(candidate: str, selected: Sequence[str]) -> bool:
    candidate_tokens = set(candidate.split())
    return any(candidate_tokens & set(existing.split()) for existing in selected)


def _is_short_single_sentence(cleaned: str) -> bool:
    return (
        "\n" not in cleaned
        and _MULTI_SENTENCE_RE.search(cleaned) is None
        and len(cleaned.split()) <= _FAST_PATH_MAX_WORDS
    )


def needs_keyword_extraction(text: str) -> bool:
    """Return True when text is long or multi-sentence and needs semantic extraction."""
    cleaned = sanitize_body(text).strip()
    return bool(cleaned) and not _is_short_single_sentence(cleaned)


def extract_trend_keywords(
    text: str,
    embedding_generator: EmbeddingGenerator,
    *,
    max_keywords: int = 4,
) -> list[str]:
    """Extract top semantic keywords/keyphrases from an idea or draft for trend search."""
    cleaned = sanitize_body(text).strip()
    if not cleaned or max_keywords <= 0:
        return []

    if _is_short_single_sentence(cleaned):
        return [cleaned]

    candidates = _extract_candidates(cleaned)
    if not candidates:
        return [cleaned]

    embeddings = embedding_generator.embed_texts([cleaned, *candidates])
    doc_vector = embeddings[0].vector
    scored = sorted(
        (
            (cosine_similarity(doc_vector, emb.vector), phrase)
            for phrase, emb in zip(candidates, embeddings[1:], strict=True)
        ),
        key=lambda item: item[0],
        reverse=True,
    )

    picked: list[str] = []
    for _score, phrase in scored:
        if phrases_overlap(phrase, picked):
            continue
        picked.append(phrase)
        if len(picked) >= max_keywords:
            break
    return picked


def build_search_query(keywords: Sequence[str]) -> str:
    """Deduplicate keywords case-insensitively and join them with unquoted OR."""
    seen: set[str] = set()
    unique: list[str] = []
    for raw in keywords:
        cleaned = raw.strip()
        lowered = cleaned.lower()
        if not cleaned or lowered in seen:
            continue
        seen.add(lowered)
        unique.append(cleaned)

    return " OR ".join(unique)
