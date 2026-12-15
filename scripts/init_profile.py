"""Start a fresh JobPilot setup from the example profile.

Copies `examples/cv/` to `cv/` (only when there is no `cv/profile.yaml` yet) and each
`examples/data/*.yaml` to `data/` when that file is missing. Nothing is ever overwritten,
so running this on a set-up machine changes nothing.

    python scripts/init_profile.py            # copy what is missing
    python scripts/init_profile.py --dry-run  # only show what would be copied
"""

import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COPIES: tuple[tuple[Path, Path], ...] = (
    (ROOT / "examples" / "cv", ROOT / "cv"),
    (ROOT / "examples" / "data", ROOT / "data"),
)


def plan() -> list[tuple[Path, Path]]:
    """(source, target) for every example file to copy."""
    todo: list[tuple[Path, Path]] = []
    for source_dir, target_dir in COPIES:
        if target_dir.name == "cv" and (target_dir / "profile.yaml").exists():
            continue  # a profile is set up: never mix example files into it
        for source in sorted(source_dir.rglob("*")):
            if source.is_file() and source.name != ".gitkeep":
                target = target_dir / source.relative_to(source_dir)
                if not target.exists():
                    todo.append((source, target))
    return todo


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="only list what would be copied")
    args = parser.parse_args()

    todo = plan()
    if not todo:
        print("Nothing to do: every example file already has a counterpart.")
        return
    for source, target in todo:
        print(f"{'would copy' if args.dry_run else 'copy'} {source.relative_to(ROOT)} -> "
              f"{target.relative_to(ROOT)}")
        if not args.dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    if not args.dry_run:
        (ROOT / "cv" / "projects").mkdir(parents=True, exist_ok=True)
        print("\nDone. Now replace the example (Alex Example) with yourself: see README, "
              "'Use it with your own CV'.")


if __name__ == "__main__":
    main()
