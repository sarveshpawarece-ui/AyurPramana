"""Transactional repository for Schema V4 append-only scholarly review governance.

Governance Invariant:
- ScholarReviewRepository NEVER updates evidence_records.verification_status,
  source_editions.licence_status, or corpus_versions.is_active.
- Actor IDs are recorded attribution strings (`UNAUTHENTICATED_RECORD`), not
  cryptographically authenticated identities.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from datetime import datetime, timezone

from app.schemas.scholar_review import (
    ActorRole,
    EscalationEventCreate,
    ReviewEventType,
    ReviewerRole,
    ScholarClassification,
    ScholarReviewCase,
    ScholarReviewCaseCreate,
    ScholarReviewEvent,
    ScholarReviewEventCreate,
    ScholarReviewStatus,
    SupersessionType,
)


class ScholarReviewGovernanceError(ValueError):
    """Raised when a scholarly review transition, supersession, or independence rule fails."""


class ScholarReviewNotFoundError(LookupError):
    """Raised when a scholarly review case or event does not exist."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _effective_events_for_cycle(
    all_events: Sequence[ScholarReviewEvent],
    active_cycle: int,
) -> tuple[
    ScholarReviewEvent | None,
    ScholarReviewEvent | None,
    ScholarReviewEvent | None,
    ScholarReviewEvent | None,
]:
    """Resolve effective unsuperseded PRIMARY, INDEPENDENT, active ESCALATION, and ADJUDICATOR."""
    superseded_ids = {
        ev.supersedes_event_id for ev in all_events if ev.supersedes_event_id is not None
    }
    effective_reviews: dict[ReviewerRole, ScholarReviewEvent] = {}
    cycle_escalation: ScholarReviewEvent | None = None

    for ev in all_events:
        if ev.review_cycle > active_cycle:
            continue
        if ev.event_type == ReviewEventType.ESCALATION:
            if ev.review_cycle == active_cycle:
                cycle_escalation = ev
            continue
        if ev.event_id in superseded_ids:
            continue
        if ev.reviewer_role == ReviewerRole.ADJUDICATOR and ev.review_cycle != active_cycle:
            continue
        if ev.reviewer_role is not None:
            effective_reviews[ev.reviewer_role] = ev

    pri = effective_reviews.get(ReviewerRole.PRIMARY)
    ind = effective_reviews.get(ReviewerRole.INDEPENDENT)
    # If PRIMARY reopened into a newer cycle, prior-cycle INDEPENDENT must be re-reviewed.
    if pri is not None and ind is not None and ind.review_cycle < pri.review_cycle:
        ind = None

    return (
        pri,
        ind,
        cycle_escalation,
        effective_reviews.get(ReviewerRole.ADJUDICATOR),
    )


def derive_case_projection(
    all_events: Sequence[ScholarReviewEvent],
    active_cycle: int,
) -> tuple[ScholarReviewStatus, ScholarClassification | None, str | None]:
    """Deterministically compute (status, final_classification, final_locator) from events."""
    pri, ind, esc, adj = _effective_events_for_cycle(all_events, active_cycle)

    if adj is not None:
        if adj.classification_decision == ScholarClassification.UNCERTAIN_REQUIRES_FURTHER_RESEARCH:
            return (
                ScholarReviewStatus.UNCERTAIN_REQUIRES_FURTHER_RESEARCH,
                ScholarClassification.UNCERTAIN_REQUIRES_FURTHER_RESEARCH,
                adj.canonical_locator_decision,
            )
        return (
            ScholarReviewStatus.ADJUDICATED,
            adj.classification_decision,
            adj.canonical_locator_decision,
        )

    if pri is None:
        return ScholarReviewStatus.PENDING_SCHOLAR_REVIEW, None, None

    if ind is None or ind.review_cycle > active_cycle:
        return ScholarReviewStatus.PRIMARY_REVIEW_COMPLETE, None, None

    if pri.is_provisional or ind.is_provisional:
        return ScholarReviewStatus.INDEPENDENT_REVIEW_COMPLETE, None, None

    uncertain = ScholarClassification.UNCERTAIN_REQUIRES_FURTHER_RESEARCH
    if pri.classification_decision == uncertain and ind.classification_decision == uncertain:
        return (
            ScholarReviewStatus.UNCERTAIN_REQUIRES_FURTHER_RESEARCH,
            uncertain,
            ind.canonical_locator_decision or pri.canonical_locator_decision,
        )

    agreed = (
        pri.classification_decision == ind.classification_decision
        and pri.canonical_locator_decision == ind.canonical_locator_decision
        and pri.classification_decision != uncertain
    )
    if agreed:
        return (
            ScholarReviewStatus.HUMAN_REVIEW_AGREED,
            pri.classification_decision,
            pri.canonical_locator_decision,
        )

    if esc is not None:
        return ScholarReviewStatus.PENDING_ADJUDICATION, None, None

    return ScholarReviewStatus.REVIEW_DISAGREEMENT, None, None


class ScholarReviewRepository:
    """Transactional SQLite repository for Schema V4 scholarly review governance."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def create_case(self, payload: ScholarReviewCaseCreate) -> ScholarReviewCase:
        """Create a new scholarly review case in PENDING_SCHOLAR_REVIEW status."""
        validated = ScholarReviewCaseCreate.model_validate(payload)
        now = _utc_now_iso()
        try:
            with self.conn:
                self.conn.execute(
                    """
                    INSERT INTO scholar_review_cases (
                        case_id, package_id, edition_id, chapter_number,
                        printed_page, archive_leaf, target_evidence_id,
                        active_review_cycle, current_review_status,
                        final_classification, final_canonical_locator,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, NULL, NULL, ?, ?)
                    """,
                    (
                        validated.case_id,
                        validated.package_id,
                        validated.edition_id,
                        validated.chapter_number,
                        validated.printed_page,
                        validated.archive_leaf,
                        validated.target_evidence_id,
                        ScholarReviewStatus.PENDING_SCHOLAR_REVIEW.value,
                        now,
                        now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise ScholarReviewGovernanceError(
                f"Failed to create scholar_review_case {validated.case_id!r}: {exc}"
            ) from exc

        created = self.get_case(validated.case_id)
        assert created is not None
        return created

    def get_case(self, case_id: str) -> ScholarReviewCase | None:
        row = self.conn.execute(
            """
            SELECT case_id, package_id, edition_id, chapter_number,
                   printed_page, archive_leaf, target_evidence_id,
                   active_review_cycle, current_review_status,
                   final_classification, final_canonical_locator,
                   created_at, updated_at
            FROM scholar_review_cases
            WHERE case_id = ?
            """,
            (case_id,),
        ).fetchone()
        if row is None:
            return None
        return self._row_to_case(row)

    def list_case_events(
        self,
        case_id: str,
        *,
        review_cycle: int | None = None,
    ) -> list[ScholarReviewEvent]:
        sql = """
            SELECT event_id, case_id, review_cycle, event_type, reviewer_role,
                   actor_role, actor_id, qualification, review_date,
                   identity_verification_mode, supersedes_event_id, supersession_type,
                   reassigned_by, reassignment_reason, is_provisional,
                   classification_decision, canonical_locator_decision,
                   written_rationale, supporting_references_json, created_at
            FROM scholar_review_events
            WHERE case_id = ?
        """
        params: list[object] = [case_id]
        if review_cycle is not None:
            sql += " AND review_cycle = ?"
            params.append(review_cycle)
        sql += " ORDER BY review_cycle ASC, event_id ASC"
        rows = self.conn.execute(sql, tuple(params)).fetchall()
        return [self._row_to_event(r) for r in rows]

    def append_review_event(
        self,
        payload: ScholarReviewEventCreate,
    ) -> tuple[ScholarReviewCase, ScholarReviewEvent]:
        """Atomically validate transitions/independence, append event, and update projection."""
        ev_in = ScholarReviewEventCreate.model_validate(payload)
        case = self.get_case(ev_in.case_id)
        if case is None:
            raise ScholarReviewNotFoundError(f"Scholarly review case not found: {ev_in.case_id}")

        all_events = self.list_case_events(ev_in.case_id)
        pri, ind, _esc, adj = _effective_events_for_cycle(all_events, case.active_review_cycle)
        completed = case.current_review_status in {
            ScholarReviewStatus.HUMAN_REVIEW_AGREED,
            ScholarReviewStatus.ADJUDICATED,
        }

        if ev_in.supersession_type == SupersessionType.REOPEN_CORRECTION:
            if not completed:
                raise ScholarReviewGovernanceError(
                    "REOPEN_CORRECTION is only allowed from HUMAN_REVIEW_AGREED or ADJUDICATED."
                )
            if ev_in.reviewer_role not in {ReviewerRole.PRIMARY, ReviewerRole.INDEPENDENT}:
                raise ScholarReviewGovernanceError(
                    "Only PRIMARY or INDEPENDENT may issue REOPEN_CORRECTION."
                )
        elif ev_in.supersedes_event_id is not None:
            if completed:
                raise ScholarReviewGovernanceError(
                    "Completed cases require REOPEN_CORRECTION to supersede a decision."
                )
        else:
            if ev_in.reviewer_role == ReviewerRole.PRIMARY:
                if case.current_review_status != ScholarReviewStatus.PENDING_SCHOLAR_REVIEW:
                    raise ScholarReviewGovernanceError(
                        "Initial PRIMARY review is only allowed in PENDING_SCHOLAR_REVIEW."
                    )
            elif ev_in.reviewer_role == ReviewerRole.INDEPENDENT:
                if case.current_review_status != ScholarReviewStatus.PRIMARY_REVIEW_COMPLETE:
                    raise ScholarReviewGovernanceError(
                        "Initial INDEPENDENT review requires PRIMARY_REVIEW_COMPLETE."
                    )
            elif ev_in.reviewer_role == ReviewerRole.ADJUDICATOR:
                if case.current_review_status != ScholarReviewStatus.PENDING_ADJUDICATION:
                    raise ScholarReviewGovernanceError(
                        "ADJUDICATOR decision requires PENDING_ADJUDICATION (explicit escalation first)."
                    )

        # Independence invariants across effective reviewers
        if ev_in.reviewer_role == ReviewerRole.INDEPENDENT and pri is not None:
            if ev_in.actor_id == pri.actor_id:
                raise ScholarReviewGovernanceError(
                    "INDEPENDENT actor_id must differ from effective PRIMARY actor_id."
                )
        if ev_in.reviewer_role == ReviewerRole.PRIMARY and ind is not None:
            if ev_in.actor_id == ind.actor_id and ev_in.supersession_type != SupersessionType.REOPEN_CORRECTION:
                raise ScholarReviewGovernanceError(
                    "PRIMARY actor_id must differ from effective INDEPENDENT actor_id."
                )
        if ev_in.reviewer_role == ReviewerRole.ADJUDICATOR:
            if pri is not None and ev_in.actor_id == pri.actor_id:
                raise ScholarReviewGovernanceError("ADJUDICATOR must differ from PRIMARY.")
            if ind is not None and ev_in.actor_id == ind.actor_id:
                raise ScholarReviewGovernanceError("ADJUDICATOR must differ from INDEPENDENT.")

        now = _utc_now_iso()
        target_cycle = case.active_review_cycle
        try:
            with self.conn:
                if ev_in.supersession_type == SupersessionType.REOPEN_CORRECTION:
                    target_cycle = case.active_review_cycle + 1
                    self.conn.execute(
                        """
                        UPDATE scholar_review_cases
                        SET active_review_cycle = ?,
                            current_review_status = ?,
                            final_classification = NULL,
                            final_canonical_locator = NULL,
                            updated_at = ?
                        WHERE case_id = ?
                        """,
                        (
                            target_cycle,
                            ScholarReviewStatus.PRIMARY_REVIEW_COMPLETE.value,
                            now,
                            case.case_id,
                        ),
                    )

                cur = self.conn.execute(
                    """
                    INSERT INTO scholar_review_events (
                        case_id, review_cycle, event_type, reviewer_role,
                        actor_role, actor_id, qualification, review_date,
                        identity_verification_mode, supersedes_event_id, supersession_type,
                        reassigned_by, reassignment_reason, is_provisional,
                        classification_decision, canonical_locator_decision,
                        written_rationale, supporting_references_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'UNAUTHENTICATED_RECORD', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ev_in.case_id,
                        target_cycle,
                        ReviewEventType.REVIEW.value,
                        ev_in.reviewer_role.value,
                        ev_in.reviewer_role.value,
                        ev_in.actor_id,
                        ev_in.qualification,
                        ev_in.review_date.isoformat() if ev_in.review_date else None,
                        ev_in.supersedes_event_id,
                        ev_in.supersession_type.value if ev_in.supersession_type else None,
                        ev_in.reassigned_by,
                        ev_in.reassignment_reason,
                        1 if ev_in.is_provisional else 0,
                        ev_in.classification_decision.value,
                        ev_in.canonical_locator_decision,
                        ev_in.written_rationale,
                        json.dumps(ev_in.supporting_references),
                        now,
                    ),
                )
                new_event_id = int(cur.lastrowid)

                updated_events = self.list_case_events(case.case_id)
                new_status, new_cls, new_loc = derive_case_projection(updated_events, target_cycle)
                self.conn.execute(
                    """
                    UPDATE scholar_review_cases
                    SET current_review_status = ?,
                        final_classification = ?,
                        final_canonical_locator = ?,
                        updated_at = ?
                    WHERE case_id = ?
                    """,
                    (
                        new_status.value,
                        new_cls.value if new_cls else None,
                        new_loc,
                        now,
                        case.case_id,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise ScholarReviewGovernanceError(f"Review event rejected by database constraint: {exc}") from exc

        updated_case = self.get_case(case.case_id)
        assert updated_case is not None
        inserted = next(e for e in self.list_case_events(case.case_id) if e.event_id == new_event_id)
        return updated_case, inserted

    def escalate_case(
        self,
        payload: EscalationEventCreate,
    ) -> tuple[ScholarReviewCase, ScholarReviewEvent]:
        """Explicitly escalate REVIEW_DISAGREEMENT -> PENDING_ADJUDICATION."""
        esc_in = EscalationEventCreate.model_validate(payload)
        case = self.get_case(esc_in.case_id)
        if case is None:
            raise ScholarReviewNotFoundError(f"Scholarly review case not found: {esc_in.case_id}")
        if case.current_review_status != ScholarReviewStatus.REVIEW_DISAGREEMENT:
            raise ScholarReviewGovernanceError(
                "Escalation is only permitted from REVIEW_DISAGREEMENT."
            )

        now = _utc_now_iso()
        try:
            with self.conn:
                cur = self.conn.execute(
                    """
                    INSERT INTO scholar_review_events (
                        case_id, review_cycle, event_type, reviewer_role,
                        actor_role, actor_id, qualification, review_date,
                        identity_verification_mode, supersedes_event_id, supersession_type,
                        reassigned_by, reassignment_reason, is_provisional,
                        classification_decision, canonical_locator_decision,
                        written_rationale, supporting_references_json, created_at
                    ) VALUES (?, ?, ?, NULL, ?, ?, NULL, NULL, 'UNAUTHENTICATED_RECORD', NULL, NULL, NULL, NULL, 0, NULL, NULL, ?, '[]', ?)
                    """,
                    (
                        esc_in.case_id,
                        case.active_review_cycle,
                        ReviewEventType.ESCALATION.value,
                        esc_in.actor_role,
                        esc_in.actor_id,
                        esc_in.written_rationale,
                        now,
                    ),
                )
                new_event_id = int(cur.lastrowid)
                updated_events = self.list_case_events(case.case_id)
                new_status, new_cls, new_loc = derive_case_projection(
                    updated_events, case.active_review_cycle
                )
                self.conn.execute(
                    """
                    UPDATE scholar_review_cases
                    SET current_review_status = ?,
                        final_classification = ?,
                        final_canonical_locator = ?,
                        updated_at = ?
                    WHERE case_id = ?
                    """,
                    (
                        new_status.value,
                        new_cls.value if new_cls else None,
                        new_loc,
                        now,
                        case.case_id,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise ScholarReviewGovernanceError(f"Escalation rejected by database constraint: {exc}") from exc

        updated_case = self.get_case(case.case_id)
        assert updated_case is not None
        inserted = next(e for e in self.list_case_events(case.case_id) if e.event_id == new_event_id)
        return updated_case, inserted

    def verify_and_repair_projection(self, case_id: str) -> tuple[bool, ScholarReviewCase]:
        """Detect projection drift against append-only events and repair only the case projection."""
        case = self.get_case(case_id)
        if case is None:
            raise ScholarReviewNotFoundError(f"Scholarly review case not found: {case_id}")

        events = self.list_case_events(case_id)
        exp_status, exp_cls, exp_loc = derive_case_projection(events, case.active_review_cycle)
        consistent = (
            case.current_review_status == exp_status
            and case.final_classification == exp_cls
            and case.final_canonical_locator == exp_loc
        )
        if consistent:
            return True, case

        with self.conn:
            self.conn.execute(
                """
                UPDATE scholar_review_cases
                SET current_review_status = ?,
                    final_classification = ?,
                    final_canonical_locator = ?,
                    updated_at = ?
                WHERE case_id = ?
                """,
                (
                    exp_status.value,
                    exp_cls.value if exp_cls else None,
                    exp_loc,
                    _utc_now_iso(),
                    case_id,
                ),
            )
        repaired = self.get_case(case_id)
        assert repaired is not None
        return False, repaired

    @staticmethod
    def _row_to_case(row: sqlite3.Row) -> ScholarReviewCase:
        return ScholarReviewCase(
            case_id=row["case_id"],
            package_id=row["package_id"],
            edition_id=row["edition_id"],
            chapter_number=row["chapter_number"],
            printed_page=row["printed_page"],
            archive_leaf=row["archive_leaf"],
            target_evidence_id=row["target_evidence_id"],
            active_review_cycle=row["active_review_cycle"],
            current_review_status=ScholarReviewStatus(row["current_review_status"]),
            final_classification=(
                ScholarClassification(row["final_classification"])
                if row["final_classification"]
                else None
            ),
            final_canonical_locator=row["final_canonical_locator"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_event(row: sqlite3.Row) -> ScholarReviewEvent:
        return ScholarReviewEvent(
            event_id=row["event_id"],
            case_id=row["case_id"],
            review_cycle=row["review_cycle"],
            event_type=ReviewEventType(row["event_type"]),
            reviewer_role=ReviewerRole(row["reviewer_role"]) if row["reviewer_role"] else None,
            actor_role=ActorRole(row["actor_role"]),
            actor_id=row["actor_id"],
            qualification=row["qualification"],
            review_date=row["review_date"],
            identity_verification_mode=row["identity_verification_mode"],
            supersedes_event_id=row["supersedes_event_id"],
            supersession_type=(
                SupersessionType(row["supersession_type"]) if row["supersession_type"] else None
            ),
            reassigned_by=row["reassigned_by"],
            reassignment_reason=row["reassignment_reason"],
            is_provisional=bool(row["is_provisional"]),
            classification_decision=(
                ScholarClassification(row["classification_decision"])
                if row["classification_decision"]
                else None
            ),
            canonical_locator_decision=row["canonical_locator_decision"],
            written_rationale=row["written_rationale"],
            supporting_references=json.loads(row["supporting_references_json"]),
            created_at=row["created_at"],
        )
