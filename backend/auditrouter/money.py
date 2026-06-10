"""Deterministic money arithmetic.

Engine invariant: the LLM names the source cells; THIS module does the math.
Handles accounting-parens negatives, currency symbols, thousands separators,
credit-memo signs. Everything is Decimal, quantized to cents.
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENTS = Decimal("0.01")

_CLEAN_RE = re.compile(r"[,$\s]|(?i:usd)")


def parse_amount(value: object) -> Decimal | None:
    """Parse a cell value into a signed Decimal, or None if not an amount.

    "(1,234.50)" -> -1234.50 (accounting negative)
    "$1,234.50"  -> 1234.50
    "-12.5"      -> -12.50
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            return Decimal(str(value)).quantize(CENTS, rounding=ROUND_HALF_UP)
        except InvalidOperation:
            return None
    s = str(value).strip()
    if not s:
        return None
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1]
    s = _CLEAN_RE.sub("", s)
    if s.startswith("-"):
        negative = not negative if negative else True
        s = s[1:]
    if not s or not re.fullmatch(r"\d+(\.\d+)?", s):
        return None
    try:
        amount = Decimal(s).quantize(CENTS, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None
    return -amount if negative else amount


def signed_sum(values: list[object]) -> Decimal:
    """Sum a list of cell values, skipping non-amounts."""
    total = Decimal("0")
    for v in values:
        amount = parse_amount(v)
        if amount is not None:
            total += amount
    return total.quantize(CENTS, rounding=ROUND_HALF_UP)


def fmt(amount: Decimal | None) -> str:
    if amount is None:
        return ""
    return str(amount.quantize(CENTS, rounding=ROUND_HALF_UP))
