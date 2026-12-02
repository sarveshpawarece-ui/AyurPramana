"""Sanskrit, IAST, and translation lexical normalization for SQLite FTS5 search.

IMPORTANT LIMITATIONS:
- This module performs lexical search preparation ONLY.
- It never modifies original source text (`original_text`).
- It does NOT implement sandhi splitting, samasa decomposition, morphological
  lemmatization, or complete Sanskrit semantic understanding.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_ZERO_WIDTH_RE = re.compile(r"[\u200c\u200d\ufeff]")
_DEVANAGARI_PUNCT_RE = re.compile(r"[।॥ऽ,;:.!?\"'()\[\]{}<>/\\|—–\-]+")
_LATIN_PUNCT_RE = re.compile(r"[,;:.!?\"'()\[\]{}<>/\\|—–\-`~@#$%^&*+=]+")
_WHITESPACE_RE = re.compile(r"\s+")
_DEVANAGARI_CHAR_RE = re.compile(r"[\u0900-\u097F]")
_LATIN_CHAR_RE = re.compile(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]")

_IAST_FOLD_MAP = str.maketrans(
    {
        "ā": "a",
        "ī": "i",
        "ū": "u",
        "ṛ": "r",
        "ṝ": "r",
        "ḷ": "l",
        "ḹ": "l",
        "ś": "s",
        "ṣ": "s",
        "ṭ": "t",
        "ḍ": "d",
        "ṇ": "n",
        "ṅ": "n",
        "ñ": "n",
        "ṃ": "m",
        "ṁ": "m",
        "ḥ": "h",
    }
)


@dataclass(frozen=True)
class NormalizedSearchFields:
    """Normalized lexical search copies derived without mutating original_text."""

    norm_devanagari: str
    norm_iast: str
    folded_latin: str
    norm_translation: str


def normalize_devanagari(text: str) -> str:
    """Normalize Devanagari text for lexical FTS5 indexing/querying.

    Applies Unicode NFC, strips ZWJ/ZWNJ, removes dandas/avagraha/punctuation,
    and collapses whitespace.
    """
    nfc = unicodedata.normalize("NFC", text)
    no_zw = _ZERO_WIDTH_RE.sub("", nfc)
    no_punct = _DEVANAGARI_PUNCT_RE.sub(" ", no_zw)
    return _WHITESPACE_RE.sub(" ", no_punct).strip()


def normalize_iast(text: str) -> str:
    """Normalize IAST text: Unicode NFC, lowercase, punctuation removal, whitespace collapse."""
    nfc = unicodedata.normalize("NFC", text).lower()
    no_zw = _ZERO_WIDTH_RE.sub("", nfc)
    no_punct = _LATIN_PUNCT_RE.sub(" ", no_zw)
    return _WHITESPACE_RE.sub(" ", no_punct).strip()


def fold_iast_to_latin(text: str) -> str:
    """Fold IAST diacritics to plain ASCII Latin for diacritic-insensitive search.

    Note: Diacritic folding can cause false positives when distinct Sanskrit words
    collapse to the same ASCII spelling.
    """
    iast = normalize_iast(text)
    mapped = iast.translate(_IAST_FOLD_MAP)
    # Strip any remaining combining marks (category Mn) as a fallback.
    nfd = unicodedata.normalize("NFD", mapped)
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return _WHITESPACE_RE.sub(" ", unicodedata.normalize("NFC", stripped)).strip()


def normalize_translation(text: str | None) -> str:
    """Normalize approved translation text for lexical search."""
    if not text:
        return ""
    return normalize_iast(text)


def normalize_for_search(
    original_text: str,
    approved_translation: str | None,
    language: str,
) -> NormalizedSearchFields:
    """Build normalized search fields without altering original_text."""
    has_deva = bool(_DEVANAGARI_CHAR_RE.search(original_text))
    has_latin = bool(_LATIN_CHAR_RE.search(original_text))

    norm_deva = normalize_devanagari(original_text) if (language in {"sa", "hi", "mr", "mixed"} or has_deva) else ""
    if language in {"sa-Latn", "mixed"} or has_latin:
        norm_iast = normalize_iast(original_text)
        folded_latin = fold_iast_to_latin(original_text)
    else:
        norm_iast = ""
        folded_latin = ""

    return NormalizedSearchFields(
        norm_devanagari=norm_deva,
        norm_iast=norm_iast,
        folded_latin=folded_latin,
        norm_translation=normalize_translation(approved_translation),
    )


def expand_curated_variants(
    folded_query: str,
    *,
    enable_vb: bool = False,
    enable_sh_s: bool = False,
) -> list[str]:
    """Opt-in curated transliteration spelling expansions (v/b, sh/s).

    WARNING: Expanded variants are heuristic lexical guesses, NOT proof of
    linguistic equivalence, and may increase false positives.
    """
    base = fold_iast_to_latin(folded_query)
    if not base:
        return []

    variants: list[str] = [base]
    if enable_vb:
        for alt in (base.replace("v", "b"), base.replace("b", "v")):
            if alt not in variants:
                variants.append(alt)

    if enable_sh_s:
        current = list(variants)
        for item in current:
            sh_to_s = re.sub(r"sh", "s", item)
            s_to_sh = re.sub(r"(?<!s)s(?!h)", "sh", item)
            for alt in (sh_to_s, s_to_sh):
                if alt not in variants:
                    variants.append(alt)

    return variants


def sanitize_fts_query(raw_query: str) -> str:
    """Convert raw user text into a safe FTS5 MATCH expression of quoted terms."""
    cleaned = _ZERO_WIDTH_RE.sub("", unicodedata.normalize("NFC", raw_query))
    cleaned = _DEVANAGARI_PUNCT_RE.sub(" ", cleaned)
    cleaned = _LATIN_PUNCT_RE.sub(" ", cleaned)
    tokens = [tok.strip('"') for tok in cleaned.split() if tok.strip('"')]
    if not tokens:
        return ""
    return " ".join(f'"{tok}"' for tok in tokens)
