"""Read-only validator for draft AyurPramana collation worksheets and manifests.

IMPORTANT:
- Strictly read-only: never modifies worksheets, manifests, or databases.
- Draft-format validation ONLY; does NOT constitute scholarly or licensing approval.
- Never auto-approves evidence, generates canonical references, or activates corpus versions.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.schemas.evidence import build_evidence_id, validate_evidence_segment  # noqa: E402

_ALLOWED_FINAL_STATUSES = frozenset({"NOT_REVIEWED", "NEEDS_CORRECTION", "VERIFIED", "REJECTED"})


def _is_valid_human_label(value: str) -> bool:
    """Validate a human-readable draft label without enforcing machine ID regex."""
    return bool(value) and not any(ord(ch) < 32 for ch in value)


def validate_collation_worksheet(
    data: dict[str, Any],
    *,
    corpus_version: str = "DRAFT_V0",
    numbering_scheme: str = "STHANA_ADHYAYA_SHLOKA",
) -> dict[str, Any]:
    """Validate draft collation worksheet records without mutating input data."""
    records = data.get("records")
    if not isinstance(records, list):
        raise ValueError("Worksheet JSON must contain a 'records' list.")

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    seen_evidence_ids: set[str] = set()
    seen_canonical_refs: set[str] = set()
    seen_draft_locators: set[tuple[str, str, str, str]] = set()

    all_known_refs: set[str] = set()
    for rec in records:
        if isinstance(rec, dict):
            for key in ("canonical_passage_ref", "source_locator", "printed_locator_candidate"):
                val = str(rec.get(key) or "").strip()
                if val:
                    all_known_refs.add(val)

    missing_sanskrit_count = 0
    pending_normalized_locator_count = 0
    pending_canonical_ref_count = 0
    valid_draft_format_count = 0
    normalized_ready_count = 0

    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            errors.append({"index": idx, "code": "INVALID_RECORD_TYPE", "detail": "Record must be an object."})
            continue

        work_id = str(rec.get("work_id") or "").strip()
        edition_id = str(rec.get("edition_id") or "").strip()
        chapter_ref = str(rec.get("chapter_ref") or "").strip()
        printed_locator = str(rec.get("printed_locator_candidate") or "").strip()
        normalized_locator = str(rec.get("source_locator") or "").strip()
        canonical_ref = str(rec.get("canonical_passage_ref") or "").strip()
        sanskrit = str(rec.get("sanskrit_transcription") or "").strip()
        parent_ref = rec.get("parent_passage_ref")
        final_status = str(rec.get("final_status") or "NOT_REVIEWED").strip()

        rec_has_error = False

        # 1. Source & edition IDs
        if not work_id:
            errors.append({"index": idx, "code": "MISSING_SOURCE_ID", "detail": "work_id is empty."})
            rec_has_error = True
        else:
            try:
                validate_evidence_segment(work_id, "source_id")
            except ValueError as exc:
                errors.append({"index": idx, "code": "INVALID_SOURCE_ID", "detail": str(exc)})
                rec_has_error = True

        if not edition_id:
            errors.append({"index": idx, "code": "MISSING_EDITION_ID", "detail": "edition_id is empty."})
            rec_has_error = True
        else:
            try:
                validate_evidence_segment(edition_id, "edition_tag")
            except ValueError as exc:
                errors.append({"index": idx, "code": "INVALID_EDITION_ID", "detail": str(exc)})
                rec_has_error = True

        # 2. Chapter reference (contextualizes draft printed locators)
        if not chapter_ref:
            warnings.append(
                {
                    "index": idx,
                    "code": "MISSING_CHAPTER_REF",
                    "detail": "chapter_ref is empty; draft locator context is incomplete.",
                }
            )

        # 3. Human-readable printed locator candidate (spaces allowed, e.g. 'verse 1')
        if not printed_locator:
            errors.append(
                {
                    "index": idx,
                    "code": "MISSING_PRINTED_LOCATOR",
                    "detail": "printed_locator_candidate is empty.",
                }
            )
            rec_has_error = True
        elif not _is_valid_human_label(printed_locator):
            errors.append(
                {
                    "index": idx,
                    "code": "INVALID_PRINTED_LOCATOR",
                    "detail": f"printed_locator_candidate contains invalid control characters: {printed_locator!r}.",
                }
            )
            rec_has_error = True
        else:
            draft_key = (work_id, edition_id, chapter_ref, printed_locator)
            if draft_key in seen_draft_locators:
                errors.append(
                    {
                        "index": idx,
                        "code": "DUPLICATE_DRAFT_LOCATOR_IN_CHAPTER",
                        "detail": (
                            f"Duplicate printed_locator_candidate {printed_locator!r} "
                            f"within ({work_id}, {edition_id}, {chapter_ref!r})."
                        ),
                    }
                )
                rec_has_error = True
            else:
                seen_draft_locators.add(draft_key)

        # 4. Final normalized source_locator (if available; never derived from printed_locator_candidate)
        normalized_locator_valid = False
        if not normalized_locator:
            pending_normalized_locator_count += 1
            warnings.append(
                {
                    "index": idx,
                    "code": "PENDING_NORMALIZED_LOCATOR",
                    "detail": "source_locator is not yet assigned (pending scholarly/collation normalization).",
                }
            )
        else:
            try:
                validate_evidence_segment(normalized_locator, "source_locator")
                normalized_locator_valid = True
            except ValueError as exc:
                errors.append({"index": idx, "code": "INVALID_NORMALIZED_LOCATOR", "detail": str(exc)})
                rec_has_error = True

        # 5. Canonical passage reference (if available; never auto-generated)
        if not canonical_ref:
            pending_canonical_ref_count += 1
            warnings.append(
                {
                    "index": idx,
                    "code": "PENDING_CANONICAL_REF",
                    "detail": "canonical_passage_ref is not yet assigned (pending scholarly verification).",
                }
            )
        elif canonical_ref in seen_canonical_refs:
            errors.append(
                {
                    "index": idx,
                    "code": "DUPLICATE_CANONICAL_REF",
                    "detail": f"Duplicate canonical_passage_ref {canonical_ref!r}.",
                }
            )
            rec_has_error = True
        else:
            seen_canonical_refs.add(canonical_ref)

        # 6. Evidence ID uniqueness check (only when normalized source_locator is present & valid)
        if not rec_has_error and normalized_locator_valid:
            eid = build_evidence_id(
                source_id=work_id,
                edition_tag=edition_id,
                numbering_scheme=numbering_scheme,
                source_locator=normalized_locator,
                corpus_version=corpus_version,
            )
            if eid in seen_evidence_ids:
                errors.append({"index": idx, "code": "DUPLICATE_EVIDENCE_ID", "detail": eid})
                rec_has_error = True
            else:
                seen_evidence_ids.add(eid)
                normalized_ready_count += 1

        # 7. Parent passage reference (if present)
        if parent_ref is not None and str(parent_ref).strip():
            parent_clean = str(parent_ref).strip()
            if parent_clean not in all_known_refs:
                errors.append(
                    {
                        "index": idx,
                        "code": "BROKEN_PARENT_REF",
                        "detail": f"parent_passage_ref {parent_clean!r} not found in worksheet.",
                    }
                )
                rec_has_error = True

        # 8. Sanskrit transcription (reported independently; never blocks draft format check)
        if not sanskrit:
            missing_sanskrit_count += 1
            warnings.append(
                {
                    "index": idx,
                    "code": "MISSING_SANSKRIT_TRANSCRIPTION",
                    "detail": "sanskrit_transcription is empty (awaiting human collation).",
                }
            )

        # 9. Review status enum check
        if final_status not in _ALLOWED_FINAL_STATUSES:
            errors.append(
                {
                    "index": idx,
                    "code": "UNSUPPORTED_STATUS",
                    "detail": f"Unsupported final_status {final_status!r}.",
                }
            )
            rec_has_error = True

        if not rec_has_error:
            valid_draft_format_count += 1

    return {
        "validation_scope": "DRAFT_FORMAT_ONLY",
        "read_only": True,
        "scholarly_approval_granted": False,
        "worksheet_status": data.get("status", "UNKNOWN"),
        "total_records": len(records),
        "valid_draft_format_count": valid_draft_format_count,
        "normalized_ready_count": normalized_ready_count,
        "pending_normalized_locator_count": pending_normalized_locator_count,
        "pending_canonical_ref_count": pending_canonical_ref_count,
        "missing_sanskrit_count": missing_sanskrit_count,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings_sample": warnings[:10],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only validator for draft AyurPramana collation worksheets.")
    parser.add_argument("--worksheet", required=True, help="Path to collation worksheet JSON.")
    parser.add_argument(
        "--fail-on-error",
        action="store_true",
        help="Return non-zero exit code (1) if validation errors exist.",
    )
    args = parser.parse_args(argv)

    raw = json.loads(Path(args.worksheet).read_text(encoding="utf-8"))
    report = validate_collation_worksheet(raw)
    print(json.dumps(report, indent=2))
    if args.fail_on_error and report["error_count"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
