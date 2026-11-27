"""Validation helpers for UN Comtrade M49 country identifiers."""

from __future__ import annotations

import re


def validate_m49_code(
    value: object,
    *,
    field: str,
    row_number: int | None = None,
    allow_world: bool = False,
) -> str:
    """Validate a Comtrade M49 code while preserving its text representation."""
    prefix = f"Row {row_number}: " if row_number is not None else ""
    raw = "" if value is None else str(value).strip()
    if not raw:
        raise ValueError(f"{prefix}{field} must be a non-empty UN M49 numeric code")
    if not re.fullmatch(r"\d{1,3}", raw):
        raise ValueError(
            f"{prefix}{field} must be a 1-3 digit UN M49 numeric code, got {raw!r}"
        )
    if int(raw) == 0:
        if allow_world:
            return "0"
        raise ValueError(
            f"{prefix}{field} code 0 is the UN Comtrade World aggregate, "
            "not a bilateral country"
        )
    return raw
