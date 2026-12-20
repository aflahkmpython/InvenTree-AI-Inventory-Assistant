"""Checks that the numbers in an answer occur in the data which it is based on.

If a line of the answer names a part, its numbers must belong to that part: a quantity which is
attributed to the wrong part is as harmful as one which was invented. This cannot find every mistake,
e.g. if the wrong number of the right part is used. The data itself is therefore shown as well.

This module is deliberately free of InvenTree and Django imports.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal

# With optional thousands separators, e.g. "1,234.50"
NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
# The numbers of a numbered list, e.g. "1. " or "2) "
LIST_NUMBER = re.compile(r"^[ \t]*\**\d{1,3}[.)]\**[ \t]+", flags=re.MULTILINE)


def numbers_in(text: str) -> dict[Decimal, str]:
    """Return {value: text} for each of the numbers in a text."""
    return {Decimal(match.replace(",", "")): match for match in NUMBER.findall(text)}


def is_supported(value: Decimal, known: Iterable[Decimal]) -> bool:
    """Whether a number is known. It may be rounded, e.g. 12.3 or 12 for 12.345."""
    if value in known:
        return True
    exponent = value.as_tuple().exponent
    # Zero is not accepted as a rounded value: "0 in stock" and "0.4 in stock" are not the same
    return bool(value) and any(
        number.as_tuple().exponent < exponent and abs(number - value) <= Decimal(1).scaleb(exponent) / 2
        for number in known
    )


def name_pattern(names: Iterable[str]) -> re.Pattern:
    """Return a pattern which finds any of the names of a part, but not as a part of other words."""
    return re.compile("|".join(rf"(?<!\w){re.escape(name)}(?!\w)" for name in names), re.IGNORECASE)


@dataclass
class Evidence:
    """The texts on which an answer may be based."""

    texts: list[str] = field(default_factory=list)
    # For each part, the names by which it is recognised and the text with its data
    parts: list[tuple[list[str], str]] = field(default_factory=list)

    def unsupported_numbers(self, answer: str) -> list[str]:
        """Return the numbers in an answer which do not occur in the evidence."""
        general = {number for text in self.texts for number in numbers_in(text)}
        parts = [
            (name_pattern(names), set(numbers_in(text)))
            for names, text in self.parts
        ]
        every_part = set().union(*(numbers for _, numbers in parts))

        unsupported = {}
        for line in LIST_NUMBER.sub("", answer).splitlines():
            named = [numbers for pattern, numbers in parts if pattern.search(line)]
            known = general | (set().union(*named) if named else every_part)
            unsupported.update(
                {text: None for value, text in numbers_in(line).items() if not is_supported(value, known)}
            )
        return list(unsupported)
