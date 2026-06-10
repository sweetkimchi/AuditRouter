from decimal import Decimal

from auditrouter.money import parse_amount, signed_sum


def test_accounting_parens_negative():
    assert parse_amount("(1,234.50)") == Decimal("-1234.50")


def test_currency_and_separators():
    assert parse_amount("$1,234.50") == Decimal("1234.50")
    assert parse_amount(" USD 99 ") == Decimal("99.00")


def test_plain_negative_and_numbers():
    assert parse_amount("-12.5") == Decimal("-12.50")
    assert parse_amount(1234) == Decimal("1234.00")
    assert parse_amount(12.345) == Decimal("12.35")  # quantized to cents


def test_non_amounts_are_none():
    assert parse_amount("n/a") is None
    assert parse_amount("") is None
    assert parse_amount(None) is None
    assert parse_amount(True) is None
    assert parse_amount("2025-01-03") is None  # dates must not parse as money


def test_signed_sum_skips_junk_and_handles_credits():
    total = signed_sum(["100.00", "(25.00)", "n/a", None, 25])
    assert total == Decimal("100.00")
