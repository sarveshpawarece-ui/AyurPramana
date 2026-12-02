"""Tests for Sanskrit, IAST, and translation lexical normalization.

Uses synthetic technical test strings only.
"""

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.text_normalization import (  # noqa: E402
    expand_curated_variants,
    fold_iast_to_latin,
    normalize_devanagari,
    normalize_for_search,
    normalize_iast,
    sanitize_fts_query,
)


def test_devanagari_normalization_preserves_words_and_strips_zw_and_danda() -> None:
    raw = "  अग्निः\u200d   मूलम्\u200c ।  द्वितीयम् ॥  "
    assert normalize_devanagari(raw) == "अग्निः मूलम् द्वितीयम्"


def test_iast_and_folded_latin_mappings() -> None:
    iast_sample = "Āyurvedaḥ Śārīraṃ Ṭīkā Ḍākinī Ṇa Ṝi Ḷi Ḹi Ṅa Ña Ṁ"
    assert normalize_iast(iast_sample) == "āyurvedaḥ śārīraṃ ṭīkā ḍākinī ṇa ṝi ḷi ḹi ṅa ña ṁ"
    assert fold_iast_to_latin(iast_sample) == "ayurvedah sariram tika dakini na ri li li na na m"


def test_normalize_for_search_does_not_mutate_original_text() -> None:
    original = "  अग्निः\u200d   मूलम् ।  "
    result = normalize_for_search(original, "  Fire-root,  fixture. ", "sa")

    assert original == "  अग्निः\u200d   मूलम् ।  "
    assert result.norm_devanagari == "अग्निः मूलम्"
    assert result.norm_translation == "fire root fixture"


def test_opt_in_curated_variant_expansion() -> None:
    assert expand_curated_variants("vata") == ["vata"]
    vb = expand_curated_variants("vata", enable_vb=True)
    assert "vata" in vb and "bata" in vb

    shs = expand_curated_variants("shodhana", enable_sh_s=True)
    assert "shodhana" in shs and "sodhana" in shs


def test_sanitize_fts_query_neutralizes_operators() -> None:
    assert sanitize_fts_query('ayurveda* OR NEAR("test") -bad:') == '"ayurveda" "OR" "NEAR" "test" "bad"'
    assert sanitize_fts_query("   । ॥ ...   ") == ""
