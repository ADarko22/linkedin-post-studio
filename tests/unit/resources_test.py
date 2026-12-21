from __future__ import annotations

from linkedin_post_studio.resources import (
    load_case_map,
    load_word_list,
    parse_case_map,
    parse_word_list,
)


def test_parse_word_list_ignores_comments_blanks_and_lowercases() -> None:
    raw = "# Comment line\n\n  Hello \nWORLD\n# another comment\n  ai-agents  \n"
    assert parse_word_list(raw) == frozenset({"hello", "world", "ai-agents"})


def test_parse_case_map_preserves_canonical_casing() -> None:
    raw = "# Acronyms\nAI\nSaaS\n  LLMs  \n\n"
    assert parse_case_map(raw) == {"ai": "AI", "saas": "SaaS", "llms": "LLMs"}


def test_bundled_lexicons_load_non_empty() -> None:
    assert "the" in load_word_list("stopwords_en.txt")
    assert "requires" in load_word_list("label_fillers_en.txt")
    assert "arabic" in load_word_list("non_english_subdomains.txt")
    assert "arabic" in load_word_list("non_english_path_prefixes.txt")
    assert load_case_map("acronyms.txt")["ai"] == "AI"
