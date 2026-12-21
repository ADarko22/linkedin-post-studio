from __future__ import annotations

from collections.abc import Mapping
from functools import cache
from importlib.resources import files
from types import MappingProxyType


def _iter_entries(raw: str) -> list[str]:
    entries: list[str] = []
    for line in raw.splitlines():
        cleaned = line.strip()
        if cleaned and not cleaned.startswith("#"):
            entries.append(cleaned)
    return entries


def parse_word_list(raw: str) -> frozenset[str]:
    """Parse newline-separated lexicon entries into a lowercase frozenset."""
    return frozenset(entry.lower() for entry in _iter_entries(raw))


def parse_case_map(raw: str) -> Mapping[str, str]:
    """Parse newline-separated canonical terms into a lowercase -> canonical mapping."""
    return MappingProxyType({entry.lower(): entry for entry in _iter_entries(raw)})


@cache
def load_word_list(filename: str) -> frozenset[str]:
    """Load a bundled lexicon file from resources/lexicons/ as a lowercase frozenset."""
    raw = files(__name__).joinpath("lexicons", filename).read_text(encoding="utf-8")
    return parse_word_list(raw)


@cache
def load_case_map(filename: str) -> Mapping[str, str]:
    """Load a bundled canonical-casing lexicon from resources/lexicons/."""
    raw = files(__name__).joinpath("lexicons", filename).read_text(encoding="utf-8")
    return parse_case_map(raw)
