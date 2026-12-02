"""Repository for versioned G5 safety-rule storage and approval governance.

SECURITY LIMITATION:
There is no user authentication or role-based access control (RBAC) system yet.
`author_id` and `reviewer_id` are caller-supplied metadata and are NOT
cryptographically authenticated. Verified identity controls and RBAC are
required before production clinical approval workflows.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from datetime import datetime, timezone

from pydantic import TypeAdapter

from app.schemas.evidence import EvidenceTier, VerificationStatus
from app.schemas.safety_rules import (
    ConditionNode,
    SafetyRuleApprovalRequest,
    SafetyRuleApprovalStatus,
    SafetyRuleAction,
    SafetyRuleCategory,
    SafetyRuleCreate,
    SafetyRuleProvenance,
    SafetyRuleRecord,
    validate_condition_depth,
)

_CONDITION_ADAPTER: TypeAdapter[ConditionNode] = TypeAdapter(ConditionNode)
_ELIGIBLE_TIERS = frozenset(
    {
        EvidenceTier.T1.value,
        EvidenceTier.T2.value,
        EvidenceTier.T3.value,
        EvidenceTier.T4.value,
    }
)


class DuplicateSafetyRuleError(ValueError):
    """Raised when attempting to insert a duplicate (rule_id, rule_version)."""


class SafetyRuleNotFoundError(LookupError):
    """Raised when an expected safety-rule record does not exist."""


class SafetyRuleGovernanceError(ValueError):
    """Raised when a safety rule violates evidence, lifecycle, or review governance."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SafetyRuleRepository:
    """Transactional SQLite repository for G5 safety-rule governance."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def _validate_supersession_lineage(
        self,
        *,
        rule_id: str,
        rule_version: int,
        supersedes_rule_pk: int | None,
        current_pk: int | None = None,
    ) -> None:
        if supersedes_rule_pk is None:
            return
        if current_pk is not None and supersedes_rule_pk == current_pk:
            raise SafetyRuleGovernanceError("A rule cannot supersede itself.")
        sup_row = self.conn.execute(
            "SELECT id, rule_id, rule_version FROM safety_rules WHERE id = ?",
            (supersedes_rule_pk,),
        ).fetchone()
        if sup_row is None:
            raise SafetyRuleGovernanceError(
                f"Superseded rule pk={supersedes_rule_pk} does not exist."
            )
        if sup_row["rule_id"] != rule_id:
            raise SafetyRuleGovernanceError(
                "supersedes_rule_pk must reference a prior version of the same rule_id."
            )
        if int(sup_row["rule_version"]) >= rule_version:
            raise SafetyRuleGovernanceError(
                f"supersedes_rule_pk must reference an earlier version (< {rule_version}), got v{sup_row['rule_version']}."
            )

    def create_draft(self, rule: SafetyRuleCreate) -> SafetyRuleRecord:
        """Validate and store a new safety-rule version in DRAFT status."""
        validated = SafetyRuleCreate.model_validate(rule)
        now = _utc_now_iso()
        condition_json = _CONDITION_ADAPTER.dump_json(validated.condition).decode("utf-8")
        provenance_json = validated.provenance.model_dump_json()

        try:
            with self.conn:
                self._validate_supersession_lineage(
                    rule_id=validated.rule_id,
                    rule_version=validated.rule_version,
                    supersedes_rule_pk=validated.supersedes_rule_pk,
                )

                cur = self.conn.execute(
                    """
                    INSERT INTO safety_rules (
                        rule_id, rule_version, supersedes_rule_pk, category,
                        condition_json, action, message, priority,
                        edition_tag, corpus_version, provenance_json,
                        author_id, reviewer_id, approval_status,
                        enabled, is_active, is_synthetic_test_only,
                        created_at, updated_at, approved_at, deprecated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        validated.rule_id,
                        validated.rule_version,
                        validated.supersedes_rule_pk,
                        validated.category.value,
                        condition_json,
                        validated.action.value,
                        validated.message,
                        validated.priority,
                        validated.edition_tag,
                        validated.corpus_version,
                        provenance_json,
                        validated.author_id,
                        None,
                        SafetyRuleApprovalStatus.DRAFT.value,
                        0,
                        0,
                        1 if validated.is_synthetic_test_only else 0,
                        now,
                        now,
                        None,
                        None,
                    ),
                )
                rule_pk = int(cur.lastrowid)
                for evidence_id in validated.evidence_ids:
                    self.conn.execute(
                        """
                        INSERT INTO safety_rule_evidence (rule_pk, evidence_id, attached_at)
                        VALUES (?, ?, ?)
                        """,
                        (rule_pk, evidence_id, now),
                    )
        except sqlite3.IntegrityError as exc:
            msg = str(exc).lower()
            if "unique" in msg:
                raise DuplicateSafetyRuleError(
                    f"Duplicate safety rule version: {validated.rule_id} v{validated.rule_version}"
                ) from exc
            raise SafetyRuleGovernanceError(
                f"Foreign-key or constraint error creating draft rule: {exc}"
            ) from exc

        stored = self.get_rule_by_pk(rule_pk)
        assert stored is not None
        return stored

    def get_rule_by_pk(self, rule_pk: int) -> SafetyRuleRecord | None:
        """Fetch a single safety-rule version by primary key."""
        row = self.conn.execute(
            "SELECT * FROM safety_rules WHERE id = ?",
            (rule_pk,),
        ).fetchone()
        if row is None:
            return None
        return self._row_to_record(row)

    def get_rule_version(self, rule_id: str, rule_version: int) -> SafetyRuleRecord | None:
        """Fetch a specific (rule_id, rule_version) record."""
        row = self.conn.execute(
            "SELECT * FROM safety_rules WHERE rule_id = ? AND rule_version = ?",
            (rule_id, rule_version),
        ).fetchone()
        if row is None:
            return None
        return self._row_to_record(row)

    def list_rule_versions(self, rule_id: str) -> list[SafetyRuleRecord]:
        """List all versions of a rule_id in ascending version order."""
        rows = self.conn.execute(
            "SELECT * FROM safety_rules WHERE rule_id = ? ORDER BY rule_version ASC",
            (rule_id,),
        ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def list_rules(
        self,
        *,
        category: SafetyRuleCategory | None = None,
        approval_status: SafetyRuleApprovalStatus | None = None,
        active_only: bool = False,
    ) -> list[SafetyRuleRecord]:
        """List safety rules filtered by category, approval status, and active flag."""
        clauses: list[str] = []
        params: list[object] = []
        if category is not None:
            clauses.append("category = ?")
            params.append(category.value)
        if approval_status is not None:
            clauses.append("approval_status = ?")
            params.append(approval_status.value)
        if active_only:
            clauses.append("is_active = 1")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.conn.execute(
            f"SELECT * FROM safety_rules {where_sql} ORDER BY priority ASC, rule_id ASC, rule_version DESC",
            tuple(params),
        ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def attach_evidence(
        self, rule_pk: int, evidence_ids: Sequence[str]
    ) -> SafetyRuleRecord:
        """Attach evidence references to an unapproved (DRAFT/EXPERT_REVIEWED) rule."""
        existing = self.get_rule_by_pk(rule_pk)
        if existing is None:
            raise SafetyRuleNotFoundError(f"Safety rule not found: pk={rule_pk}")
        if existing.approval_status not in {
            SafetyRuleApprovalStatus.DRAFT,
            SafetyRuleApprovalStatus.EXPERT_REVIEWED,
        }:
            raise SafetyRuleGovernanceError(
                f"Cannot modify evidence on rule in status {existing.approval_status.value}."
            )
        if not evidence_ids:
            raise SafetyRuleGovernanceError("At least one evidence_id must be provided.")

        now = _utc_now_iso()
        try:
            with self.conn:
                for eid in evidence_ids:
                    self.conn.execute(
                        """
                        INSERT INTO safety_rule_evidence (rule_pk, evidence_id, attached_at)
                        VALUES (?, ?, ?)
                        """,
                        (rule_pk, eid, now),
                    )
                self.conn.execute(
                    "UPDATE safety_rules SET updated_at = ? WHERE id = ?",
                    (now, rule_pk),
                )
        except sqlite3.IntegrityError as exc:
            raise SafetyRuleGovernanceError(
                f"Could not attach evidence reference: {exc}"
            ) from exc

        updated = self.get_rule_by_pk(rule_pk)
        assert updated is not None
        return updated

    def validate_evidence_references(self, rule_pk: int) -> list[str]:
        """Verify that a rule has >= 1 eligible, APPROVED T1-T4 evidence in an active corpus."""
        rule = self.get_rule_by_pk(rule_pk)
        if rule is None:
            raise SafetyRuleNotFoundError(f"Safety rule not found: pk={rule_pk}")

        corpus_row = self.conn.execute(
            "SELECT is_active FROM corpus_versions WHERE version_id = ?",
            (rule.corpus_version,),
        ).fetchone()
        if corpus_row is None or not bool(corpus_row["is_active"]):
            raise SafetyRuleGovernanceError(
                f"Corpus version {rule.corpus_version!r} is missing or inactive."
            )

        rows = self.conn.execute(
            """
            SELECT
                sre.evidence_id,
                er.verification_status,
                er.evidence_tier,
                er.corpus_version,
                se.edition_tag
            FROM safety_rule_evidence sre
            JOIN evidence_records er ON er.evidence_id = sre.evidence_id
            JOIN source_editions se ON se.edition_id = er.edition_id
            WHERE sre.rule_pk = ?
            ORDER BY sre.evidence_id ASC
            """,
            (rule_pk,),
        ).fetchall()

        if not rows:
            raise SafetyRuleGovernanceError(
                "Safety rule requires at least one eligible evidence reference before approval or activation."
            )

        validated_ids: list[str] = []
        for row in rows:
            eid = row["evidence_id"]
            if row["verification_status"] != VerificationStatus.APPROVED.value:
                raise SafetyRuleGovernanceError(
                    f"Evidence {eid!r} has status {row['verification_status']!r}; must be APPROVED."
                )
            if row["evidence_tier"] not in _ELIGIBLE_TIERS:
                raise SafetyRuleGovernanceError(
                    f"Evidence {eid!r} has tier {row['evidence_tier']!r}; only T1-T4 are eligible."
                )
            if row["corpus_version"] != rule.corpus_version:
                raise SafetyRuleGovernanceError(
                    f"Evidence {eid!r} belongs to corpus_version {row['corpus_version']!r}, expected {rule.corpus_version!r}."
                )
            if row["edition_tag"] != rule.edition_tag:
                raise SafetyRuleGovernanceError(
                    f"Evidence {eid!r} has edition_tag {row['edition_tag']!r}, expected {rule.edition_tag!r}."
                )
            validated_ids.append(eid)

        return validated_ids

    def submit_for_review(
        self, rule_pk: int, *, submitted_by: str
    ) -> SafetyRuleRecord:
        """Transition a DRAFT rule to EXPERT_REVIEWED after validating evidence references."""
        if not submitted_by or not submitted_by.strip():
            raise SafetyRuleGovernanceError("submitted_by must not be blank.")
        existing = self.get_rule_by_pk(rule_pk)
        if existing is None:
            raise SafetyRuleNotFoundError(f"Safety rule not found: pk={rule_pk}")
        if existing.approval_status != SafetyRuleApprovalStatus.DRAFT:
            raise SafetyRuleGovernanceError(
                f"Only DRAFT rules can be submitted for review (got {existing.approval_status.value})."
            )

        self._validate_supersession_lineage(
            rule_id=existing.rule_id,
            rule_version=existing.rule_version,
            supersedes_rule_pk=existing.supersedes_rule_pk,
            current_pk=existing.id,
        )
        self.validate_evidence_references(rule_pk)
        now_dt = datetime.now(timezone.utc)
        updated_prov = existing.provenance.model_copy(
            update={
                "submitted_for_review_by": submitted_by.strip(),
                "submitted_at": now_dt,
            }
        )
        with self.conn:
            self.conn.execute(
                """
                UPDATE safety_rules
                SET approval_status = ?, provenance_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    SafetyRuleApprovalStatus.EXPERT_REVIEWED.value,
                    updated_prov.model_dump_json(),
                    now_dt.isoformat(),
                    rule_pk,
                ),
            )
        updated = self.get_rule_by_pk(rule_pk)
        assert updated is not None
        return updated

    def approve_rule(
        self, rule_pk: int, approval: SafetyRuleApprovalRequest
    ) -> SafetyRuleRecord:
        """Promote a DRAFT or EXPERT_REVIEWED rule to APPROVED after governance checks."""
        validated_approval = SafetyRuleApprovalRequest.model_validate(approval)
        existing = self.get_rule_by_pk(rule_pk)
        if existing is None:
            raise SafetyRuleNotFoundError(f"Safety rule not found: pk={rule_pk}")

        if existing.is_synthetic_test_only:
            raise SafetyRuleGovernanceError(
                "Synthetic test-only rules cannot become production-approved rules."
            )
        if existing.approval_status not in {
            SafetyRuleApprovalStatus.DRAFT,
            SafetyRuleApprovalStatus.EXPERT_REVIEWED,
        }:
            raise SafetyRuleGovernanceError(
                f"Cannot approve rule in status {existing.approval_status.value}."
            )
        if validated_approval.reviewer_id == existing.author_id:
            raise SafetyRuleGovernanceError(
                "reviewer_id must differ from author_id (independent review required)."
            )

        # Re-validate condition AST, supersession lineage, and evidence references before approval.
        validate_condition_depth(existing.condition)
        self._validate_supersession_lineage(
            rule_id=existing.rule_id,
            rule_version=existing.rule_version,
            supersedes_rule_pk=existing.supersedes_rule_pk,
            current_pk=existing.id,
        )
        self.validate_evidence_references(rule_pk)

        now_iso = _utc_now_iso()
        updated_prov = existing.provenance.model_copy(
            update={
                "reviewer_id": validated_approval.reviewer_id,
                "reviewed_at": validated_approval.reviewed_at,
                "review_notes": validated_approval.review_notes,
            }
        )

        with self.conn:
            self.conn.execute(
                """
                UPDATE safety_rules
                SET approval_status = ?,
                    reviewer_id = ?,
                    approved_at = ?,
                    enabled = ?,
                    provenance_json = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    SafetyRuleApprovalStatus.APPROVED.value,
                    validated_approval.reviewer_id,
                    validated_approval.reviewed_at.isoformat(),
                    1 if validated_approval.enable_on_approval else 0,
                    updated_prov.model_dump_json(),
                    now_iso,
                    rule_pk,
                ),
            )

        updated = self.get_rule_by_pk(rule_pk)
        assert updated is not None
        return updated

    def activate_version(self, rule_pk: int) -> SafetyRuleRecord:
        """Atomically activate an APPROVED, enabled rule version and supersede prior active versions."""
        target = self.get_rule_by_pk(rule_pk)
        if target is None:
            raise SafetyRuleNotFoundError(f"Safety rule not found: pk={rule_pk}")
        if target.is_synthetic_test_only:
            raise SafetyRuleGovernanceError(
                "Synthetic test-only rules cannot be activated."
            )
        if target.approval_status != SafetyRuleApprovalStatus.APPROVED:
            raise SafetyRuleGovernanceError(
                f"Only APPROVED rules can be activated (got {target.approval_status.value})."
            )
        if not target.enabled:
            raise SafetyRuleGovernanceError("Disabled rules cannot be activated.")

        self._validate_supersession_lineage(
            rule_id=target.rule_id,
            rule_version=target.rule_version,
            supersedes_rule_pk=target.supersedes_rule_pk,
            current_pk=target.id,
        )
        self.validate_evidence_references(rule_pk)
        now_iso = _utc_now_iso()

        with self.conn:
            self.conn.execute(
                """
                UPDATE safety_rules
                SET is_active = 0, updated_at = ?
                WHERE rule_id = ? AND is_active = 1 AND id != ?
                """,
                (now_iso, target.rule_id, rule_pk),
            )
            self.conn.execute(
                """
                UPDATE safety_rules
                SET is_active = 1, updated_at = ?
                WHERE id = ?
                """,
                (now_iso, rule_pk),
            )

        activated = self.get_rule_by_pk(rule_pk)
        assert activated is not None
        return activated

    def deprecate_rule(self, rule_pk: int) -> SafetyRuleRecord:
        """Deprecate a safety rule version without deleting historical records."""
        existing = self.get_rule_by_pk(rule_pk)
        if existing is None:
            raise SafetyRuleNotFoundError(f"Safety rule not found: pk={rule_pk}")

        now_iso = _utc_now_iso()
        with self.conn:
            self.conn.execute(
                """
                UPDATE safety_rules
                SET approval_status = ?,
                    is_active = 0,
                    enabled = 0,
                    deprecated_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (SafetyRuleApprovalStatus.DEPRECATED.value, now_iso, now_iso, rule_pk),
            )

        updated = self.get_rule_by_pk(rule_pk)
        assert updated is not None
        return updated

    def _row_to_record(self, row: sqlite3.Row) -> SafetyRuleRecord:
        ev_rows = self.conn.execute(
            "SELECT evidence_id FROM safety_rule_evidence WHERE rule_pk = ? ORDER BY evidence_id ASC",
            (row["id"],),
        ).fetchall()
        evidence_ids = [r["evidence_id"] for r in ev_rows]
        condition = _CONDITION_ADAPTER.validate_json(row["condition_json"])
        provenance = SafetyRuleProvenance.model_validate_json(row["provenance_json"])
        return SafetyRuleRecord(
            id=int(row["id"]),
            rule_id=row["rule_id"],
            rule_version=int(row["rule_version"]),
            supersedes_rule_pk=row["supersedes_rule_pk"],
            category=SafetyRuleCategory(row["category"]),
            condition=condition,
            action=SafetyRuleAction(row["action"]),
            message=row["message"],
            priority=int(row["priority"]),
            edition_tag=row["edition_tag"],
            corpus_version=row["corpus_version"],
            provenance=provenance,
            author_id=row["author_id"],
            reviewer_id=row["reviewer_id"],
            approval_status=SafetyRuleApprovalStatus(row["approval_status"]),
            enabled=bool(row["enabled"]),
            is_active=bool(row["is_active"]),
            is_synthetic_test_only=bool(row["is_synthetic_test_only"]),
            evidence_ids=evidence_ids,
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            approved_at=(
                datetime.fromisoformat(row["approved_at"]) if row["approved_at"] else None
            ),
            deprecated_at=(
                datetime.fromisoformat(row["deprecated_at"])
                if row["deprecated_at"]
                else None
            ),
        )
