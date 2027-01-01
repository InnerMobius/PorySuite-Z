"""A species' gender ratio: the number the game stores and its C spelling.

``PERCENT_FEMALE(p)`` is ``min(254, ((p * 255) / 100))`` stored in a byte, and
C drops the fraction: 50% is 127 and 12.5% is 31, not 128 and 32.
"""
from __future__ import annotations

MALE, FEMALE, GENDERLESS = 0, 254, 255


def from_percent(percent) -> int:
    """What the game stores for ``PERCENT_FEMALE(percent)``."""
    return int(min(FEMALE, float(percent) * 255 / 100))


def to_c(value) -> str:
    """The C that compiles to exactly *value*."""
    if value == GENDERLESS:
        return "MON_GENDERLESS"
    if value == MALE:
        return "MON_MALE"
    if value == FEMALE:
        return "MON_FEMALE"
    # The eighths FireRed's own species use, then the shortest percentage.
    eighth = round(value * 8 / 255) * 12.5
    if from_percent(eighth) == value:
        return f"PERCENT_FEMALE({eighth:g})"
    for places in (0, 1, 2, 3):
        step = 10 ** -places
        low = round(value * 100 / 255, places)
        for cand in (low, round(low + step, places)):
            if from_percent(cand) == value:
                return ("PERCENT_FEMALE("
                        + (f"{cand:.{places}f}" if places else str(int(cand)))
                        + ")")
    return str(value)
