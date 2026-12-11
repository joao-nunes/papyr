"""Text comparison for quotes, PDF pages and passages (spec 002, "Identifying papers and
evidence")."""

import re
import unicodedata
from collections.abc import Sequence

# A hyphen, dash or soft hyphen that ends a line, with the line break and the whitespace
# around the break. Whitespace before the dash stays, so a spaced dash used as punctuation
# still separates its words, while a split word ("Electro-" / "luminescence") is joined.
_DASHES = "-\u00ad\u2010\u2011\u2012\u2013\u2014\u2015\u2212"  # hyphens, dashes, minus
_LINE_END_HYPHEN = re.compile(f"[{_DASHES}][ \\t]*\\r?\\n\\s*")
_SOFT_HYPHEN = "\u00ad"
_WHITESPACE = re.compile(r"\s+")


def normalise(text: str) -> str:
    joined = _LINE_END_HYPHEN.sub("", text)
    folded = unicodedata.normalize("NFKC", joined).lower()
    kept = "".join(
        char
        for char in folded
        if not unicodedata.category(char).startswith("P") and char != _SOFT_HYPHEN
    )
    return _WHITESPACE.sub(" ", kept).strip()


def words(text: str) -> list[str]:
    normalised = normalise(text)
    return normalised.split(" ") if normalised else []


def contains(haystack: Sequence[str], needle: Sequence[str]) -> bool:
    """Whether `needle` occurs in `haystack` as consecutive whole words."""
    return f" {' '.join(needle)} " in f" {' '.join(haystack)} "


def longest_common_run(first: Sequence[str], second: Sequence[str]) -> int:
    """The length of the longest run of consecutive words the two sequences share."""
    best = 0
    previous = [0] * (len(second) + 1)
    for word in first:
        current = [0] * (len(second) + 1)
        for index, other in enumerate(second, 1):
            if word == other:
                current[index] = previous[index - 1] + 1
                best = max(best, current[index])
        previous = current
    return best
