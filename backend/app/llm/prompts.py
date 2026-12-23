"""Load step prompts from `app/prompts/<name>.md` and fill in their placeholders.

Placeholders are `{{name}}`. Two are filled automatically from shared files so every
writing step carries the same rules: `{{writing_rules}}` (`_writing_rules.md`) and
`{{resume_rules}}` (`_resume_rules.md`). The profile placeholders (`{{name}}`,
`{{first_name}}`, `{{slot_count}}`, `{{pinned_projects}}`, `{{project_rules}}`) come
from `cv/profile.yaml`, also inside the shared files. Every other placeholder must be
passed in, and every value passed in must be used: a mismatch is a bug, so it raises.
"""

import re
from collections.abc import Callable
from pathlib import Path

from app.profile import get_profile

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"

_PLACEHOLDER = re.compile(r"\{\{\s*([a-z_][a-z0-9_]*)\s*\}\}")
_SHARED = {"writing_rules": "_writing_rules.md", "resume_rules": "_resume_rules.md"}


class PromptError(Exception):
    pass


def _read(name: str, prompts_dir: Path) -> str:
    path = prompts_dir / name
    if not path.is_file():
        raise PromptError(f"Prompt file not found: {path}")
    return path.read_text(encoding="utf-8").strip()


PROFILE_KEYS = frozenset({"name", "first_name", "slot_count", "pinned_projects", "project_rules"})


def _profile_values() -> dict[str, str]:
    return get_profile().prompt_values()


def _fill_profile(text: str, profile: Callable[[], dict[str, str]]) -> str:
    """Replace only the profile placeholders in a shared rules file."""
    if not PROFILE_KEYS & set(_PLACEHOLDER.findall(text)):
        return text
    values = profile()
    return _PLACEHOLDER.sub(
        lambda m: values[m.group(1)] if m.group(1) in PROFILE_KEYS else m.group(0), text
    )


def load_prompt(name: str, prompts_dir: Path = PROMPTS_DIR, **values: str) -> str:
    """Return prompt `name` (without `.md`) with all placeholders replaced.

    Values are inserted verbatim and are not scanned for placeholders again, so text
    from a job page cannot inject one. The profile is read only by prompts that use it.
    """
    template = _read(f"{name}.md", prompts_dir)
    wanted = set(_PLACEHOLDER.findall(template))

    filled = dict(values)
    cache: dict[str, str] = {}

    def profile() -> dict[str, str]:
        if not cache:
            cache.update(_profile_values())
        return cache

    for key in wanted & _SHARED.keys():
        filled.setdefault(key, _fill_profile(_read(_SHARED[key], prompts_dir), profile))
    for key in wanted & PROFILE_KEYS - values.keys():
        filled[key] = profile()[key]

    missing = wanted - filled.keys()
    if missing:
        raise PromptError(f"Prompt '{name}' needs values for: {', '.join(sorted(missing))}")
    unused = values.keys() - wanted
    if unused:
        raise PromptError(f"Prompt '{name}' has no placeholder for: {', '.join(sorted(unused))}")

    return _PLACEHOLDER.sub(lambda m: filled[m.group(1)], template)
