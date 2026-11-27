import contextlib
import csv
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import validate_trade_data as validator


HEADERS = ["reporter", "partner", "period", "hs_code", "import_value_usd", "quantity_tonnes"]


def write_csv(path: Path, rows, headers=HEADERS, *, bom=False):
    encoding = "utf-8-sig" if bom else "utf-8"
    with path.open("w", encoding=encoding, newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def sample_row(**overrides):
    row = {
        "reporter": "356",
        "partner": "490",
        "period": "202501",
        "hs_code": "854231",
        "import_value_usd": "1200.50",
        "quantity_tonnes": "2.5",
    }
    row.update(overrides)
    return row


class ValidateTradeDataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.path = self.directory / "trade.csv"

    def tearDown(self):
        self.temp.cleanup()

    def test_valid_import_rows_and_supported_hs_codes(self):
        write_csv(self.path, [
            sample_row(hs_code="854231"),
            sample_row(period="202512", hs_code="8542.32", import_value_usd="0"),
        ])
        report = validator.validate_trade_csv(self.path)
        self.assertEqual(report["errors"], [])
        self.assertTrue(report["summary"]["valid"])
        self.assertEqual(report["summary"]["row_count"], 2)
        self.assertEqual(report["summary"]["hs6_codes"], ["854231", "854232"])
        self.assertEqual(report["summary"]["period_range"], {"start": "202501", "end": "202512"})

    def test_reads_utf8_bom(self):
        write_csv(self.path, [sample_row()], bom=True)
        report = validator.validate_trade_csv(self.path)
        self.assertTrue(report["summary"]["valid"])

    def test_missing_required_column_is_reported(self):
        write_csv(self.path, [sample_row()], headers=HEADERS[:-2])
        report = validator.validate_trade_csv(self.path)
        self.assertTrue(any("missing required columns" in error for error in report["errors"]))

    def test_header_only_csv_is_not_treated_as_valid_dataset(self):
        write_csv(self.path, [])
        report = validator.validate_trade_csv(self.path)
        self.assertTrue(any("no data rows" in error for error in report["errors"]))

    def test_rejects_non_numeric_and_world_country_identifiers(self):
        cases = (
            ("reporter", "India"),
            ("partner", "Taiwan"),
            ("reporter", "0"),
            ("partner", "000"),
            ("partner", "1234"),
        )
        for field, value in cases:
            with self.subTest(field=field, value=value):
                write_csv(self.path, [sample_row(**{field: value})])
                report = validator.validate_trade_csv(self.path)
                self.assertTrue(
                    any(field in error and (
                        "UN M49 numeric code" in error or "World aggregate" in error
                    ) for error in report["errors"])
                )

    def test_accepts_leading_zero_m49_codes_as_text(self):
        write_csv(self.path, [sample_row(reporter="004", partner="049")])
        report = validator.validate_trade_csv(self.path)
        self.assertTrue(report["summary"]["valid"])
        self.assertEqual(report["errors"], [])

    def test_rejects_out_of_scope_hs_code(self):
        write_csv(self.path, [sample_row(hs_code="854290")])
        report = validator.validate_trade_csv(self.path)
        self.assertTrue(any("outside the AtmoGraph IC scope" in error for error in report["errors"]))

    def test_rejects_invalid_periods(self):
        for period in ("202513", "201612", "20251", "202601"):
            with self.subTest(period=period):
                write_csv(self.path, [sample_row(period=period)])
                report = validator.validate_trade_csv(self.path)
                self.assertTrue(report["errors"])

    def test_rejects_negative_and_non_finite_import_values(self):
        for value in ("-1", "nan", "inf", "not-a-number"):
            with self.subTest(value=value):
                write_csv(self.path, [sample_row(import_value_usd=value)])
                report = validator.validate_trade_csv(self.path)
                self.assertTrue(any("import_value_usd" in error for error in report["errors"]))

    def test_blank_quantity_is_missing_not_zero(self):
        write_csv(self.path, [sample_row(quantity_tonnes="")])
        report = validator.validate_trade_csv(self.path)
        self.assertTrue(report["summary"]["valid"])
        self.assertEqual(report["summary"]["quantity_missing_rows"], 1)

    def test_rejects_invalid_quantity(self):
        write_csv(self.path, [sample_row(quantity_tonnes="-2")])
        report = validator.validate_trade_csv(self.path)
        self.assertTrue(any("quantity_tonnes" in error for error in report["errors"]))
        self.assertEqual(report["summary"]["quantity_missing_rows"], 0)

    def test_duplicate_keys_and_partial_quantity_coverage_are_warned(self):
        write_csv(self.path, [
            sample_row(quantity_tonnes="2.5"),
            sample_row(quantity_tonnes=""),
        ])
        report = validator.validate_trade_csv(self.path)
        self.assertEqual(report["summary"]["duplicate_key_count"], 1)
        self.assertTrue(any("duplicate observation key" in warning for warning in report["warnings"]))
        self.assertTrue(any("mixed quantity coverage" in warning for warning in report["warnings"]))

    def test_missing_file_is_reported(self):
        report = validator.validate_trade_csv(self.directory / "missing.csv")
        self.assertTrue(any("file not found" in error for error in report["errors"]))

    def test_cli_strict_warnings_returns_nonzero(self):
        write_csv(self.path, [sample_row(), sample_row()])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exit_code = validator.main([str(self.path), "--strict-warnings"])
        self.assertEqual(exit_code, 1)
        self.assertIn('"duplicate_key_count": 1', output.getvalue())


if __name__ == "__main__":
    unittest.main()
