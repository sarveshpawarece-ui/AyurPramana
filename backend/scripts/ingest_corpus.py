"""CLI wrapper for validating and ingesting a corpus manifest as DRAFT."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import settings  # noqa: E402
from app.db.database import get_connection  # noqa: E402
from app.db.schema import init_db  # noqa: E402
from app.repositories.evidence_repo import EvidenceRepository  # noqa: E402
from app.services.corpus_ingestion import CorpusIngestor  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate and atomically ingest an AyurPramana corpus manifest as DRAFT."
    )
    parser.add_argument(
        "--manifest",
        required=True,
        type=Path,
        help="Path to the corpus manifest JSON file.",
    )
    parser.add_argument(
        "--corpus-dir",
        type=Path,
        default=None,
        help="Base directory containing corpus data files (defaults to manifest parent).",
    )
    parser.add_argument(
        "--db-path",
        type=str,
        default=settings.DATABASE_PATH,
        help="Target SQLite database path (defaults to configured DATABASE_PATH).",
    )
    parser.add_argument(
        "--ingested-by",
        type=str,
        default="cli_ingestor",
        help="Ingester identifier recorded in provenance.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate manifest, checksums, and all records without writing to the database.",
    )
    args = parser.parse_args(argv)

    db_target = args.db_path
    if args.dry_run and not Path(db_target).exists():
        db_target = ":memory:"

    conn = get_connection(db_target)
    try:
        init_db(conn)
        repo = EvidenceRepository(conn)
        ingestor = CorpusIngestor(repo)
        report = ingestor.ingest_manifest_file(
            manifest_path=args.manifest,
            corpus_dir=args.corpus_dir,
            ingested_by=args.ingested_by,
            dry_run=args.dry_run,
        )
        print(json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
