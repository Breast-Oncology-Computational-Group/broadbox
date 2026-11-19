"""The budget a `not sure` answer gives (contract 4.3 and 4.5, B3): "a quarter of everything the agent could
ask for, where that can be counted"."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal


def not_sure_budget(possible_requests: int) -> int:
    """A quarter of the possible requests, rounded to the nearest whole number with halves rounded up, and at
    least 1: 240 gives 60, 106 gives 27 (26.5 rounded up), 2 gives 1."""
    quarter = (Decimal(int(possible_requests)) / 4).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return max(1, int(quarter))
