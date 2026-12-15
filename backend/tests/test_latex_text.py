import pytest

from app.tools.latex.text import (
    FragmentError,
    count_words,
    escape_latex,
    first_word,
    latex_to_plain,
    validate_fragment,
)


@pytest.mark.parametrize(
    "plain",
    [
        "97.4% accuracy",
        "R&D at C# shop, cost $5_000 ~ 2^10",
        r"path C:\temp {x}",
        "plain words",
    ],
)
def test_escape_then_plain_round_trips(plain: str) -> None:
    escaped = escape_latex(plain)
    validate_fragment(escaped)
    assert latex_to_plain(escaped) == plain


def test_escape_specials() -> None:
    assert escape_latex("50% & #1") == r"50\% \& \#1"


@pytest.mark.parametrize(
    ("latex", "plain"),
    [
        (r"reaching \highlight{97.4\% accuracy}", "reaching 97.4% accuracy"),
        (r"12/2025 -- 06/2026\sep Remote", "12/2025 \u2013 06/2026 Remote"),
        ("a---b", "a\u2014b"),
        ("line % a comment\nnext", "line next"),
        ("non~breaking", "non breaking"),
        (r"System \& ERP", "System & ERP"),
    ],
)
def test_latex_to_plain(latex: str, plain: str) -> None:
    assert latex_to_plain(latex) == plain


def test_count_words_and_first_word() -> None:
    assert count_words("Tuned Whisper-Small to 0.23 WER , done.") == 6
    assert first_word("  Deployed a model") == "deployed"
    assert first_word('"Built", then more') == "built"
    assert first_word("") == ""


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("50% done", "unescaped '%'"),
        ("R&D", "unescaped '&'"),
        ("snake_case", "unescaped '_'"),
        (r"\textbf{bold}", r"\textbf"),
        (r"\vspace{2pt} x", r"\vspace"),
        (r"a \item b", r"\item"),
        (r"a \\ b", "line break"),
        ("{open", "unmatched '{'"),
        ("close}", "unmatched '}'"),
        ("para\n\nbreak", "blank line"),
        ("   ", "empty"),
    ],
)
def test_validate_fragment_rejects(text: str, reason: str) -> None:
    with pytest.raises(FragmentError, match=reason.replace("\\", "\\\\")):
        validate_fragment(text)


def test_validate_fragment_accepts_allowed_markup() -> None:
    validate_fragment(r"Cut latency \highlight{55\%} with C\# and R\&D, \{x\}")
    validate_fragment("", allow_empty=True)
