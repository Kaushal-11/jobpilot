"""Move new jobs outside your target places to "Filtered out".

New jobs are checked against the places in `data/targets.yaml` as they arrive. Run this
after the place rules change (or once, for jobs added before they were strict). Only jobs
from alert emails and the watchlist are checked; jobs you restored stay where they are.
Nothing is deleted: every moved job can be restored from the Filtered out lane.

    jp_env\\Scripts\\python scripts\\recheck_places.py --dry-run   # list only
    jp_env\\Scripts\\python scripts\\recheck_places.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlmodel import Session  # noqa: E402

from app.db import get_engine  # noqa: E402
from app.filter.run import FilterDeps, drop_outside_places  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="list the jobs, move nothing")
    args = parser.parse_args()

    engine = get_engine()
    deps = FilterDeps(session_factory=lambda: Session(engine))
    moved = drop_outside_places(deps, dry_run=args.dry_run)
    for job_id, reason in moved:
        print(f"#{job_id}: {reason}")
    verb = "Would move" if args.dry_run else "Moved"
    print(f"{verb} {len(moved)} job(s) to Filtered out.")


if __name__ == "__main__":
    main()
