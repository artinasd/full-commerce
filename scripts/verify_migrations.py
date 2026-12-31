#!/usr/bin/env python3
"""Verify Alembic migration graph integrity and optional live/restored DB revision parity."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def get_expected_head(backend_dir: Path) -> str:
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    if len(heads) != 1:
        raise RuntimeError(f"Expected exactly 1 Alembic head, found {len(heads)}: {heads}")
    revs = list(script.walk_revisions("base", "heads"))
    seen: set[str] = set()
    for rev in revs:
        if rev.revision in seen:
            raise RuntimeError(f"Duplicate revision detected: {rev.revision}")
        seen.add(rev.revision)
    return heads[0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend-dir", default=str(Path(__file__).resolve().parents[1] / "backend"))
    parser.add_argument("--check-db-revision", help="Assert this DB alembic_version equals codebase head")
    parser.add_argument("--print-head", action="store_true", help="Print only the single head revision ID")
    args = parser.parse_args()

    head = get_expected_head(Path(args.backend_dir))
    if args.check_db_revision is not None:
        actual = args.check_db_revision.strip()
        if actual != head:
            print(f"ERROR: DB revision '{actual}' does not match codebase Alembic head '{head}'", file=sys.stderr)
            return 1
    if args.print_head:
        print(head)
    else:
        print(f"OK: single Alembic head '{head}'" + (f" matches DB revision '{args.check_db_revision.strip()}'" if args.check_db_revision is not None else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
