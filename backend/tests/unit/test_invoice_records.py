"""Typed invoice rows: money becomes exact decimals, never floats; misreads become NULL instead of failing."""

from decimal import Decimal

from app.services.invoice_service import decimal, percent


def test_amounts_become_exact_decimals():
    assert decimal(0.1) == Decimal("0.10")  # not 0.1000000000000000055511151231257827
    assert decimal(478195.37) == Decimal("478195.37")
    assert decimal("1,38,095.05") == Decimal("138095.05")
    assert decimal("Rs. 12.5") == Decimal("12.50")
    assert decimal(-0.45) == Decimal("-0.45")  # round-off can be negative
    assert decimal(2.675) == Decimal("2.68")  # half-up on the decimal text, not the binary float
    assert decimal(12, 3) == Decimal("12.000") and decimal(41.1856, 4) == Decimal("41.1856")
    assert sum(decimal(x) for x in [0.1] * 10) == Decimal("1.00")  # floats give 0.9999999999999999


def test_what_cannot_be_stored_becomes_null():
    assert decimal(None) is None and decimal("") is None and decimal("n/a") is None and decimal(True) is None
    assert decimal(1e17) is None  # a misread run of digits does not fit NUMERIC(18, 2)
    assert percent(18) == Decimal("18.00") and percent(1805) is None and percent(-5) is None
