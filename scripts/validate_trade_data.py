from __future__ import annotations

import argparse
import csv
import json
import math
import re
from collections import defaultdict
from pathlib import Path
from typing import Mapping

try:
    from .comtrade_ids import validate_m49_code
except ImportError:  # Support direct execution as `python scripts/validate_trade_data.py`.
    from comtrade_ids import validate_m49_code


IC_HS_CODES = frozenset({"854231", "854232", "854233", "854239"})
MIN_YEAR = 2017
MAX_YEAR = 2025
REQUIRED_COLUMNS = (
    "reporter",
    "partner",
    "period",
    "hs_code",
    "import_value_usd",
)


def _add_error(report: dict, message: str) -> None:
    report["errors"].append(message)


def _add_warning(report: dict, message: str) -> None:
    report["warnings"].append(message)


def _required_text(row: Mapping[str, object], field: str) -> str | None:
    value = row.get(field)
    if value is None or not str(value).strip():
        return None
    return str(value).strip()


def _nonnegative_number(
    value: object, field: str, row_number: int, *, optional: bool = False
) -> float | None:
    if value is None or str(value).strip() == "":
        if optional:
            return None
        raise ValueError(f"Row {row_number}: missing numeric field '{field}'")

    try:
        number = float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Row {row_number}: '{field}' must be numeric, got {value!r}"
        ) from exc

    if not math.isfinite(number) or number < 0:
        raise ValueError(
            f"Row {row_number}: '{field}' must be finite and non-negative"
        )
    return number


def _normalize_hs_code(value: str) -> str | None:
    code = value.replace(".", "")
    if not re.fullmatch(r"\d{6}", code):
        return None
    return code


def _finish(report: dict, duplicate_key_count: int = 0) -> dict:
    report["summary"] = {
        "row_count": report["rows"],
        "error_count": len(report["errors"]),
        "warning_count": len(report["warnings"]),
        "duplicate_key_count": duplicate_key_count,
        "quantity_missing_rows": report["quantity_missing_rows"],
        "hs6_codes": sorted(report["hs6_codes"]),
        "period_range": (
            {
                "start": min(report["periods"]),
                "end": max(report["periods"]),
            }
            if report["periods"]
            else None
        ),
        "valid": not report["errors"],
    }
    del report["hs6_codes"]
    del report["periods"]
    del report["quantity_missing_rows"]
    return report


def validate_trade_csv(path: Path) -> dict:
    """Validate AtmoGraph's normalized, import-only monthly HS 8542 CSV."""
    report = {
        "file": str(path),
        "rows": 0,
        "errors": [],
        "warnings": [],
        "quantity_missing_rows": 0,
        "hs6_codes": set(),
        "periods": [],
    }

    if not path.is_file():
        _add_error(report, f"file not found: {path}")
        return _finish(report)

    duplicate_groups: dict[tuple[str, str, str, str], dict[str, int]] = defaultdict(
        lambda: {"rows": 0, "quantity_present": 0, "quantity_missing": 0}
    )

    try:
        with path.open("r", newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None:
                _add_error(report, "CSV is empty or has no header row")
                return _finish(report)

            reader.fieldnames = [name.strip() if name else "" for name in reader.fieldnames]
            if any(not name for name in reader.fieldnames):
                _add_error(report, "CSV contains a blank column name")
                return _finish(report)
            if len(reader.fieldnames) != len(set(reader.fieldnames)):
                _add_error(report, "CSV contains duplicate column names")
                return _finish(report)

            missing = sorted(set(REQUIRED_COLUMNS).difference(reader.fieldnames))
            if missing:
                _add_error(report, f"missing required columns: {missing}")
                return _finish(report)

            for row_number, row in enumerate(reader, start=2):
                report["rows"] += 1
                if None in row:
                    _add_error(
                        report,
                        f"Row {row_number}: contains more values than the header defines",
                    )
                    continue

                reporter = _required_text(row, "reporter")
                partner = _required_text(row, "partner")
                period = _required_text(row, "period")
                hs_code_raw = _required_text(row, "hs_code")
                row_valid = True

                for field, value in (
                    ("reporter", reporter),
                    ("partner", partner),
                    ("period", period),
                    ("hs_code", hs_code_raw),
                ):
                    if value is None:
                        _add_error(report, f"Row {row_number}: missing required field '{field}'")
                        row_valid = False

                for field, value in (("reporter", reporter), ("partner", partner)):
                    if value is None:
                        continue
                    try:
                        code = validate_m49_code(
                            value, field=field, row_number=row_number
                        )
                    except ValueError as exc:
                        _add_error(report, str(exc))
                        row_valid = False
                    else:
                        if field == "reporter":
                            reporter = code
                        else:
                            partner = code

                hs_code = _normalize_hs_code(hs_code_raw) if hs_code_raw else None
                if hs_code_raw and hs_code is None:
                    _add_error(
                        report,
                        f"Row {row_number}: hs_code must be a six-digit code, got {hs_code_raw!r}",
                    )
                    row_valid = False
                elif hs_code and hs_code not in IC_HS_CODES:
                    _add_error(
                        report,
                        f"Row {row_number}: hs_code {hs_code!r} is outside the AtmoGraph IC scope",
                    )
                    row_valid = False

                if period:
                    if not re.fullmatch(r"\d{6}", period):
                        _add_error(
                            report,
                            f"Row {row_number}: period must use YYYYMM format, got {period!r}",
                        )
                        row_valid = False
                    else:
                        year, month = int(period[:4]), int(period[4:])
                        if not MIN_YEAR <= year <= MAX_YEAR or not 1 <= month <= 12:
                            _add_error(
                                report,
                                f"Row {row_number}: period {period!r} is outside the valid {MIN_YEAR}-{MAX_YEAR} monthly window",
                            )
                            row_valid = False
                        else:
                            report["periods"].append(period)

                try:
                    _nonnegative_number(row.get("import_value_usd"), "import_value_usd", row_number)
                except ValueError as exc:
                    _add_error(report, str(exc))
                    row_valid = False

                quantity_value = row.get("quantity_tonnes")
                quantity_missing = quantity_value is None or not str(quantity_value).strip()
                try:
                    quantity = _nonnegative_number(
                        quantity_value,
                        "quantity_tonnes",
                        row_number,
                        optional=True,
                    )
                except ValueError as exc:
                    _add_error(report, str(exc))
                    row_valid = False
                    quantity = None

                if quantity_missing:
                    report["quantity_missing_rows"] += 1
                if hs_code:
                    report["hs6_codes"].add(hs_code)

                if row_valid and reporter and partner and period and hs_code:
                    key = (reporter, partner, period, hs_code)
                    group = duplicate_groups[key]
                    group["rows"] += 1
                    group["quantity_present" if quantity is not None else "quantity_missing"] += 1

    except (OSError, UnicodeError, csv.Error) as exc:
        _add_error(report, f"could not read CSV: {exc}")
        return _finish(report)

    if report["rows"] == 0:
        _add_error(report, "CSV contains a header but no data rows")

    duplicate_keys = 0
    for key, counts in sorted(duplicate_groups.items()):
        if counts["rows"] > 1:
            duplicate_keys += 1
            _add_warning(
                report,
                f"duplicate observation key {key!r} appears {counts['rows']} times; confirm source dimensions before aggregation",
            )
            if counts["quantity_present"] and counts["quantity_missing"]:
                _add_warning(
                    report,
                    f"duplicate observation key {key!r} has mixed quantity coverage; summed quantity would be partial",
                )

    return _finish(report, duplicate_keys)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate AtmoGraph's normalized monthly UN Comtrade IC import CSV."
    )
    parser.add_argument(
        "input_csv",
        nargs="?",
        type=Path,
        default=Path("data/comtrade/ic_imports_monthly.csv"),
        help="normalized CSV path (default: data/comtrade/ic_imports_monthly.csv)",
    )
    parser.add_argument(
        "--strict-warnings",
        action="store_true",
        help="return exit code 1 when duplicate-key warnings are present",
    )
    args = parser.parse_args(argv)
    report = validate_trade_csv(args.input_csv)
    print(json.dumps(report, indent=2, sort_keys=True))
    if report["errors"] or (args.strict_warnings and report["warnings"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
