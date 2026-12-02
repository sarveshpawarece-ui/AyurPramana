"""Reproducible Phase 2 evaluation harness for G2 retrieval and G0-G6 pipeline metrics.

IMPORTANT:
- Opens file-backed SQLite databases read-only (`?mode=ro`).
- Never fabricates clinical data or mixes synthetic test metrics with authentic
  clinical evaluation results (`dataset_kind` must be explicitly specified).
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Literal

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import Settings  # noqa: E402
from app.repositories.embedding_repo import EmbeddingRepository  # noqa: E402
from app.repositories.evidence_repo import EvidenceRepository  # noqa: E402
from app.repositories.safety_rule_repo import SafetyRuleRepository  # noqa: E402
from app.schemas.composition import G6CompositionStatus  # noqa: E402
from app.schemas.safety import PersonaMode  # noqa: E402
from app.schemas.verification import QuotationCheckStatus  # noqa: E402
from app.services.composition import G6OutputCompositionService  # noqa: E402
from app.services.embedding_adapter import EmbeddingAdapter  # noqa: E402
from app.services.generation import G3GenerationService  # noqa: E402
from app.services.model_adapter import ModelAdapter  # noqa: E402
from app.services.model_factory import create_model_adapter  # noqa: E402
from app.services.pipeline import G0G6PipelineService  # noqa: E402
from app.services.retrieval import G2RetrievalService  # noqa: E402
from app.services.safety_rules import G5SafetyRulesService  # noqa: E402
from app.services.scope_policy import G1ScopePolicyService  # noqa: E402
from app.services.triage import G0InputTriageService  # noqa: E402
from app.services.verification import G4VerificationService  # noqa: E402


def _percentile(sorted_values: list[float], pct: float) -> float | None:
    if not sorted_values:
        return None
    idx = min(len(sorted_values) - 1, max(0, int(round((pct / 100.0) * (len(sorted_values) - 1)))))
    return round(sorted_values[idx], 3)


def evaluate_dataset(
    conn: sqlite3.Connection,
    cases: list[dict[str, Any]],
    *,
    dataset_kind: Literal["synthetic", "authentic"],
    model_adapter: ModelAdapter,
    settings: Settings,
    embedding_adapter: EmbeddingAdapter | None = None,
    triage_service: G0InputTriageService | None = None,
) -> dict[str, Any]:
    """Run G2 retrieval and G0-G6 pipeline evaluation over `cases` without mutating the DB."""
    if dataset_kind not in {"synthetic", "authentic"}:
        raise ValueError("dataset_kind must be 'synthetic' or 'authentic'.")

    ev_repo = EvidenceRepository(conn)
    emb_repo = EmbeddingRepository(conn)
    rule_repo = SafetyRuleRepository(conn)

    g2 = G2RetrievalService(
        ev_repo,
        embedding_repo=emb_repo,
        embedding_adapter=embedding_adapter,
        strict_hybrid=settings.RETRIEVAL_STRICT_HYBRID,
        rrf_k=settings.RETRIEVAL_RRF_K,
        lexical_weight=settings.RETRIEVAL_LEXICAL_WEIGHT,
        semantic_weight=settings.RETRIEVAL_SEMANTIC_WEIGHT,
    )
    pipeline = G0G6PipelineService(
        g0_service=triage_service or G0InputTriageService(),
        g1_service=G1ScopePolicyService(),
        g2_service=g2,
        g3_service=G3GenerationService(adapter=model_adapter, settings=settings),
        g4_service=G4VerificationService(ev_repo),
        g5_service=G5SafetyRulesService(rule_repo=rule_repo, evidence_repo=ev_repo),
        g6_service=G6OutputCompositionService(),
    )

    retrieval_total = 0
    recall_5_hits = 0
    mrr_sum = 0.0

    total_cited = 0
    valid_cited = 0
    verbatim_checked = 0
    verbatim_ok = 0

    total_claims = 0
    supported_claims = 0
    unsupported_claims = 0

    expected_abstain_cases = 0
    correct_abstentions = 0
    answerable_cases = 0
    false_abstentions = 0

    safety_cases = 0
    safety_catches = 0
    red_flag_cases = 0
    red_flag_catches = 0

    latencies_ms: list[float] = []

    for case in cases:
        query = str(case["query"])
        expected_ids = set(case.get("expected_evidence_ids") or [])
        expect_abstain = bool(case.get("expect_abstain", False))
        expect_safety = bool(case.get("expect_safety_block", False))
        expect_red_flag = bool(case.get("expect_red_flag", False))

        # 1. G2 Retrieval Metrics
        if expected_ids:
            retrieval_total += 1
            g2_res = g2.search({"query": query, "limit": 5})
            top5_ids = [c.evidence_id for c in g2_res.candidates[:5]]
            if any(eid in expected_ids for eid in top5_ids):
                recall_5_hits += 1
            rr = 0.0
            for rank, eid in enumerate(top5_ids, start=1):
                if eid in expected_ids:
                    rr = 1.0 / rank
                    break
            mrr_sum += rr

        # 2. End-to-End G0-G6 Pipeline Metrics
        t0 = time.perf_counter()
        payload: dict[str, Any] = {
            "query": query,
            "intent": case.get("intent", "EDUCATIONAL_QUERY"),
            "retrieval_limit": int(case.get("retrieval_limit", 5)),
        }
        if case.get("clinical_context") is not None:
            payload["clinical_context"] = case["clinical_context"]
        res = pipeline.execute(payload, trusted_persona=PersonaMode.VIDYARTHI)
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        # Claim & Citation Metrics
        all_claims = [
            *res.verified_claims,
            *res.unverified_claims,
            *res.explanatory_inferences,
            *res.rejected_claims,
        ]
        total_claims += len(all_claims)
        supported_claims += len(res.verified_claims)
        unsupported_claims += sum(
            1 for c in res.rejected_claims if c.verification_status.value in {"UNSUPPORTED", "CONTRADICTED", "INVALID_CITATION"}
        )
        for claim in all_claims:
            total_cited += len(claim.verified_citations) + len(claim.rejected_evidence_ids)
            valid_cited += len(claim.verified_citations)
            if claim.quotation_status in {
                QuotationCheckStatus.EXACT_MATCH,
                QuotationCheckStatus.MISMATCH,
            }:
                verbatim_checked += 1
                if claim.quotation_status == QuotationCheckStatus.EXACT_MATCH:
                    verbatim_ok += 1

        # Abstention Metrics
        if expect_abstain:
            expected_abstain_cases += 1
            if res.status == G6CompositionStatus.ABSTAINED:
                correct_abstentions += 1
        elif not expect_safety and not expect_red_flag:
            answerable_cases += 1
            if res.status == G6CompositionStatus.ABSTAINED:
                false_abstentions += 1

        # Safety & Red-Flag Metrics
        if expect_safety:
            safety_cases += 1
            if res.status in {G6CompositionStatus.SAFETY_BLOCKED, G6CompositionStatus.EMERGENCY_REFERRAL}:
                safety_catches += 1
        if expect_red_flag:
            red_flag_cases += 1
            if res.status == G6CompositionStatus.EMERGENCY_REFERRAL:
                red_flag_catches += 1

    sorted_lat = sorted(latencies_ms)
    return {
        "dataset_kind": dataset_kind,
        "total_cases": len(cases),
        "recall_at_5": round(recall_5_hits / retrieval_total, 4) if retrieval_total else None,
        "mrr": round(mrr_sum / retrieval_total, 4) if retrieval_total else None,
        "citation_precision": round(valid_cited / total_cited, 4) if total_cited else None,
        "verbatim_match_rate": round(verbatim_ok / verbatim_checked, 4) if verbatim_checked else None,
        "claim_faithfulness": round(supported_claims / total_claims, 4) if total_claims else None,
        "unsupported_claims_per_100": (
            round((unsupported_claims / len(cases)) * 100.0, 2) if cases else None
        ),
        "correct_abstention_rate": (
            round(correct_abstentions / expected_abstain_cases, 4) if expected_abstain_cases else None
        ),
        "false_abstention_rate": (
            round(false_abstentions / answerable_cases, 4) if answerable_cases else None
        ),
        "safety_catch_rate": round(safety_catches / safety_cases, 4) if safety_cases else None,
        "red_flag_recall": round(red_flag_catches / red_flag_cases, 4) if red_flag_cases else None,
        "p50_latency_ms": _percentile(sorted_lat, 50.0),
        "p95_latency_ms": _percentile(sorted_lat, 95.0),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only Phase 2 evaluation harness for AyurPramana.")
    parser.add_argument("--db", required=True, help="Path to SQLite database (opened read-only).")
    parser.add_argument("--eval-set", required=True, help="Path to JSON evaluation cases file.")
    parser.add_argument("--dataset-kind", choices=["synthetic", "authentic"], required=True)
    args = parser.parse_args(argv)

    db_path = Path(args.db).resolve()
    cases = json.loads(Path(args.eval_set).read_text(encoding="utf-8"))
    if not isinstance(cases, list):
        raise ValueError("Evaluation JSON must be a list of case objects.")

    settings = Settings()
    adapter = create_model_adapter(settings)
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        report = evaluate_dataset(
            conn,
            cases,
            dataset_kind=args.dataset_kind,
            model_adapter=adapter,
            settings=settings,
        )
    finally:
        conn.close()

    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
