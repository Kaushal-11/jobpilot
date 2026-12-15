"""Converting between plain text and the LaTeX used inside CV macro arguments."""

import re

# Commands that new CV text may use. Everything else (spacing, layout, \item,
# environments, definitions) is refused, so tailoring can only change content.
ALLOWED_COMMANDS: frozenset[str] = frozenset(
    {"highlight", "textbackslash", "textasciitilde", "textasciicircum"}
)

_ESCAPES: dict[str, str] = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}

_SYMBOL_TO_CHAR: dict[str, str] = {
    "%": "%",
    "&": "&",
    "$": "$",
    "#": "#",
    "_": "_",
    "{": "{",
    "}": "}",
    " ": " ",
    "\\": " ",
    ",": " ",
}

_WORD_TO_CHAR: dict[str, str] = {
    "textbackslash": "\\",
    "textasciitilde": "~",
    "textasciicircum": "^",
}

_UNESCAPED_SPECIALS = "&%$#_^"
EN_DASH = chr(0x2013)
EM_DASH = chr(0x2014)


class FragmentError(ValueError):
    """New text for a macro argument is not safe to insert into the CV."""


def escape_latex(text: str) -> str:
    """Escape plain text so it prints literally in LaTeX."""
    return "".join(_ESCAPES.get(ch, ch) for ch in text)


def _skip_comment(text: str, i: int) -> int:
    end = text.find("\n", i)
    return len(text) if end == -1 else end + 1


def _read_command(text: str, i: int) -> tuple[str, int]:
    """At a backslash, return (command name or the escaped symbol, index after it)."""
    j = i + 1
    while j < len(text) and text[j].isalpha():
        j += 1
    if j > i + 1:
        return text[i + 1 : j], j
    return text[i + 1 : i + 2], i + 2


def latex_to_plain(text: str) -> str:
    """Readable text of a LaTeX fragment, for word counts, verb checks and diffs."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "%":
            i = _skip_comment(text, i)
            out.append(" ")
        elif ch == "\\":
            name, i = _read_command(text, i)
            if name in _WORD_TO_CHAR:
                out.append(_WORD_TO_CHAR[name])
                if text.startswith("{}", i):
                    i += 2
            elif len(name) == 1 and not name.isalpha():
                out.append(_SYMBOL_TO_CHAR.get(name, name))
            else:
                out.append(" ")  # e.g. \sep, or a command whose argument text is kept
        elif ch in "{}":
            i += 1
        elif ch == "~":
            out.append(" ")
            i += 1
        else:
            out.append(ch)
            i += 1
    plain = "".join(out).replace("---", EM_DASH).replace("--", EN_DASH)
    return " ".join(plain.split())


def count_words(plain: str) -> int:
    return sum(1 for token in plain.split() if re.search(r"\w", token))


def first_word(plain: str) -> str:
    """Lowercased first word with punctuation stripped (the bullet's verb)."""
    for token in plain.split():
        word = re.sub(r"^\W+|\W+$", "", token).lower()
        if word:
            return word
    return ""


def validate_fragment(text: str, *, what: str = "text", allow_empty: bool = False) -> None:
    """Refuse new argument text that could change formatting or break compilation.

    Rules: balanced braces, no paragraph breaks, special characters escaped, and only
    the commands in ALLOWED_COMMANDS.
    """
    if not text.strip():
        if allow_empty:
            return
        raise FragmentError(f"{what} is empty.")
    if re.search(r"\n[ \t]*\r?\n", text):
        raise FragmentError(f"{what} contains a blank line (paragraph break).")
    depth = 0
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            name, i = _read_command(text, i)
            if name.isalpha() and name not in ALLOWED_COMMANDS:
                raise FragmentError(f"{what} uses the command \\{name}, which is not allowed.")
            if name == "\\":
                raise FragmentError(f"{what} contains a forced line break (\\\\).")
            continue
        if ch in _UNESCAPED_SPECIALS:
            raise FragmentError(f"{what} has an unescaped '{ch}'. Use escape_latex().")
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                raise FragmentError(f"{what} has an unmatched '}}'.")
        i += 1
    if depth != 0:
        raise FragmentError(f"{what} has an unmatched '{{'.")
