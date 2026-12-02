"""G4 independent claim and citation verification service.

IMPORTANT:
- G4 does NOT generate answers, retrieve new evidence, or alter original_text.
- G4 checks citation eligibility via EvidenceRepository, verbatim quotation match,
  numeric/unit presence, deterministic contradiction markers, and inference premises.
- Deterministic lexical checks CANNOT prove full semantic entailment; when support
  cannot be reliably established, G4 conservatively returns UNVERIFIED.
"""

from __future__ import annotations

import logging
import re
import sqlite3

from pydantic import ValidationError

from app.repositories.evidence_repo import EvidenceRepository
from app.schemas.evidence import EvidenceRecord, EvidenceTier, VerificationStatus
from app.schemas.generation import (
    ClaimType,
    G3GenerationResponse,
    GeneratedClaim,
    GenerationStatus,
)
from app.schemas.retrieval import RetrievalSearchResponse, RetrievalStatus
from app.schemas.verification import (
    ClaimVerificationResult,
    ClaimVerificationStatus,
    G4VerificationResponse,
    G4VerificationStatus,
    NumericCheckStatus,
    QuotationCheckStatus,
    VerifiedCitation,
)

logger = logging.getLogger("ayurpramana.g4")

_ELIGIBLE_TIERS = frozenset(
    {EvidenceTier.T1, EvidenceTier.T2, EvidenceTier.T3, EvidenceTier.T4}
)
_QUOTE_RE = re.compile(r'"([^"]{3,})"|“([^”]{3,})”|‘([^’]{3,})’')
_NUM_UNIT_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(mg|g|gm|kg|ml|l|drops?|parts?|days?|weeks?|months?|years?|times?)?\b",
    re.IGNORECASE,
)
_NEGATION_RE = re.compile(r"\b(not|never|no|contraindicated|prohibited|avoid)\b", re.IGNORECASE)
_AMBIGUITY_RE = re.compile(r"\b(may|might|could|sometimes|possibly|unless|partially)\b", re.IGNORECASE)
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_IAST_DIACRITIC_RE = re.compile(r"[āīūṛṝḷḹśṣṭḍṇṅñṃṁḥĀĪŪṚṜḶḸŚṢṬḌṆṄÑṀḤ]")
_ATTRIBUTION_WORDS = frozenset(
    {
        "passage", "states", "says", "quotes", "text", "verse", "reads",
        "according", "source", "cited", "exact", "verbatim",
    }
)
_STOPWORDS = frozenset(
    {
        "the", "a", "an", "is", "are", "was", "were", "in", "on", "at", "of",
        "to", "for", "and", "or", "by", "with", "from", "that", "this", "it",
    }
)


def _to_verified_citation(record: EvidenceRecord) -> VerifiedCitation:
    return VerifiedCitation(
        evidence_id=record.evidence_id,
        canonical_passage_ref=record.canonical_passage_ref,
        source_id=record.source_id,
        source_title=record.source_title,
        author=record.author,
        edition_tag=record.edition_tag,
        numbering_scheme=record.numbering_scheme,
        source_locator=record.source_locator,
        corpus_version=record.corpus_version,
        original_text=record.original_text,
        approved_translation=record.approved_translation,
        evidence_tier=record.evidence_tier,
        verification_status=record.verification_status,
        licence=record.licence,
        source_location=record.source_location,
    )


def _extract_quotes(text: str) -> list[str]:
    quotes: list[str] = []
    for match in _QUOTE_RE.finditer(text):
        q = next((g for g in match.groups() if g is not None), "")
        if q.strip():
            quotes.append(q)
    return quotes


def _extract_numbers_and_units(text: str) -> list[tuple[str, str | None]]:
    results: list[tuple[str, str | None]] = []
    for num, unit in _NUM_UNIT_RE.findall(text):
        results.append((num, unit.lower() if unit else None))
    return results


def _content_tokens(text: str) -> set[str]:
    tokens = re.findall(r"[A-Za-z0-9\u0900-\u097F\u00C0-\u024F\u1E00-\u1EFF]{2,}", text.lower())
    return {t for t in tokens if t not in _STOPWORDS}


def _strip_quotes_and_attribution(claim_text: str) -> set[str]:
    """Return remaining non-attribution content tokens outside quoted spans."""
    without_quotes = _QUOTE_RE.sub(" ", claim_text)
    tokens = _content_tokens(without_quotes)
    return {t for t in tokens if t not in _ATTRIBUTION_WORDS}


def _is_source_language_quote(quote: str) -> bool:
    """Return True if quote contains Devanagari or IAST diacritics."""
    return bool(_DEVANAGARI_RE.search(quote) or _IAST_DIACRITIC_RE.search(quote))


class G4VerificationService:
    """Independent deterministic claim and citation verification service."""

    def __init__(self, repo: EvidenceRepository) -> None:
        self.repo = repo

    def verify(
        self,
        g3_response: G3GenerationResponse | dict,
        g2_response: RetrievalSearchResponse,
    ) -> G4VerificationResponse:
        """Verify all G3 claims against trusted repository records and G2 candidate scope."""
        try:
            validated_g3 = (
                g3_response
                if isinstance(g3_response, G3GenerationResponse)
                else G3GenerationResponse.model_validate(g3_response)
            )
        except ValidationError as exc:
            return G4VerificationResponse(
                status=G4VerificationStatus.VERIFICATION_ERROR,
                g3_status=GenerationStatus.INVALID_MODEL_OUTPUT,
                error_detail=f"Malformed G3 response structure: {exc}",
            )

        if validated_g3.generation_status == GenerationStatus.ABSTAINED:
            return G4VerificationResponse(
                status=G4VerificationStatus.UNVERIFIED,
                g3_status=validated_g3.generation_status,
            )

        if validated_g3.generation_status != GenerationStatus.GENERATED:
            return G4VerificationResponse(
                status=G4VerificationStatus.VERIFICATION_ERROR,
                g3_status=validated_g3.generation_status,
                error_detail=validated_g3.error_detail
                or f"Cannot verify non-GENERATED G3 status {validated_g3.generation_status.value}.",
            )

        g2_candidates_by_id = (
            {c.evidence_id: c for c in g2_response.candidates}
            if g2_response.status == RetrievalStatus.RETRIEVED
            else {}
        )

        # Pass 1: Verify SOURCE_GROUNDED claims first so inference cascade checks can inspect them.
        results_by_id: dict[str, ClaimVerificationResult] = {}
        try:
            for claim in validated_g3.claims:
                if claim.claim_type == ClaimType.SOURCE_GROUNDED:
                    results_by_id[claim.claim_id] = self._verify_source_grounded_claim(
                        claim=claim,
                        g2_candidates_by_id=g2_candidates_by_id,
                    )

            # Pass 2: Verify EXPLANATORY_INFERENCE claims.
            for claim in validated_g3.claims:
                if claim.claim_type == ClaimType.EXPLANATORY_INFERENCE:
                    results_by_id[claim.claim_id] = self._verify_inference_claim(
                        claim=claim,
                        g2_candidates_by_id=g2_candidates_by_id,
                        grounded_results=results_by_id,
                    )
        except sqlite3.Error as exc:
            logger.error("G4 verification repository error: %s", type(exc).__name__)
            return G4VerificationResponse(
                status=G4VerificationStatus.VERIFICATION_ERROR,
                g3_status=validated_g3.generation_status,
                error_detail=f"Verification storage error ({type(exc).__name__}).",
            )

        ordered_results = [results_by_id[c.claim_id] for c in validated_g3.claims]
        supported_count = sum(
            1 for r in ordered_results if r.verification_status == ClaimVerificationStatus.SUPPORTED
        )
        rejected_count = sum(
            1
            for r in ordered_results
            if r.verification_status
            in {
                ClaimVerificationStatus.UNSUPPORTED,
                ClaimVerificationStatus.CONTRADICTED,
                ClaimVerificationStatus.INVALID_CITATION,
            }
        )
        unverified_count = sum(
            1
            for r in ordered_results
            if r.verification_status == ClaimVerificationStatus.UNVERIFIED
        )

        if ordered_results and supported_count == len(ordered_results):
            overall = G4VerificationStatus.VERIFIED
        elif supported_count > 0:
            overall = G4VerificationStatus.PARTIALLY_VERIFIED
        else:
            overall = G4VerificationStatus.UNVERIFIED

        return G4VerificationResponse(
            status=overall,
            g3_status=validated_g3.generation_status,
            claim_results=ordered_results,
            supported_claim_count=supported_count,
            rejected_claim_count=rejected_count,
            unverified_claim_count=unverified_count,
        )

    def _fetch_eligible_record(
        self,
        evidence_id: str,
        g2_candidates_by_id: dict[str, object],
    ) -> tuple[EvidenceRecord | None, ClaimVerificationStatus | None, str | None]:
        if evidence_id not in g2_candidates_by_id:
            return (
                None,
                ClaimVerificationStatus.INVALID_CITATION,
                f"Citation {evidence_id!r} is outside the G2 candidate set.",
            )

        g2_cand = g2_candidates_by_id[evidence_id]
        record = self.repo.get_by_evidence_id(evidence_id)
        if record is None:
            return (
                None,
                ClaimVerificationStatus.INVALID_CITATION,
                f"Citation {evidence_id!r} does not exist in repository.",
            )

        if record.verification_status != VerificationStatus.APPROVED:
            return (
                None,
                ClaimVerificationStatus.INVALID_CITATION,
                f"Citation {evidence_id!r} has status {record.verification_status.value}, not APPROVED.",
            )

        if record.evidence_tier not in _ELIGIBLE_TIERS:
            return (
                None,
                ClaimVerificationStatus.INVALID_CITATION,
                f"Citation {evidence_id!r} has ineligible tier {record.evidence_tier.value}.",
            )

        # Edition and source identity consistency against G2 candidate
        if (
            record.source_id != g2_cand.source_id
            or record.edition_tag != g2_cand.edition_tag
            or record.numbering_scheme != g2_cand.numbering_scheme
            or record.corpus_version != g2_cand.corpus_version
        ):
            return (
                None,
                ClaimVerificationStatus.INVALID_CITATION,
                f"Citation {evidence_id!r} edition/corpus identity mismatches G2 candidate.",
            )

        # Corpus currency check
        is_active = self.repo.is_corpus_version_active(record.corpus_version)
        if is_active is None:
            return (
                record,
                ClaimVerificationStatus.UNVERIFIED,
                f"Corpus currency metadata missing/unknown for version {record.corpus_version!r}.",
            )
        if not is_active:
            return (
                None,
                ClaimVerificationStatus.INVALID_CITATION,
                f"Corpus version {record.corpus_version!r} is inactive or superseded.",
            )

        return record, None, None

    def _verify_source_grounded_claim(
        self,
        *,
        claim: GeneratedClaim,
        g2_candidates_by_id: dict[str, object],
    ) -> ClaimVerificationResult:
        verified_citations: list[VerifiedCitation] = []
        rejected_ids: list[str] = []
        reasons: list[str] = []
        currency_unknown = False

        for eid in claim.supporting_evidence_ids:
            record, err_status, err = self._fetch_eligible_record(eid, g2_candidates_by_id)
            if err_status == ClaimVerificationStatus.UNVERIFIED and record is not None:
                currency_unknown = True
                verified_citations.append(_to_verified_citation(record))
                if err:
                    reasons.append(err)
            elif err is not None or record is None:
                rejected_ids.append(eid)
                reasons.append(err or f"Invalid citation {eid!r}.")
            else:
                verified_citations.append(_to_verified_citation(record))

        if rejected_ids or not verified_citations:
            return ClaimVerificationResult(
                claim_id=claim.claim_id,
                claim_text=claim.claim_text,
                claim_type=claim.claim_type,
                verification_status=ClaimVerificationStatus.INVALID_CITATION,
                quotation_status=QuotationCheckStatus.UNVERIFIABLE,
                numeric_status=NumericCheckStatus.UNVERIFIABLE,
                verified_citations=verified_citations,
                rejected_evidence_ids=rejected_ids,
                reasons=reasons or ["No valid citations supplied."],
            )

        # B. Verbatim quotation check (source-language quotes -> original_text; others -> approved_translation or original_text)
        quotes = _extract_quotes(claim.claim_text)
        if not quotes:
            quotation_status = QuotationCheckStatus.NO_QUOTATION
        else:
            all_matched = True
            for q in quotes:
                if _is_source_language_quote(q):
                    matched_q = any(q in cit.original_text for cit in verified_citations)
                else:
                    matched_q = any(
                        (cit.approved_translation is not None and q in cit.approved_translation)
                        or (q in cit.original_text)
                        for cit in verified_citations
                    )
                if not matched_q:
                    all_matched = False
                    break
            if all_matched:
                quotation_status = QuotationCheckStatus.EXACT_MATCH
            else:
                quotation_status = QuotationCheckStatus.MISMATCH
                reasons.append(
                    "Quoted passage does not match cited original_text or approved_translation verbatim."
                )

        # C. Numeric and unit integrity check (never grants SUPPORTED by itself)
        claim_nums = _extract_numbers_and_units(claim.claim_text)
        if not claim_nums:
            numeric_status = NumericCheckStatus.NO_NUMBERS
        else:
            evidence_nums: list[tuple[str, str | None]] = []
            for cit in verified_citations:
                evidence_nums.extend(_extract_numbers_and_units(cit.original_text))
                if cit.approved_translation:
                    evidence_nums.extend(_extract_numbers_and_units(cit.approved_translation))

            all_nums_supported = True
            for c_num, c_unit in claim_nums:
                if c_unit is not None:
                    matched = any(e_num == c_num and e_unit == c_unit for e_num, e_unit in evidence_nums)
                else:
                    matched = any(e_num == c_num for e_num, _ in evidence_nums)
                if not matched:
                    all_nums_supported = False
                    reasons.append(
                        f"Numerical/unit claim '{c_num}{(' ' + c_unit) if c_unit else ''}' is not supported by cited evidence."
                    )
            numeric_status = (
                NumericCheckStatus.MATCHED if all_nums_supported else NumericCheckStatus.UNSUPPORTED
            )

        # D. Conservative contradiction & SUPPORTED classification
        evidence_corpus_text = " ".join(
            f"{cit.original_text} {cit.approved_translation or ''}" for cit in verified_citations
        )
        claim_neg = bool(_NEGATION_RE.search(claim.claim_text))
        evidence_neg = bool(_NEGATION_RE.search(evidence_corpus_text))
        claim_ambig = bool(_AMBIGUITY_RE.search(claim.claim_text)) or bool(
            _AMBIGUITY_RE.search(evidence_corpus_text)
        )
        claim_tokens = _content_tokens(claim.claim_text)
        evidence_tokens = _content_tokens(evidence_corpus_text)
        overlap = claim_tokens & evidence_tokens
        extra_non_quote_tokens = _strip_quotes_and_attribution(claim.claim_text)

        if quotation_status == QuotationCheckStatus.MISMATCH:
            status = ClaimVerificationStatus.UNSUPPORTED
        elif numeric_status == NumericCheckStatus.UNSUPPORTED:
            status = ClaimVerificationStatus.UNSUPPORTED
        elif currency_unknown:
            status = ClaimVerificationStatus.UNVERIFIED
        elif len(overlap) >= 2 and (claim_neg != evidence_neg) and not claim_ambig:
            status = ClaimVerificationStatus.CONTRADICTED
            reasons.append("Clear negation polarity conflict detected on shared evidence terms.")
        elif quotation_status == QuotationCheckStatus.EXACT_MATCH and not extra_non_quote_tokens:
            # SUPPORTED only when the claim is strictly a verbatim quotation without extra unverified assertions.
            status = ClaimVerificationStatus.SUPPORTED
        else:
            status = ClaimVerificationStatus.UNVERIFIED
            reasons.append(
                "Citation is valid, but deterministic checks cannot establish full semantic entailment."
            )

        return ClaimVerificationResult(
            claim_id=claim.claim_id,
            claim_text=claim.claim_text,
            claim_type=claim.claim_type,
            verification_status=status,
            quotation_status=quotation_status,
            numeric_status=numeric_status,
            verified_citations=verified_citations,
            rejected_evidence_ids=[],
            reasons=reasons,
        )

    def _verify_inference_claim(
        self,
        *,
        claim: GeneratedClaim,
        g2_candidates_by_id: dict[str, object],
        grounded_results: dict[str, ClaimVerificationResult],
    ) -> ClaimVerificationResult:
        verified_citations: list[VerifiedCitation] = []
        rejected_ids: list[str] = []
        reasons: list[str] = []
        has_unsupported_premise = False

        if not claim.supporting_premise_ids:
            return ClaimVerificationResult(
                claim_id=claim.claim_id,
                claim_text=claim.claim_text,
                claim_type=claim.claim_type,
                verification_status=ClaimVerificationStatus.INVALID_CITATION,
                quotation_status=QuotationCheckStatus.NO_QUOTATION,
                numeric_status=NumericCheckStatus.UNVERIFIABLE,
                reasons=["EXPLANATORY_INFERENCE missing supporting_premise_ids."],
            )

        for pid in claim.supporting_premise_ids:
            if pid == claim.claim_id:
                rejected_ids.append(pid)
                reasons.append("EXPLANATORY_INFERENCE cannot cite itself.")
                continue

            if pid in grounded_results:
                premise_res = grounded_results[pid]
                verified_citations.extend(premise_res.verified_citations)
                if premise_res.verification_status in {
                    ClaimVerificationStatus.UNSUPPORTED,
                    ClaimVerificationStatus.CONTRADICTED,
                    ClaimVerificationStatus.INVALID_CITATION,
                }:
                    has_unsupported_premise = True
                    reasons.append(
                        f"Inference depends on rejected premise claim {pid!r} "
                        f"({premise_res.verification_status.value})."
                    )
            else:
                record, err_status, err = self._fetch_eligible_record(pid, g2_candidates_by_id)
                if err_status == ClaimVerificationStatus.UNVERIFIED and record is not None:
                    verified_citations.append(_to_verified_citation(record))
                    if err:
                        reasons.append(err)
                elif err is not None or record is None:
                    rejected_ids.append(pid)
                    reasons.append(err or f"Invalid premise {pid!r}.")
                else:
                    verified_citations.append(_to_verified_citation(record))

        if rejected_ids:
            return ClaimVerificationResult(
                claim_id=claim.claim_id,
                claim_text=claim.claim_text,
                claim_type=claim.claim_type,
                verification_status=ClaimVerificationStatus.INVALID_CITATION,
                quotation_status=QuotationCheckStatus.NO_QUOTATION,
                numeric_status=NumericCheckStatus.UNVERIFIABLE,
                verified_citations=verified_citations,
                rejected_evidence_ids=rejected_ids,
                reasons=reasons,
            )

        if has_unsupported_premise:
            return ClaimVerificationResult(
                claim_id=claim.claim_id,
                claim_text=claim.claim_text,
                claim_type=claim.claim_type,
                verification_status=ClaimVerificationStatus.UNSUPPORTED,
                quotation_status=QuotationCheckStatus.NO_QUOTATION,
                numeric_status=NumericCheckStatus.UNVERIFIABLE,
                verified_citations=verified_citations,
                reasons=reasons,
            )

        # Valid premises exist, but model Yukti inference is never labeled as a direct classical quotation
        # and deterministic G4 cannot prove semantic entailment -> conservatively UNVERIFIED.
        return ClaimVerificationResult(
            claim_id=claim.claim_id,
            claim_text=claim.claim_text,
            claim_type=claim.claim_type,
            verification_status=ClaimVerificationStatus.UNVERIFIED,
            quotation_status=QuotationCheckStatus.NO_QUOTATION,
            numeric_status=NumericCheckStatus.NO_NUMBERS,
            verified_citations=verified_citations,
            reasons=[
                "Valid inference premises verified; deterministic G4 preserves EXPLANATORY_INFERENCE as UNVERIFIED."
            ],
        )
