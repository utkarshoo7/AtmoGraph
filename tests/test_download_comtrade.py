import contextlib
import datetime as dt
import io
import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import download_comtrade as downloader


def record(reporter="356", partner="490", period="201701", **overrides):
    item = {
        "reporterCode": reporter,
        "reporterDesc": "India",
        "partnerCode": partner,
        "partnerDesc": "Japan" if partner != "0" else "World",
        "period": period,
        "flowCode": "M",
        "classificationCode": "H5",
        "cmdCode": "854231",
        "primaryValue": 1000,
        "netWgt": 2500,
        "isnetWgtEstimated": False,
        "qty": 10,
        "qtyUnitAbbr": "u",
        "isQtyEstimated": False,
        "isReported": True,
        "isAggregate": False,
        "isOriginalClassification": True,
    }
    item.update(overrides)
    return item


def payload(period="201701"):
    rows = [record(period=period), record(partner="0", period=period)]
    return {"count": len(rows), "data": rows, "error": ""}


class ComtradeDownloadTests(unittest.TestCase):
    def test_months_are_inclusive_across_year_boundary(self):
        self.assertEqual(
            downloader.iter_months("201712", "201802"),
            ["201712", "201801", "201802"],
        )

    def test_rejects_invalid_period_and_reporter_codes(self):
        for value in ("201713", "20161", "202601"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                downloader.validate_period(value)
        for value in ("", "0", "356,356", "004,4", "IND"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                downloader.parse_reporters(value)

    def test_request_url_contains_one_reporter_month_and_all_partner_query(self):
        url = downloader.request_url("H5", "356", "201701")
        parsed = urlparse(url)
        params = parse_qs(parsed.query)
        self.assertEqual(parsed.path, "/data/v1/get/C/M/H5")
        self.assertEqual(params["reporterCode"], ["356"])
        self.assertEqual(params["period"], ["201701"])
        self.assertNotIn("partnerCode", params)
        self.assertEqual(params["flowCode"], ["M"])
        self.assertEqual(params["cmdCode"], ["854231,854232,854233,854239"])
        self.assertEqual(params["maxrecords"], ["100000"])
        self.assertNotIn("subscription-key", parsed.query)

    def test_normalizes_records_filters_world_and_converts_net_weight_kg(self):
        rows = downloader.normalize_response(
            payload(), reporter="356", period="201701", classification="H5",
            source_query="{}", retrieved_at_utc="2026-11-24T14:30:00+00:00",
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["reporter"], "356")
        self.assertEqual(rows[0]["partner"], "490")
        self.assertEqual(rows[0]["import_value_usd"], "1000")
        self.assertEqual(rows[0]["net_weight_kg"], "2500")
        self.assertEqual(rows[0]["quantity_tonnes"], "2.5")
        self.assertEqual(rows[0]["net_weight_estimated"], "False")
        self.assertEqual(rows[0]["classification_code"], "H5")
        self.assertEqual(rows[0]["is_original_classification"], "True")

    def test_rejects_non_numeric_partner_identifier(self):
        invalid = {"count": 1, "data": [record(partner="Taiwan")], "error": ""}
        with self.assertRaisesRegex(
            downloader.ComtradeDownloadError, "UN M49 numeric code"
        ):
            downloader.normalize_response(
                invalid, reporter="356", period="201701", classification="H5",
                source_query="{}", retrieved_at_utc="now",
            )

    def test_zero_or_missing_net_weight_stays_missing_quantity(self):
        for net_weight in (0, None):
            rows = downloader.normalize_response(
                {"count": 1, "data": [record(netWgt=net_weight)], "error": ""},
                reporter="356", period="201701", classification="H5",
                source_query="{}", retrieved_at_utc="now",
            )
            self.assertEqual(rows[0]["quantity_tonnes"], "")

    def test_rejects_mismatched_classification_and_truncated_responses(self):
        wrong = {"count": 1, "data": [record(classificationCode="H6")], "error": ""}
        with self.assertRaises(downloader.ComtradeDownloadError):
            downloader.normalize_response(
                wrong, reporter="356", period="201701", classification="H5",
                source_query="{}", retrieved_at_utc="now",
            )
        truncated = {"count": downloader.MAX_RECORDS, "data": [], "error": ""}
        with self.assertRaises(downloader.ComtradeDownloadError):
            downloader.normalize_response(
                truncated, reporter="356", period="201701", classification="H5",
                source_query="{}", retrieved_at_utc="now",
            )

    def test_resume_manifest_and_rebuild_combined_panel(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            def fake_fetch(url, api_key, timeout):
                period = parse_qs(urlparse(url).query)["period"][0]
                calls.append(period)
                return payload(period)
            fixed_now = lambda: dt.datetime(2026, 11, 24, 14, 30, tzinfo=dt.timezone.utc)
            args = dict(
                reporters=["356"], periods=["201701", "201702"],
                classification="H5", output_dir=Path(tmp), api_key="test-key",
                max_requests=1, fetcher=fake_fetch, now=fixed_now,
                sleeper=lambda _: None, delay_seconds=0,
            )
            first = downloader.run_download(**args)
            self.assertEqual(first["completed_this_run"], 1)
            self.assertEqual(first["pending_queries"], 1)
            self.assertEqual(first["combined_rows"], 1)
            second = downloader.run_download(**args)
            self.assertEqual(second["skipped_completed"], 1)
            self.assertEqual(second["completed_this_run"], 1)
            self.assertEqual(second["pending_queries"], 0)
            self.assertEqual(second["combined_rows"], 2)
            third = downloader.run_download(**args)
            self.assertEqual(third["skipped_completed"], 2)
            self.assertEqual(third["completed_this_run"], 0)
            self.assertEqual(calls, ["201701", "201702"])
            manifest = json.loads((Path(tmp) / "manifest.json").read_text())
            self.assertEqual(manifest["calls_by_ist_date"]["2026-11-24"], 2)

    def test_daily_quota_prevents_additional_api_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            manifest = downloader._load_manifest(output / "manifest.json", "H5")
            manifest["calls_by_ist_date"]["2026-11-24"] = 500
            downloader._write_json(output / "manifest.json", manifest)
            called = []
            result = downloader.run_download(
                reporters=["356"], periods=["201701"], classification="H5",
                output_dir=output, api_key="test", fetcher=lambda *args: called.append(args),
                now=lambda: dt.datetime(2026, 11, 24, 14, 30, tzinfo=dt.timezone.utc),
                sleeper=lambda _: None, delay_seconds=0,
            )
            self.assertEqual(called, [])
            self.assertTrue(result["quota_stopped"])
            self.assertEqual(result["pending_queries"], 1)

    def test_manifest_rejects_changed_extraction_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            manifest = downloader._load_manifest(path, "H5")
            manifest["hs_codes"] = ["854231"]
            downloader._write_json(path, manifest)

            with self.assertRaisesRegex(
                downloader.ComtradeDownloadError, "hs_codes"
            ):
                downloader._load_manifest(path, "H5")

    def test_manifest_rejects_malformed_resume_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            manifest = downloader._load_manifest(path, "H5")
            manifest["completed"] = []
            downloader._write_json(path, manifest)

            with self.assertRaisesRegex(
                downloader.ComtradeDownloadError, "completed"
            ):
                downloader._load_manifest(path, "H5")

    def test_dry_run_does_not_require_api_key(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = downloader.main([
                "--reporters", "356", "--start-period", "201701",
                "--end-period", "201702", "--classification", "H5", "--dry-run",
            ])
        self.assertEqual(code, 0)
        plan = json.loads(output.getvalue())
        self.assertEqual(plan["query_count"], 2)
        self.assertEqual(plan["classification_code"], "H5")


if __name__ == "__main__":
    unittest.main()
