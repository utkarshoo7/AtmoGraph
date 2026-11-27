from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

try:
    from .comtrade_ids import validate_m49_code
except ImportError:  # Support direct execution as `python scripts/download_comtrade.py`.
    from comtrade_ids import validate_m49_code

API_BASE = "https://comtradeapi.un.org/data/v1/get/C/M"
API_KEY_ENV = "UN_COMTRADE_API_KEY"
HS_CODES = ("854231", "854232", "854233", "854239")
CLASSIFICATIONS = ("H5", "H6")
MAX_RECORDS = 100_000
DAILY_CALL_LIMIT = 500
IST = dt.timezone(dt.timedelta(hours=5, minutes=30), name="Asia/Kolkata")
CSV_FIELDS = (
    "reporter", "partner", "period", "hs_code", "import_value_usd",
    "quantity_tonnes", "reporter_name", "partner_name", "classification_code",
    "net_weight_kg", "net_weight_estimated", "primary_quantity",
    "primary_quantity_unit", "primary_quantity_estimated", "is_reported",
    "is_aggregate", "is_original_classification", "source_query", "retrieved_at_utc",
)


class ComtradeDownloadError(RuntimeError):
    pass


def validate_period(value: str) -> str:
    if not re.fullmatch(r"\d{6}", value):
        raise ValueError("period must use YYYYMM")
    year, month = int(value[:4]), int(value[4:])
    if not 2017 <= year <= 2025 or not 1 <= month <= 12:
        raise ValueError("period must be between 201701 and 202512")
    return value


def parse_reporters(value: str) -> list[str]:
    raw_codes = [part.strip() for part in value.split(",") if part.strip()]
    if not raw_codes or any(not re.fullmatch(r"\d{1,3}", code) or int(code) == 0 for code in raw_codes):
        raise ValueError("provide comma-separated positive 1–3 digit M49 reporter codes")
    reporters = [str(int(code)) for code in raw_codes]
    if len(reporters) != len(set(reporters)):
        raise ValueError("reporter codes must not contain duplicates")
    return reporters


def iter_months(start: str, end: str) -> list[str]:
    validate_period(start)
    validate_period(end)
    if start > end:
        raise ValueError("start period must not be later than end period")
    year, month = int(start[:4]), int(start[4:])
    end_year, end_month = int(end[:4]), int(end[4:])
    result = []
    while (year, month) <= (end_year, end_month):
        result.append(f"{year:04d}{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return result


def request_parameters(reporter: str, period: str) -> dict[str, str]:
    return {
        "reporterCode": reporter,
        "period": period,
        "cmdCode": ",".join(HS_CODES),
        "flowCode": "M",
        "maxrecords": str(MAX_RECORDS),
    }


def request_url(classification: str, reporter: str, period: str) -> str:
    if classification not in CLASSIFICATIONS:
        raise ValueError(f"classification must be one of {CLASSIFICATIONS}")
    return f"{API_BASE}/{classification}?{urllib.parse.urlencode(request_parameters(reporter, period))}"


def fetch_json(url: str, api_key: str, timeout: int = 30) -> dict:
    request = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "Ocp-Apim-Subscription-Key": api_key,
        "User-Agent": "AtmoGraph-Comtrade-downloader/1.0",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
    except urllib.error.HTTPError as exc:
        raise ComtradeDownloadError(f"UN Comtrade returned HTTP {exc.code}; check API key, query and quota") from exc
    except urllib.error.URLError as exc:
        raise ComtradeDownloadError(f"UN Comtrade request failed: {exc.reason}") from exc
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ComtradeDownloadError("UN Comtrade returned a non-JSON response") from exc
    if not isinstance(data, dict):
        raise ComtradeDownloadError("UN Comtrade response must be a JSON object")
    return data


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _number(value: object, field: str, *, optional: bool = False) -> float | None:
    if value is None or _text(value) == "":
        if optional:
            return None
        raise ComtradeDownloadError(f"response is missing required field {field}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ComtradeDownloadError(f"response field {field} is not numeric: {value!r}") from exc
    if not math.isfinite(number) or number < 0:
        raise ComtradeDownloadError(f"response field {field} must be finite and non-negative")
    return number


def normalize_response(payload: dict, *, reporter: str, period: str,
                       classification: str, source_query: str,
                       retrieved_at_utc: str) -> list[dict[str, str]]:
    if _text(payload.get("error")):
        raise ComtradeDownloadError(f"UN Comtrade API error: {_text(payload['error'])}")
    records = payload.get("data")
    if not isinstance(records, list):
        raise ComtradeDownloadError("UN Comtrade response has no data array")
    try:
        count = int(payload.get("count", len(records)))
    except (TypeError, ValueError) as exc:
        raise ComtradeDownloadError("UN Comtrade response count is not an integer") from exc
    if count != len(records):
        raise ComtradeDownloadError(f"response count ({count}) differs from returned rows ({len(records)}); refusing partial data")
    if count >= MAX_RECORDS:
        raise ComtradeDownloadError(f"response reached the {MAX_RECORDS:,}-record cap; split the query")

    rows = []
    for index, record in enumerate(records, 1):
        if not isinstance(record, dict):
            raise ComtradeDownloadError(f"response row {index} is not an object")
        checks = {
            "reporterCode": reporter,
            "period": period,
            "flowCode": "M",
            "classificationCode": classification,
        }
        for field, expected in checks.items():
            actual = _text(record.get(field)).upper() if field == "flowCode" else _text(record.get(field))
            if actual != expected:
                raise ComtradeDownloadError(f"response row {index} {field}={actual!r}, expected {expected!r}")
        hs_code = _text(record.get("cmdCode")).replace(".", "")
        if hs_code not in HS_CODES:
            raise ComtradeDownloadError(f"response row {index} has out-of-scope HS code {hs_code!r}")
        # With no partnerCode filter, Comtrade returns individual partners plus World (0).
        try:
            partner = validate_m49_code(
                record.get("partnerCode"),
                field="partnerCode",
                row_number=index,
                allow_world=True,
            )
        except ValueError as exc:
            raise ComtradeDownloadError(str(exc)) from exc
        if partner == "0":
            continue
        value = _number(record.get("primaryValue"), "primaryValue")
        net_weight = _number(record.get("netWgt"), "netWgt", optional=True)
        # UN Comtrade net weight is in kg. Zero is retained as source metadata,
        # but not interpreted as an observed quantity in tonnes.
        tonnes = net_weight / 1000 if net_weight is not None and net_weight > 0 else None
        rows.append({
            "reporter": reporter,
            "partner": partner,
            "period": period,
            "hs_code": hs_code,
            "import_value_usd": format(value, ".15g"),
            "quantity_tonnes": "" if tonnes is None else format(tonnes, ".15g"),
            "reporter_name": _text(record.get("reporterDesc")),
            "partner_name": _text(record.get("partnerDesc")),
            "classification_code": classification,
            "net_weight_kg": "" if net_weight is None else format(net_weight, ".15g"),
            "net_weight_estimated": _text(record.get("isnetWgtEstimated")),
            "primary_quantity": _text(record.get("qty")),
            "primary_quantity_unit": _text(record.get("qtyUnitAbbr")),
            "primary_quantity_estimated": _text(record.get("isQtyEstimated")),
            "is_reported": _text(record.get("isReported")),
            "is_aggregate": _text(record.get("isAggregate")),
            "is_original_classification": _text(record.get("isOriginalClassification")),
            "source_query": source_query,
            "retrieved_at_utc": retrieved_at_utc,
        })
    return rows


def _atomic_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
        temporary.replace(path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def _write_json(path: Path, value: dict) -> None:
    _atomic_text(path, json.dumps(value, indent=2, sort_keys=True) + "\n")


def _write_csv(path: Path, rows) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    count = 0
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
                count += 1
        temporary.replace(path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    return count


def _load_manifest(path: Path, classification: str) -> dict:
    if path.exists():
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ComtradeDownloadError(f"cannot read manifest {path}: {exc}") from exc
        if not isinstance(manifest, dict):
            raise ComtradeDownloadError("manifest root must be a JSON object")
        if manifest.get("version") != 1:
            raise ComtradeDownloadError("unsupported Comtrade manifest version")
        if manifest.get("classification_code") != classification:
            raise ComtradeDownloadError("output directory already contains another HS classification; use a separate output directory")

        # A resume checkpoint is safe only when its extraction contract still
        # matches the code that is about to reuse its completed reporter-months.
        expected_config = {
            "api_endpoint": f"{API_BASE}/{classification}",
            "frequency": "M",
            "flow_code": "M",
            "partner_selection": "all partners (partnerCode omitted); World total (partnerCode=0) excluded from normalized panel",
            "hs_codes": list(HS_CODES),
            "request_template": {
                "cmdCode": ",".join(HS_CODES),
                "flowCode": "M",
                "maxrecords": MAX_RECORDS,
                "one_reporter_and_one_month_per_request": True,
            },
        }
        for field, expected in expected_config.items():
            if manifest.get(field) != expected:
                raise ComtradeDownloadError(
                    f"output directory manifest has incompatible {field}; use a separate output directory"
                )

        for field in ("completed", "calls_by_ist_date"):
            if field not in manifest:
                manifest[field] = {}
            elif not isinstance(manifest[field], dict):
                raise ComtradeDownloadError(f"manifest field {field!r} must be a JSON object")
        return manifest
    return {
        "version": 1,
        "source": "UN Comtrade",
        "api_endpoint": f"{API_BASE}/{classification}",
        "classification_code": classification,
        "frequency": "M",
        "flow_code": "M",
        "partner_selection": "all partners (partnerCode omitted); World total (partnerCode=0) excluded from normalized panel",
        "hs_codes": list(HS_CODES),
        "request_template": {
                "cmdCode": ",".join(HS_CODES),
            "flowCode": "M",
            "maxrecords": MAX_RECORDS,
            "one_reporter_and_one_month_per_request": True,
        },
        "completed": {},
        "calls_by_ist_date": {},
    }


def _paths(output_dir: Path, classification: str, reporter: str, period: str):
    stem = f"reporter_{reporter}_{period}"
    return (output_dir / "raw" / classification / f"{stem}.json",
            output_dir / "normalized" / classification / f"{stem}.csv")


def _rebuild_panel(output_dir: Path, classification: str) -> int:
    source_files = sorted((output_dir / "normalized" / classification).glob("reporter_*.csv"))
    output = output_dir / "ic_imports_monthly.csv"
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    total = 0
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", dir=output.parent, delete=False) as handle:
            temporary = Path(handle.name)
            writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, extrasaction="ignore")
            writer.writeheader()
            for source in source_files:
                with source.open("r", encoding="utf-8-sig", newline="") as source_handle:
                    reader = csv.DictReader(source_handle)
                    if reader.fieldnames != list(CSV_FIELDS):
                        raise ComtradeDownloadError(f"unexpected normalized CSV schema in {source}")
                    for row in reader:
                        writer.writerow(row)
                        total += 1
        temporary.replace(output)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    return total


def run_download(*, reporters: list[str], periods: list[str], classification: str,
                 output_dir: Path, api_key: str, max_requests: int = DAILY_CALL_LIMIT,
                 timeout: int = 30, fetcher: Callable = fetch_json,
                 now: Callable[[], dt.datetime] | None = None,
                 sleeper: Callable[[float], None] = time.sleep,
                 delay_seconds: float = 1.05) -> dict:
    if classification not in CLASSIFICATIONS:
        raise ValueError(f"classification must be one of {CLASSIFICATIONS}")
    if not 1 <= max_requests <= DAILY_CALL_LIMIT:
        raise ValueError(f"max_requests must be between 1 and {DAILY_CALL_LIMIT}")
    now = now or (lambda: dt.datetime.now(dt.timezone.utc))
    manifest_path = output_dir / "manifest.json"
    manifest = _load_manifest(manifest_path, classification)
    ist_date = now().astimezone(IST).date().isoformat()
    calls_today = int(manifest["calls_by_ist_date"].get(ist_date, 0))
    calls_this_run = 0
    completed_this_run = 0
    skipped = 0
    errors = []
    quota_stopped = False

    for reporter in reporters:
        for period in periods:
            key = f"{reporter}:{period}"
            raw_path, normalized_path = _paths(output_dir, classification, reporter, period)
            if key in manifest["completed"] and raw_path.is_file() and normalized_path.is_file():
                skipped += 1
                continue
            if calls_this_run >= max_requests or calls_today >= DAILY_CALL_LIMIT:
                quota_stopped = True
                break

            params = request_parameters(reporter, period)
            url = f"{API_BASE}/{classification}?{urllib.parse.urlencode(params)}"
            source_query = json.dumps({"endpoint": f"{API_BASE}/{classification}", "parameters": params}, sort_keys=True, separators=(",", ":"))
            # Persist the attempt before network I/O so interruptions cannot exceed the daily cap on rerun.
            calls_today += 1
            calls_this_run += 1
            manifest["calls_by_ist_date"][ist_date] = calls_today
            _write_json(manifest_path, manifest)
            retrieved_at = now().astimezone(dt.timezone.utc).isoformat()
            try:
                payload = fetcher(url, api_key, timeout)
                rows = normalize_response(payload, reporter=reporter, period=period,
                                          classification=classification,
                                          source_query=source_query,
                                          retrieved_at_utc=retrieved_at)
                _write_json(raw_path, payload)
                row_count = _write_csv(normalized_path, rows)
                manifest["completed"][key] = {
                    "parameters": params,
                    "row_count": row_count,
                    "raw_file": str(raw_path.relative_to(output_dir)),
                    "normalized_file": str(normalized_path.relative_to(output_dir)),
                    "retrieved_at_utc": retrieved_at,
                }
                _write_json(manifest_path, manifest)
                completed_this_run += 1
            except Exception as exc:
                errors.append(f"{reporter}/{period}: {exc}")
                break
            finally:
                # The current Free plan allows one Data API request per second.
                if delay_seconds > 0:
                    sleeper(delay_seconds)
        if errors or quota_stopped:
            break

    total_requested = len(reporters) * len(periods)
    completed_requested = 0
    for reporter in reporters:
        for period in periods:
            key = f"{reporter}:{period}"
            raw_path, normalized_path = _paths(output_dir, classification, reporter, period)
            if key in manifest["completed"] and raw_path.is_file() and normalized_path.is_file():
                completed_requested += 1
    panel_rows = _rebuild_panel(output_dir, classification)
    return {
        "requested_queries": total_requested,
        "completed_this_run": completed_this_run,
        "skipped_completed": skipped,
        "pending_queries": max(0, total_requested - completed_requested),
        "quota_stopped": quota_stopped,
        "api_calls_used_today_ist": calls_today,
        "api_call_limit_daily": DAILY_CALL_LIMIT,
        "combined_csv": str(output_dir / "ic_imports_monthly.csv"),
        "combined_rows": panel_rows,
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download monthly UN Comtrade IC imports into raw and normalized snapshots.")
    parser.add_argument("--reporters", required=True, type=parse_reporters, help="comma-separated UN Comtrade M49 reporter codes")
    parser.add_argument("--start-period", default="201701", type=validate_period)
    parser.add_argument("--end-period", default="202512", type=validate_period)
    parser.add_argument("--classification", required=True, choices=CLASSIFICATIONS, help="one HS revision for the entire panel: H5 (2017) or H6 (2022)")
    parser.add_argument("--output-dir", type=Path, default=Path("data/comtrade"))
    parser.add_argument("--max-requests", type=int, default=DAILY_CALL_LIMIT, help="maximum new API calls in this run (hard-capped at 500)")
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--dry-run", action="store_true", help="print the request plan without using an API key or writing files")
    args = parser.parse_args(argv)
    try:
        periods = iter_months(args.start_period, args.end_period)
        if not 1 <= args.max_requests <= DAILY_CALL_LIMIT:
            raise ValueError(f"--max-requests must be between 1 and {DAILY_CALL_LIMIT}")
        if args.dry_run:
            first_reporter, first_period = args.reporters[0], periods[0]
            last_reporter, last_period = args.reporters[-1], periods[-1]
            print(json.dumps({
                "classification_code": args.classification,
                "hs_codes": list(HS_CODES),
                "reporters": args.reporters,
                "period_start": periods[0],
                "period_end": periods[-1],
                "query_count": len(args.reporters) * len(periods),
                "first_request": request_url(args.classification, first_reporter, first_period),
                "last_request": request_url(args.classification, last_reporter, last_period),
            }, indent=2))
            return 0
        api_key = os.environ.get(API_KEY_ENV, "").strip()
        if not api_key:
            raise ValueError(f"set {API_KEY_ENV} in the environment; the key is sent only as a request header")
        summary = run_download(reporters=args.reporters, periods=periods,
                               classification=args.classification, output_dir=args.output_dir,
                               api_key=api_key, max_requests=args.max_requests, timeout=args.timeout)
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 1 if summary["errors"] else 0
    except (ValueError, ComtradeDownloadError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
