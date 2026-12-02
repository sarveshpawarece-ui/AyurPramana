"""Tests for G4 Claim & Citation Verification Engine.

Uses synthetic technical fixtures and temporary/in-memory databases ONLY.
"""

import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db.database import get_connection  # noqa: E402
from app.db.schema import init_db  # noqa: E402
from app.repositories.evidence_repo import EvidenceRepository  # noqa: E402
from app.schemas.evidence import (  # noqa: E402
    ApprovalRequest,
    EvidenceCreate,
    EvidenceTier,
    LicenceInfo,
    LicenceStatus,
    ProvenanceInfo,
    VerificationStatus,
)
from app.schemas.generation import (  # noqa: E402
    ClaimType,
    G3GenerationResponse,
    GeneratedClaim,
    GenerationStatus,
)
from app.schemas.retrieval import (  # noqa: E402
    RetrievalSearchResponse,
    RetrievalStatus,
    RetrievedEvidenceCandidate,
)
from app.schemas.verification import (  # noqa: E402
    ClaimVerificationStatus,
    G4VerificationStatus,
    NumericCheckStatus,
    QuotationCheckStatus,
)
from app.services.verification import G4VerificationService  # noqa: E402


def _seed_db() -> tuple[sqlite3.Connection, EvidenceRepository, dict[str, str]]:
    conn = get_connection(":memory:")
    init_db(conn)
    repo = EvidenceRepository(conn)
    repo.register_corpus_version(
        version_id="TEST_V1",
        manifest_hash="a" * 64,
        is_active=True,
        approved_by="qa",
    )
    repo.register_source_and_edition(
        source_id="TEST_SRC",
        source_title="Synthetic Technical Source",
        author="test_author",
        edition_tag="TEST_ED",
        numbering_scheme="TEST_SCH",
        licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
        source_location=None,
        checksum="b" * 64,
    )

    def add(loc: str, text: str, trans: str, tier=EvidenceTier.T1, status=VerificationStatus.APPROVED, premises=None) -> str:
        rec = repo.insert_draft(
            EvidenceCreate(
                canonical_passage_ref=f"TEST:{loc}",
                source_id="TEST_SRC",
                source_title="Synthetic Technical Source",
                author="test_author",
                edition_tag="TEST_ED",
                numbering_scheme="TEST_SCH",
                source_locator=loc,
                corpus_version="TEST_V1",
                language="mixed",
                original_text=text,
                approved_translation=trans,
                evidence_tier=tier,
                licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
                provenance=ProvenanceInfo(
                    extraction_method="synthetic",
                    source_checksum="b" * 64,
                    ingested_at=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
                    ingested_by="ing1",
                ),
                supporting_premise_ids=premises or [],
            )
        )
        if status == VerificationStatus.APPROVED:
            repo.approve_record(
                rec.evidence_id,
                ApprovalRequest(
                    reviewer_id="rev2",
                    reviewed_at=datetime(2026, 11, 29, 13, 0, tzinfo=timezone.utc),
                ),
            )
        elif status == VerificationStatus.DEPRECATED:
            repo.deprecate_record(rec.evidence_id)
        return rec.evidence_id

    eid_ok = add("L_OK", "अग्निः मूलम् ।", "Synthetic text allows 5 mg for 3 days.")
    eid_neg = add("L_NEG", "अग्निः न मूलम् ।", "Synthetic herb is not recommended for fever.")
    eid_draft = add("L_DRAFT", "Draft passage", "Draft text", status=VerificationStatus.DRAFT)
    eid_dep = add("L_DEP", "Deprecated passage", "Deprecated text", status=VerificationStatus.DEPRECATED)
    eid_t5 = add("L_T5", "Inference passage", "Inference text", tier=EvidenceTier.T5, premises=[eid_ok])
    eid_outside = add("L_OUTSIDE", "Outside G2 passage", "Outside text")

    ids = {
        "ok": eid_ok,
        "neg": eid_neg,
        "draft": eid_draft,
        "dep": eid_dep,
        "t5": eid_t5,
        "outside": eid_outside,
    }
    return conn, repo, ids


def _g2_with(repo: EvidenceRepository, *eids: str) -> RetrievalSearchResponse:
    cands = []
    for eid in eids:
        rec = repo.get_by_evidence_id(eid)
        assert rec is not None
        cands.append(
            RetrievedEvidenceCandidate(
                evidence_id=rec.evidence_id,
                canonical_passage_ref=rec.canonical_passage_ref,
                source_id=rec.source_id,
                source_title=rec.source_title,
                author=rec.author,
                edition_tag=rec.edition_tag,
                numbering_scheme=rec.numbering_scheme,
                source_locator=rec.source_locator,
                corpus_version=rec.corpus_version,
                language=rec.language,
                original_text=rec.original_text,
                approved_translation=rec.approved_translation,
                evidence_tier=rec.evidence_tier,
                verification_status=rec.verification_status,
                licence=rec.licence,
                source_location=rec.source_location,
            )
        )
    return RetrievalSearchResponse(
        status=RetrievalStatus.RETRIEVED,
        query="synthetic",
        normalized_query='"synthetic"',
        candidate_count=len(cands),
        candidates=cands,
        message="ok",
    )


def _g3_with(*claims: GeneratedClaim) -> G3GenerationResponse:
    return G3GenerationResponse(
        generation_status=GenerationStatus.GENERATED,
        answer="Synthetic generated answer.",
        claims=list(claims),
        model_id="mock",
        prompt_version="v1",
        g2_status=RetrievalStatus.RETRIEVED,
    )


def test_valid_citation_exact_quote_and_supported_numeric() -> None:
    conn, repo, ids = _seed_db()
    g2 = _g2_with(repo, ids["ok"])
    # Pure verbatim quotation -> SUPPORTED
    g3_quote = _g3_with(
        GeneratedClaim(
            claim_id="C1",
            claim_text='Passage states "अग्निः मूलम् ।"',
            claim_type=ClaimType.SOURCE_GROUNDED,
            supporting_evidence_ids=[ids["ok"]],
        )
    )
    res = G4VerificationService(repo).verify(g3_quote, g2)
    assert res.status == G4VerificationStatus.VERIFIED
    assert res.supported_claim_count == 1
    cr = res.claim_results[0]
    assert cr.verification_status == ClaimVerificationStatus.SUPPORTED
    assert cr.quotation_status == QuotationCheckStatus.EXACT_MATCH
    assert cr.numeric_status == NumericCheckStatus.NO_NUMBERS
    assert cr.verified_citations[0].original_text == "अग्निः मूलम् ।"

    # Matching numeric token with surrounding interpretation -> numeric_status=MATCHED, overall UNVERIFIED
    g3_num = _g3_with(
        GeneratedClaim(
            claim_id="C2",
            claim_text="Synthetic text allows 5 mg for 3 days.",
            claim_type=ClaimType.SOURCE_GROUNDED,
            supporting_evidence_ids=[ids["ok"]],
        )
    )
    res_num = G4VerificationService(repo).verify(g3_num, g2)
    assert res_num.claim_results[0].numeric_status == NumericCheckStatus.MATCHED
    assert res_num.claim_results[0].verification_status == ClaimVerificationStatus.UNVERIFIED
    conn.close()


def test_unknown_draft_deprecated_t5_and_outside_g2_citations_rejected() -> None:
    conn, repo, ids = _seed_db()
    g2 = _g2_with(repo, ids["ok"], ids["draft"], ids["dep"], ids["t5"])
    for bad_key, bad_id in [
        ("unknown", "UNKNOWN_EID"),
        ("draft", ids["draft"]),
        ("dep", ids["dep"]),
        ("t5", ids["t5"]),
        ("outside", ids["outside"]),
    ]:
        g3 = _g3_with(
            GeneratedClaim(
                claim_id="C1",
                claim_text=f"Claim citing {bad_key}.",
                claim_type=ClaimType.SOURCE_GROUNDED,
                supporting_evidence_ids=[bad_id],
            )
        )
        res = G4VerificationService(repo).verify(g3, g2)
        assert res.claim_results[0].verification_status == ClaimVerificationStatus.INVALID_CITATION
        assert bad_id in res.claim_results[0].rejected_evidence_ids
    conn.close()


def test_altered_quotation_missing_quote_and_numeric_unit_checks() -> None:
    conn, repo, ids = _seed_db()
    g2 = _g2_with(repo, ids["ok"])

    # Altered quotation -> UNSUPPORTED
    g3_bad_quote = _g3_with(
        GeneratedClaim(
            claim_id="C1",
            claim_text='Passage states "अग्निः न मूलम् ।".',
            claim_type=ClaimType.SOURCE_GROUNDED,
            supporting_evidence_ids=[ids["ok"]],
        )
    )
    r_bad_q = G4VerificationService(repo).verify(g3_bad_quote, g2)
    assert r_bad_q.claim_results[0].quotation_status == QuotationCheckStatus.MISMATCH
    assert r_bad_q.claim_results[0].verification_status == ClaimVerificationStatus.UNSUPPORTED

    # Unsupported number / wrong unit -> UNSUPPORTED
    g3_bad_num = _g3_with(
        GeneratedClaim(
            claim_id="C1",
            claim_text="Synthetic text allows 10 mg for 3 days.",
            claim_type=ClaimType.SOURCE_GROUNDED,
            supporting_evidence_ids=[ids["ok"]],
        )
    )
    r_bad_n = G4VerificationService(repo).verify(g3_bad_num, g2)
    assert r_bad_n.claim_results[0].numeric_status == NumericCheckStatus.UNSUPPORTED
    assert r_bad_n.claim_results[0].verification_status == ClaimVerificationStatus.UNSUPPORTED

    g3_bad_unit = _g3_with(
        GeneratedClaim(
            claim_id="C1",
            claim_text="Synthetic text allows 5 kg.",
            claim_type=ClaimType.SOURCE_GROUNDED,
            supporting_evidence_ids=[ids["ok"]],
        )
    )
    assert G4VerificationService(repo).verify(g3_bad_unit, g2).claim_results[0].verification_status == ClaimVerificationStatus.UNSUPPORTED

    # Missing quotation & low lexical overlap -> UNVERIFIED (not SUPPORTED)
    g3_unver = _g3_with(
        GeneratedClaim(
            claim_id="C1",
            claim_text="Completely paraphrased statement without matching words.",
            claim_type=ClaimType.SOURCE_GROUNDED,
            supporting_evidence_ids=[ids["ok"]],
        )
    )
    r_unver = G4VerificationService(repo).verify(g3_unver, g2)
    assert r_unver.claim_results[0].quotation_status == QuotationCheckStatus.NO_QUOTATION
    assert r_unver.claim_results[0].verification_status == ClaimVerificationStatus.UNVERIFIED
    conn.close()


def test_contradicted_inference_premises_and_mixed_claims() -> None:
    conn, repo, ids = _seed_db()
    g2 = _g2_with(repo, ids["ok"], ids["neg"])

    # Contradiction (positive claim vs negative evidence) + valid inference + invalid inference
    g3_mixed = _g3_with(
        GeneratedClaim(
            claim_id="C_OK",
            claim_text='Exact "अग्निः मूलम् ।"',
            claim_type=ClaimType.SOURCE_GROUNDED,
            supporting_evidence_ids=[ids["ok"]],
        ),
        GeneratedClaim(
            claim_id="C_CONTRA",
            claim_text="Synthetic herb is recommended for fever.",
            claim_type=ClaimType.SOURCE_GROUNDED,
            supporting_evidence_ids=[ids["neg"]],
        ),
        GeneratedClaim(
            claim_id="C_INF_OK",
            claim_text="Explanatory inference from C_OK.",
            claim_type=ClaimType.EXPLANATORY_INFERENCE,
            supporting_premise_ids=["C_OK"],
        ),
        GeneratedClaim(
            claim_id="C_INF_BAD",
            claim_text="Inference citing unknown premise.",
            claim_type=ClaimType.EXPLANATORY_INFERENCE,
            supporting_premise_ids=["UNKNOWN_PREMISE"],
        ),
        GeneratedClaim(
            claim_id="C_INF_OUT",
            claim_text="Inference citing outside G2 candidate set.",
            claim_type=ClaimType.EXPLANATORY_INFERENCE,
            supporting_premise_ids=[ids["outside"]],
        ),
    )
    res = G4VerificationService(repo).verify(g3_mixed, g2)
    assert res.status == G4VerificationStatus.PARTIALLY_VERIFIED
    by_id = {r.claim_id: r for r in res.claim_results}
    assert by_id["C_OK"].verification_status == ClaimVerificationStatus.SUPPORTED
    assert by_id["C_CONTRA"].verification_status == ClaimVerificationStatus.CONTRADICTED
    assert by_id["C_INF_OK"].verification_status == ClaimVerificationStatus.UNVERIFIED
    assert by_id["C_INF_BAD"].verification_status == ClaimVerificationStatus.INVALID_CITATION
    assert by_id["C_INF_OUT"].verification_status == ClaimVerificationStatus.INVALID_CITATION

    # Original text in DB remains untouched
    assert repo.get_by_evidence_id(ids["ok"]).original_text == "अग्निः मूलम् ।"

    # Defensive check: inference with missing premises (bypassing G3 constructor via model_construct)
    g3_empty_prem = G3GenerationResponse.model_construct(
        generation_status=GenerationStatus.GENERATED,
        answer="Synthetic generated answer.",
        claims=[
            GeneratedClaim.model_construct(
                claim_id="C_INF_EMPTY",
                claim_text="Missing premises.",
                claim_type=ClaimType.EXPLANATORY_INFERENCE,
                supporting_evidence_ids=[],
                supporting_premise_ids=[],
                resolved_evidence_tiers={},
            )
        ],
        reasoning_summary=None,
        abstention_reason=None,
        error_detail=None,
        model_id="mock",
        prompt_version="v1",
        g2_status=RetrievalStatus.RETRIEVED,
    )
    res_empty_prem = G4VerificationService(repo).verify(g3_empty_prem, g2)
    assert res_empty_prem.claim_results[0].verification_status == ClaimVerificationStatus.INVALID_CITATION
    conn.close()


def test_hardened_classification_overlap_surrounding_claim_ambiguous_neg_and_cascade() -> None:
    conn, repo, ids = _seed_db()
    g2 = _g2_with(repo, ids["ok"], ids["neg"])

    # 1. High lexical overlap (>=50%) without pure verbatim quote -> UNVERIFIED (not SUPPORTED)
    g3_overlap = _g3_with(
        GeneratedClaim(
            claim_id="C_OVERLAP",
            claim_text="Synthetic text allows for days.",
            claim_type=ClaimType.SOURCE_GROUNDED,
            supporting_evidence_ids=[ids["ok"]],
        )
    )
    assert G4VerificationService(repo).verify(g3_overlap, g2).claim_results[0].verification_status == ClaimVerificationStatus.UNVERIFIED

    # 2. Exact quotation with unsupported surrounding assertion -> EXACT_MATCH but UNVERIFIED
    g3_surround = _g3_with(
        GeneratedClaim(
            claim_id="C_SURROUND",
            claim_text='Therefore cure is guaranteed because "अग्निः मूलम् ।"',
            claim_type=ClaimType.SOURCE_GROUNDED,
            supporting_evidence_ids=[ids["ok"]],
        )
    )
    r_sur = G4VerificationService(repo).verify(g3_surround, g2).claim_results[0]
    assert r_sur.quotation_status == QuotationCheckStatus.EXACT_MATCH
    assert r_sur.verification_status == ClaimVerificationStatus.UNVERIFIED

    # 3. Ambiguous negation ("may") -> UNVERIFIED (not CONTRADICTED)
    g3_ambig = _g3_with(
        GeneratedClaim(
            claim_id="C_AMBIG",
            claim_text="Synthetic herb may be recommended for fever.",
            claim_type=ClaimType.SOURCE_GROUNDED,
            supporting_evidence_ids=[ids["neg"]],
        )
    )
    assert G4VerificationService(repo).verify(g3_ambig, g2).claim_results[0].verification_status == ClaimVerificationStatus.UNVERIFIED

    # 4. Inference premise cascade when premise is UNSUPPORTED (altered quote)
    g3_cascade = _g3_with(
        GeneratedClaim(
            claim_id="C_BAD",
            claim_text='Passage states "अग्निः न मूलम् ।"',
            claim_type=ClaimType.SOURCE_GROUNDED,
            supporting_evidence_ids=[ids["ok"]],
        ),
        GeneratedClaim(
            claim_id="C_INF_DEP",
            claim_text="Inference depending on C_BAD.",
            claim_type=ClaimType.EXPLANATORY_INFERENCE,
            supporting_premise_ids=["C_BAD"],
        ),
    )
    r_cas = G4VerificationService(repo).verify(g3_cascade, g2)
    by_id = {r.claim_id: r for r in r_cas.claim_results}
    assert by_id["C_BAD"].verification_status == ClaimVerificationStatus.UNSUPPORTED
    assert by_id["C_INF_DEP"].verification_status == ClaimVerificationStatus.UNSUPPORTED
    conn.close()


def test_corpus_currency_inactive_missing_and_edition_mismatch() -> None:
    conn, repo, ids = _seed_db()
    g2 = _g2_with(repo, ids["ok"])
    g3 = _g3_with(
        GeneratedClaim(
            claim_id="C1",
            claim_text='Passage states "अग्निः मूलम् ।"',
            claim_type=ClaimType.SOURCE_GROUNDED,
            supporting_evidence_ids=[ids["ok"]],
        )
    )

    # Edition mismatch between G2 candidate and DB record -> INVALID_CITATION
    g2_mismatch = g2.model_copy(
        update={
            "candidates": [g2.candidates[0].model_copy(update={"edition_tag": "OTHER_ED"})]
        }
    )
    assert G4VerificationService(repo).verify(g3, g2_mismatch).claim_results[0].verification_status == ClaimVerificationStatus.INVALID_CITATION

    # Inactive/superseded corpus version -> INVALID_CITATION
    with conn:
        conn.execute("UPDATE corpus_versions SET is_active = 0 WHERE version_id = 'TEST_V1'")
    assert G4VerificationService(repo).verify(g3, g2).claim_results[0].verification_status == ClaimVerificationStatus.INVALID_CITATION

    # Missing/unknown corpus currency metadata -> UNVERIFIED
    class _MissingCurrencyRepo(EvidenceRepository):
        def is_corpus_version_active(self, version_id: str) -> bool | None:
            return None

    res_missing = G4VerificationService(_MissingCurrencyRepo(conn)).verify(g3, g2)
    assert res_missing.claim_results[0].verification_status == ClaimVerificationStatus.UNVERIFIED
    conn.close()


def test_repo_failure_and_malformed_g3_return_verification_error() -> None:
    conn, repo, ids = _seed_db()
    g2 = _g2_with(repo, ids["ok"])
    g3 = _g3_with(
        GeneratedClaim(
            claim_id="C1",
            claim_text='Passage "अग्निः मूलम् ।"',
            claim_type=ClaimType.SOURCE_GROUNDED,
            supporting_evidence_ids=[ids["ok"]],
        )
    )

    # Malformed G3 dict
    res_malformed = G4VerificationService(repo).verify({"bad": "shape"}, g2)
    assert res_malformed.status == G4VerificationStatus.VERIFICATION_ERROR

    # Repository failure (closed connection) -> VERIFICATION_ERROR, never SUPPORTED
    conn.close()
    res_err = G4VerificationService(repo).verify(g3, g2)
    assert res_err.status == G4VerificationStatus.VERIFICATION_ERROR
    assert res_err.supported_claim_count == 0
