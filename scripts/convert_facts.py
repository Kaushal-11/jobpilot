"""Rewrite facts.yaml in the current layout: one description per experience and project.

Older files list `metrics`, `claims` and `details` separately, and some keep a
project's description in cv/projects/<file>.md. JobPilot reads both, but the Knowledge
page shows one description; this script writes that layout once, so the file matches
what you see. Every fact is kept. The old file is copied to cv/facts.backups/ first.

    jp_env\\Scripts\\python scripts\\convert_facts.py --dry-run   # show the result
    jp_env\\Scripts\\python scripts\\convert_facts.py
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.api.facts import _write_facts, facts_files, to_yaml  # noqa: E402
from app.tools.facts import load_facts, with_project_files  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print, do not write")
    args = parser.parse_args()

    files = facts_files()
    facts = with_project_files(load_facts(files.facts), files.projects)
    text = to_yaml(facts)
    if args.dry_run:
        print(text)
        return 0
    _write_facts(files, text)
    print(f"Wrote {files.facts} (previous version in {files.backups}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
