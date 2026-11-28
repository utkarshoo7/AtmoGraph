import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_comtrade_coverage as audit


HEADERS = [
    "reporter", "partner", "period", "hs_code", "import_value_usd",
    "quantity_tonnes", "reporter_name", "classification_code",
]


def sample_row(**overrides):
    row = {
        "reporter": "356",
        "partner": "490",
        "period": "201701",
        "hs_code": "854231",
        "import_value_usd": "1200",
        "quantity_tonnes": "2.5",
        "reporter_name": "India",
        "classification_code": "H5",
    }
    row.update(overrides)
    return row


def write_csv(path, rows, headers=HEADERS):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


class AuditComtradeCoverageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.path = self.directory / "trade.csv"

    def tearDown(self):
        self.temp.cleanup()

    def test_iter_months_is_inclusive_across_year_boundary(self):
        self.assertEqual(
            audit.iter_months("201712", "201802"),
            ["201712", "201801", "201802"],
        )

    def test_reporter_and_hs6_coverage_exposes_missing_months(self):
        write_csv(self.path, [
            sample_row(period="201701"),
            sample_row(period="201703", partner="392", hs_code="854232", quantity_tonnes=""),
            sample_row(reporter="840", reporter_name="United States", period="201702"),
        ])
        report = audit.audit_coverage(self.path, start_period="201701", end_period="201703")

        self.assertEqual(report["summary"]["reporter_count"], 2)
        self.assertEqual(report["summary"]["observed_reporter_month_count"], 3)
        self.assertEqual(report["summary"]["expected_reporter_month_count"], 6)
        self.assertEqual(report["summary"]["reporter_month_coverage_ratio"], 0.5)

        india = next(item for item in report["reporter_coverage"] if item["reporter"] == "356")
        self.assertEqual(india["observed_month_count"], 2)
        self.assertEqual(india["missing_months"], ["201702"])

        india_854231 = next(
            item for item in report["reporter_hs6_coverage"]
            if item["reporter"] == "356" and item["hs_code"] == "854231"
        )
        self.assertEqual(india_854231["missing_months"], ["201702", "201703"])
        india_854232 = next(
            item for item in report["reporter_hs6_coverage"]
            if item["reporter"] == "356" and item["hs_code"] == "854232"
        )
        self.assertEqual(india_854232["quantity_row_coverage_ratio"], 0.0)

    def test_monthly_coverage_and_quantity_coverage_are_separate(self):
        write_csv(self.path, [
            sample_row(period="201701"),
            sample_row(period="201701", partner="392", quantity_tonnes=""),
            sample_row(period="201702", hs_code="854232", quantity_tonnes=""),
        ])
        report = audit.audit_coverage(self.path, start_period="201701", end_period="201702")

        self.assertEqual(report["summary"]["quantity_present_rows"], 1)
        self.assertEqual(report["summary"]["quantity_missing_rows"], 2)
        self.assertEqual(report["summary"]["quantity_row_coverage_ratio"], 0.3333)
        self.assertEqual(report["monthly_coverage"][0]["row_count"], 2)
        self.assertEqual(report["monthly_coverage"][1]["hs6_codes"], ["854232"])

    def test_duplicate_observation_keys_are_counted_not_silently_deduplicated(self):
        write_csv(self.path, [sample_row(), sample_row()])
        report = audit.audit_coverage(self.path, start_period="201701", end_period="201701")
        self.assertEqual(report["summary"]["duplicate_observation_key_count"], 1)
        self.assertEqual(report["reporter_coverage"][0]["row_count"], 2)

    def test_world_aggregate_reporter_and_partner_are_rejected(self):
        for row in (sample_row(reporter="0"), sample_row(partner="0")):
            with self.subTest(row=row):
                write_csv(self.path, [row])
                with self.assertRaisesRegex(ValueError, "World aggregate"):
                    audit.audit_coverage(self.path, start_period="201701", end_period="201701")

    def test_rejects_non_numeric_country_identifiers(self):
        for row in (
            sample_row(reporter="India"),
            sample_row(partner="Taiwan"),
            sample_row(reporter="1234"),
        ):
            with self.subTest(row=row):
                write_csv(self.path, [row])
                with self.assertRaisesRegex(ValueError, "UN M49 numeric code"):
                    audit.audit_coverage(
                        self.path, start_period="201701", end_period="201701"
                    )

    def test_preserves_leading_zero_m49_codes_in_report(self):
        write_csv(self.path, [sample_row(reporter="004", partner="049")])
        report = audit.audit_coverage(
            self.path, start_period="201701", end_period="201701"
        )
        self.assertEqual(report["reporter_coverage"][0]["reporter"], "004")

    def test_mixed_classification_revisions_are_rejected(self):
        write_csv(self.path, [
            sample_row(classification_code="H5"),
            sample_row(period="201702", classification_code="H6"),
        ])
        with self.assertRaisesRegex(ValueError, "mixed HS classifications"):
            audit.audit_coverage(self.path, start_period="201701", end_period="201702")

    def test_invalid_period_and_numeric_values_are_rejected(self):
        for row in (sample_row(period="201713"), sample_row(import_value_usd="nan"), sample_row(quantity_tonnes="-1")):
            with self.subTest(row=row):
                write_csv(self.path, [row])
                with self.assertRaises(ValueError):
                    audit.audit_coverage(self.path, start_period="201701", end_period="201712")

    def test_missing_columns_and_empty_dataset_are_rejected(self):
        write_csv(self.path, [sample_row()], headers=HEADERS[1:])
        with self.assertRaisesRegex(ValueError, "missing required columns"):
            audit.audit_coverage(self.path, start_period="201701", end_period="201701")

        write_csv(self.path, [])
        with self.assertRaisesRegex(ValueError, "no data rows"):
            audit.audit_coverage(self.path, start_period="201701", end_period="201701")


    def test_manifest_distinguishes_empty_completed_queries_from_missing_evidence(self):
        write_csv(self.path, [sample_row(period="201701")])
        manifest_path = self.directory / "manifest.json"
        manifest_path.write_text(json.dumps({
            "version": 1,
            "classification_code": "H5",
            "completed": {
                "356:201701": {"row_count": 1},
                "356:201702": {"row_count": 0},
                "840:201701": {"row_count": 0},
            },
        }), encoding="utf-8")

        report = audit.audit_coverage(
            self.path,
            start_period="201701",
            end_period="201703",
            manifest_path=manifest_path,
        )
        india = next(item for item in report["reporter_coverage"] if item["reporter"] == "356")
        self.assertEqual(india["completed_query_months"], ["201701", "201702"])
        self.assertEqual(india["completed_query_without_rows_months"], ["201702"])
        self.assertEqual(india["no_completion_evidence_months"], ["201703"])
        self.assertEqual(india["untracked_observed_months"], [])

        india_854231 = next(
            item for item in report["reporter_hs6_coverage"]
            if item["reporter"] == "356" and item["hs_code"] == "854231"
        )
        self.assertEqual(india_854231["completed_query_without_hs6_rows_months"], ["201702"])
        self.assertEqual(india_854231["no_completion_evidence_months"], ["201703"])

        zero_row_reporter = next(
            item for item in report["reporter_coverage"] if item["reporter"] == "840"
        )
        self.assertEqual(zero_row_reporter["completed_query_without_rows_months"], ["201701"])
        self.assertEqual(report["query_tracking"]["completed_reporter_month_count"], 3)
        self.assertEqual(report["query_tracking"]["completed_without_bilateral_rows_count"], 2)

    def test_manifest_allows_header_only_csv_when_query_completed_without_bilateral_rows(self):
        write_csv(self.path, [])
        manifest_path = self.directory / "manifest.json"
        manifest_path.write_text(json.dumps({
            "version": 1,
            "classification_code": "H5",
            "completed": {"356:201701": {"row_count": 0}},
        }), encoding="utf-8")

        report = audit.audit_coverage(
            self.path,
            start_period="201701",
            end_period="201701",
            manifest_path=manifest_path,
        )
        self.assertEqual(report["summary"]["row_count"], 0)
        self.assertEqual(report["reporter_coverage"][0]["reporter"], "356")
        self.assertEqual(report["query_tracking"]["completed_without_bilateral_rows_count"], 1)

    def test_manifest_row_counts_and_classification_must_match_panel(self):
        write_csv(self.path, [sample_row()])
        manifest_path = self.directory / "manifest.json"
        manifest_path.write_text(json.dumps({
            "version": 1,
            "classification_code": "H5",
            "completed": {"356:201701": {"row_count": 2}},
        }), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "manifest row_count"):
            audit.audit_coverage(
                self.path,
                start_period="201701",
                end_period="201701",
                manifest_path=manifest_path,
            )

        manifest_path.write_text(json.dumps({
            "version": 1,
            "classification_code": "H6",
            "completed": {"356:201701": {"row_count": 1}},
        }), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "does not match CSV classifications"):
            audit.audit_coverage(
                self.path,
                start_period="201701",
                end_period="201701",
                manifest_path=manifest_path,
            )

    def test_cli_writes_json_report(self):
        write_csv(self.path, [sample_row()])
        output = self.directory / "reports" / "coverage.json"
        code = audit.main([
            str(self.path), "--start-period", "201701",
            "--end-period", "201701", "--output", str(output),
        ])
        self.assertEqual(code, 0)
        report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(report["summary"]["row_count"], 1)


if __name__ == "__main__":
    unittest.main()
