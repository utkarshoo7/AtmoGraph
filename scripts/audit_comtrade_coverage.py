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

try:
    from .comtrade_ids import validate_m49_code
except ImportError:  # Support direct execution as `python scripts/audit_comtrade_coverage.py`.
    from comtrade_ids import validate_m49_code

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


def _load_query_manifest(path: Path) -> dict:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read Comtrade manifest {path}: {exc}") from exc
    if not isinstance(manifest, dict):
        raise ValueError("Comtrade manifest root must be a JSON object")
    if manifest.get("version") != 1:
        raise ValueError("unsupported Comtrade manifest version")
    classification = manifest.get("classification_code")
    if classification not in {"H5", "H6"}:
        raise ValueError("manifest classification_code must be H5 or H6")
    completed = manifest.get("completed")
    if not isinstance(completed, dict):
        raise ValueError("manifest completed field must be a JSON object")

    parsed = {}
    for key, entry in completed.items():
        if not isinstance(key, str) or key.count(":") != 1:
            raise ValueError(f"invalid completed-query key in manifest: {key!r}")
        reporter_raw, period = key.split(":", 1)
        reporter = validate_m49_code(reporter_raw, field="reporter")
        if not re.fullmatch(r"\d{6}", period):
            raise ValueError(f"invalid period in manifest completed-query key: {key!r}")
        year, month = int(period[:4]), int(period[4:])
        if not MIN_YEAR <= year <= MAX_YEAR or not 1 <= month <= 12:
            raise ValueError(f"period outside supported range in manifest: {period!r}")
        if not isinstance(entry, dict):
            raise ValueError(f"manifest completed entry {key!r} must be a JSON object")
        row_count = entry.get("row_count")
        if isinstance(row_count, bool) or not isinstance(row_count, int) or row_count < 0:
            raise ValueError(f"manifest completed entry {key!r} needs a non-negative integer row_count")
        parsed[(reporter, period)] = row_count

    return {"classification_code": classification, "completed": parsed}


def audit_coverage(
    path: Path,
    *,
    start_period: str = "201701",
    end_period: str = "202512",
    manifest_path: Path | None = None,
) -> dict:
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
            reporter = validate_m49_code(
                _text(row, "reporter", row_number),
                field="reporter",
                row_number=row_number,
            )
            partner = validate_m49_code(
                _text(row, "partner", row_number),
                field="partner",
                row_number=row_number,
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

    query_manifest = _load_query_manifest(manifest_path) if manifest_path else None
    query_row_counts = Counter((row["reporter"], row["period"]) for row in rows)
    completed_queries = {}
    if query_manifest is not None:
        for key, row_count in query_manifest["completed"].items():
            reporter, period = key
            if period not in required_months:
                continue
            actual_count = query_row_counts.get(key, 0)
            if actual_count != row_count:
                raise ValueError(
                    f"manifest row_count for {reporter}:{period} is {row_count}, "
                    f"but the normalized CSV contains {actual_count} rows"
                )
            completed_queries[key] = row_count

    if not rows and not completed_queries:
        if query_manifest is None:
            raise ValueError("CSV contains a header but no data rows")
        raise ValueError("CSV has no data rows and the manifest has no completed queries in the requested window")

    classifications = sorted({r["classification_code"] for r in rows if r["classification_code"]})
    if query_manifest is not None:
        manifest_classification = query_manifest["classification_code"]
        if classifications and classifications != [manifest_classification]:
            raise ValueError(
                f"manifest classification {manifest_classification} does not match CSV classifications {classifications}"
            )
        if not classifications:
            classifications = [manifest_classification]
    if len(classifications) > 1:
        raise ValueError(f"mixed HS classifications in one panel: {classifications}")

    untracked_observed_queries = set(query_row_counts).difference(completed_queries)
    completed_by_reporter = defaultdict(set)
    completed_empty_by_reporter = defaultdict(set)
    for (reporter, period), row_count in completed_queries.items():
        completed_by_reporter[reporter].add(period)
        if row_count == 0:
            completed_empty_by_reporter[reporter].add(period)

    reporter_set = {r["reporter"] for r in rows}
    reporter_set.update(reporter for reporter, _ in completed_queries)
    reporters = sorted(reporter_set)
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
        query_fields = {}
        if query_manifest is not None:
            observed = reporter_months[reporter]
            completed = completed_by_reporter[reporter]
            query_fields = {
                "completed_query_months": sorted(completed),
                "completed_query_without_rows_months": sorted(completed_empty_by_reporter[reporter]),
                "untracked_observed_months": sorted(observed.difference(completed)),
                "no_completion_evidence_months": sorted(set(months).difference(completed).difference(observed)),
            }
        reporter_coverage.append({
            "reporter": reporter,
            "reporter_name": reporter_names.get(reporter, ""),
            **metrics,
            **query_fields,
        })

    reporter_hs6_coverage = []
    for reporter in reporters:
        for hs_code in IC_HS_CODES:
            group_rows = by_reporter_hs.get((reporter, hs_code), [])
            observed = reporter_hs_months.get((reporter, hs_code), set())
            query_fields = {}
            if query_manifest is not None:
                completed = completed_by_reporter[reporter]
                query_fields = {
                    "completed_query_without_hs6_rows_months": sorted(completed.difference(observed)),
                    "untracked_observed_months": sorted(observed.difference(completed)),
                    "no_completion_evidence_months": sorted(set(months).difference(completed).difference(observed)),
                }
            reporter_hs6_coverage.append({
                "reporter": reporter,
                "hs_code": hs_code,
                **group_metrics(group_rows, observed),
                **query_fields,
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
        monthly_item = {
            "period": period,
            "row_count": len(group_rows),
            "reporter_count": len({row["reporter"] for row in group_rows}),
            "partner_count": len({row["partner"] for row in group_rows}),
            "hs6_codes": sorted({row["hs_code"] for row in group_rows}),
        }
        if query_manifest is not None:
            period_queries = [
                (key, count) for key, count in completed_queries.items() if key[1] == period
            ]
            monthly_item["completed_reporter_query_count"] = len(period_queries)
            monthly_item["completed_queries_without_rows_count"] = sum(count == 0 for _, count in period_queries)
        monthly_coverage.append(monthly_item)

    duplicate_key_count = sum(count > 1 for count in duplicate_counts.values())
    quantity_rows = sum(row["quantity_tonnes"] is not None for row in rows)
    observed_reporter_months = sum(len(periods) for periods in reporter_months.values())
    expected_reporter_months = len(reporters) * len(months)

    query_tracking = {
        "available": False,
        "note": (
            "Without the downloader manifest, a month with no normalized rows cannot be "
            "distinguished as unqueried versus a completed query with no bilateral rows."
        ),
    }
    if query_manifest is not None:
        expected_query_count = len(reporters) * len(months)
        query_tracking = {
            "available": True,
            "manifest_file": str(manifest_path),
            "completed_reporter_month_count": len(completed_queries),
            "completed_with_bilateral_rows_count": sum(count > 0 for count in completed_queries.values()),
            "completed_without_bilateral_rows_count": sum(count == 0 for count in completed_queries.values()),
            "observed_without_manifest_completion_count": len(untracked_observed_queries),
            "without_completion_evidence_count": max(
                0, expected_query_count - len(completed_queries) - len(untracked_observed_queries)
            ),
        }

    return {
        "input_file": str(path),
        "period_window": {"start": start_period, "end": end_period, "expected_month_count": len(months)},
        "classification_codes": classifications,
        "query_tracking": query_tracking,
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
    parser.add_argument(
        "--manifest",
        type=Path,
        help="optional downloader manifest; distinguishes completed empty queries from months without completion evidence",
    )
    parser.add_argument("--output", type=Path, help="optional JSON report path; defaults to stdout")
    args = parser.parse_args(argv)

    try:
        report = audit_coverage(
            args.input_csv,
            start_period=args.start_period,
            end_period=args.end_period,
            manifest_path=args.manifest,
        )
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
