"""Amounts in the bank export. See README.md."""

import re

_AMOUNT = re.compile(r"(-?)(\d+)\.(\d{2})")


def parse_amount(text):
    match = _AMOUNT.fullmatch(text.strip())
    if not match:
        raise ValueError(f"not an amount: {text!r}")
    sign, units, cents = match.groups()
    value = int(units) * 100 + int(cents)
    return -value if sign else value
