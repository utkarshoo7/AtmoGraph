from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Mapping

IC_HS_CODES = ("854231", "854232", "854233", "854239")
MIN_YEAR = 2017
MAX_YEAR = 2025
REQUIRED_COLUMNS = ("reporter", "partner", "period", "hs_code", "import_value_usd")


def iter_months(start: str, end: str) -> list[str]:
    def parse(value: str) -> tuple[int, int]:
        if not re.fullmatch(r"\d{6}", value):
            raise ValueError(f"period must use YYYYMM format: {value!r}")
        year, month = int(value[:4]), int(value[4:])
        if not MIN_YEAR <= year <= MAX_YEAR or not 1 <= month <= 12:
            raise ValueError(f"period must be between 201701 and 202512: {value!r}")
        return year, month

    year, month = parse(start)
    end_year, end_month = parse(end)
    if (year, month) > (end_year, end_month):
        raise ValueError("start period must not be later than end period")

    months = []
    while (year, month) <= (end_year, end_month):
        months.append(f"{year:04d}{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return months


def _text(row: Mapping[str, object], field: str, row_number: int) -> str:
    value = row.get(field)
    if value is None or not str(value).strip():
        raise ValueError(f"Row {row_number}: missing required field {field!r}")
    return str(value).strip()


def _nonnegative(value: object, field: str, row_number: int, *, optional: bool = False) -> float | None:
    if value is None or not str(value).strip():
        if optional:
            return None
        raise ValueError(f"Row {row_number}: missing numeric field {field!r}")
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Row {row_number}: {field!r} must be numeric, got {value!r}") from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"Row {row_number}: {field!r} must be finite and non-negative")
    return number


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def audit_coverage(path: Path, *, start_period: str = "201701", end_period: str = "202512") -> dict:
    months = iter_months(start_period, end_period)
    required_months = set(months)

    if not path.is_file():
        raise ValueError(f"file not found: {path}")

    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("CSV is empty or has no header row")
        reader.fieldnames = [name.strip() if name else "" for name in reader.fieldnames]
        if any(not name for name in reader.fieldnames):
            raise ValueError("CSV contains a blank column name")
        if len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("CSV contains duplicate column names")
        missing = sorted(set(REQUIRED_COLUMNS).difference(reader.fieldnames))
        if missing:
            raise ValueError(f"CSV is missing required columns: {missing}")

        rows = []
        for row_number, row in enumerate(reader, start=2):
            if None in row:
                raise ValueError(f"Row {row_number}: contains more values than the header defines")
            reporter = _text(row, "reporter", row_number)
            if reporter == "0":
                raise ValueError(
                    f"Row {row_number}: reporter 0 is the UN Comtrade World aggregate; "
                    "use individual reporting economies"
                )
            partner = _text(row, "partner", row_number)
            if partner == "0":
                raise ValueError(
                    f"Row {row_number}: partner 0 is the UN Comtrade World aggregate; "
                    "exclude it from the bilateral panel"
                )
            period = _text(row, "period", row_number)
            hs_code_raw = _text(row, "hs_code", row_number)
            hs_code = hs_code_raw.replace(".", "")
            if not re.fullmatch(r"\d{6}", hs_code) or hs_code not in IC_HS_CODES:
                raise ValueError(f"Row {row_number}: hs_code {hs_code_raw!r} is outside the AtmoGraph six-digit IC scope")
            if not re.fullmatch(r"\d{6}", period):
                raise ValueError(f"Row {row_number}: period must use YYYYMM format, got {period!r}")
            year, month = int(period[:4]), int(period[4:])
            if not MIN_YEAR <= year <= MAX_YEAR or not 1 <= month <= 12:
                raise ValueError(f"Row {row_number}: invalid period {period!r}")
            if period not in required_months:
                raise ValueError(f"Row {row_number}: period {period} is outside requested audit window")
            import_value = _nonnegative(row.get("import_value_usd"), "import_value_usd", row_number)
            quantity = _nonnegative(row.get("quantity_tonnes"), "quantity_tonnes", row_number, optional=True)
            rows.append({
                "reporter": reporter,
                "reporter_name": str(row.get("reporter_name") or "").strip(),
                "partner": partner,
                "period": period,
                "hs_code": hs_code,
                "import_value_usd": import_value,
                "quantity_tonnes": quantity,
                "classification_code": str(row.get("classification_code") or "").strip(),
            })

    if not rows:
        raise ValueError("CSV contains a header but no data rows")

    classifications = sorted({r["classification_code"] for r in rows if r["classification_code"]})
    if len(classifications) > 1:
        raise ValueError(f"mixed HS classifications in one panel: {classifications}")

    reporters = sorted({r["reporter"] for r in rows})
    reporter_names = {}
    for row in rows:
        if row["reporter_name"]:
            reporter_names.setdefault(row["reporter"], row["reporter_name"])

    by_reporter = defaultdict(list)
    by_reporter_hs = defaultdict(list)
    by_hs = defaultdict(list)
    by_month = defaultdict(list)
    reporter_months = defaultdict(set)
    reporter_hs_months = defaultdict(set)
    duplicate_counts = Counter()
    for row in rows:
        reporter = row["reporter"]
        hs_code = row["hs_code"]
        period = row["period"]
        by_reporter[reporter].append(row)
        by_reporter_hs[(reporter, hs_code)].append(row)
        by_hs[hs_code].append(row)
        by_month[period].append(row)
        reporter_months[reporter].add(period)
        reporter_hs_months[(reporter, hs_code)].add(period)
        duplicate_counts[(reporter, row["partner"], period, hs_code)] += 1

    def group_metrics(group_rows: list[dict], observed_months: set[str]) -> dict:
        quantity_rows = sum(row["quantity_tonnes"] is not None for row in group_rows)
        return {
            "row_count": len(group_rows),
            "partner_count": len({row["partner"] for row in group_rows}),
            "observed_month_count": len(observed_months),
            "expected_month_count": len(months),
            "month_coverage_ratio": _ratio(len(observed_months), len(months)),
            "missing_months": [month for month in months if month not in observed_months],
            "quantity_present_rows": quantity_rows,
            "quantity_missing_rows": len(group_rows) - quantity_rows,
            "quantity_row_coverage_ratio": _ratio(quantity_rows, len(group_rows)),
        }

    reporter_coverage = []
    for reporter in reporters:
        metrics = group_metrics(by_reporter[reporter], reporter_months[reporter])
        reporter_coverage.append({
            "reporter": reporter,
            "reporter_name": reporter_names.get(reporter, ""),
            **metrics,
        })

    reporter_hs6_coverage = []
    for reporter in reporters:
        for hs_code in IC_HS_CODES:
            group_rows = by_reporter_hs.get((reporter, hs_code), [])
            observed = reporter_hs_months.get((reporter, hs_code), set())
            reporter_hs6_coverage.append({
                "reporter": reporter,
                "hs_code": hs_code,
                **group_metrics(group_rows, observed),
            })

    hs6_coverage = []
    for hs_code in IC_HS_CODES:
        group_rows = by_hs.get(hs_code, [])
        active_reporters = {row["reporter"] for row in group_rows}
        observed_reporter_months = {
            (row["reporter"], row["period"]) for row in group_rows
        }
        quantity_rows = sum(row["quantity_tonnes"] is not None for row in group_rows)
        expected = len(reporters) * len(months)
        hs6_coverage.append({
            "hs_code": hs_code,
            "row_count": len(group_rows),
            "reporter_count": len(active_reporters),
            "partner_count": len({row["partner"] for row in group_rows}),
            "observed_reporter_month_count": len(observed_reporter_months),
            "expected_reporter_month_count": expected,
            "reporter_month_coverage_ratio": _ratio(len(observed_reporter_months), expected),
            "quantity_present_rows": quantity_rows,
            "quantity_missing_rows": len(group_rows) - quantity_rows,
            "quantity_row_coverage_ratio": _ratio(quantity_rows, len(group_rows)),
        })

    monthly_coverage = []
    for period in months:
        group_rows = by_month.get(period, [])
        monthly_coverage.append({
            "period": period,
            "row_count": len(group_rows),
            "reporter_count": len({row["reporter"] for row in group_rows}),
            "partner_count": len({row["partner"] for row in group_rows}),
            "hs6_codes": sorted({row["hs_code"] for row in group_rows}),
        })

    duplicate_key_count = sum(count > 1 for count in duplicate_counts.values())
    quantity_rows = sum(row["quantity_tonnes"] is not None for row in rows)
    observed_reporter_months = sum(len(periods) for periods in reporter_months.values())
    expected_reporter_months = len(reporters) * len(months)

    return {
        "input_file": str(path),
        "period_window": {"start": start_period, "end": end_period, "expected_month_count": len(months)},
        "classification_codes": classifications,
        "summary": {
            "row_count": len(rows),
            "reporter_count": len(reporters),
            "partner_count": len({row["partner"] for row in rows}),
            "hs6_codes_observed": sorted({row["hs_code"] for row in rows}),
            "observed_reporter_month_count": observed_reporter_months,
            "expected_reporter_month_count": expected_reporter_months,
            "reporter_month_coverage_ratio": _ratio(observed_reporter_months, expected_reporter_months),
            "quantity_present_rows": quantity_rows,
            "quantity_missing_rows": len(rows) - quantity_rows,
            "quantity_row_coverage_ratio": _ratio(quantity_rows, len(rows)),
            "duplicate_observation_key_count": duplicate_key_count,
        },
        "reporter_coverage": reporter_coverage,
        "reporter_hs6_coverage": reporter_hs6_coverage,
        "hs6_coverage": hs6_coverage,
        "monthly_coverage": monthly_coverage,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit monthly reporter, partner, HS6 and quantity coverage in a normalized UN Comtrade panel."
    )
    parser.add_argument(
        "input_csv",
        nargs="?",
        type=Path,
        default=Path("data/comtrade/ic_imports_monthly.csv"),
        help="normalized Comtrade CSV (default: data/comtrade/ic_imports_monthly.csv)",
    )
    parser.add_argument("--start-period", default="201701", help="first expected month, YYYYMM")
    parser.add_argument("--end-period", default="202512", help="last expected month, YYYYMM")
    parser.add_argument("--output", type=Path, help="optional JSON report path; defaults to stdout")
    args = parser.parse_args(argv)

    try:
        report = audit_coverage(args.input_csv, start_period=args.start_period, end_period=args.end_period)
    except (OSError, csv.Error, ValueError) as exc:
        print(f"coverage audit failed: {exc}", file=sys.stderr)
        return 2

    rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        print(json.dumps({"report": str(args.output), "summary": report["summary"]}, indent=2))
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
