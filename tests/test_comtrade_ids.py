import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from comtrade_ids import validate_m49_code


class ComtradeIdentifierTests(unittest.TestCase):
    def test_accepts_positive_numeric_codes(self):
        self.assertEqual(validate_m49_code("356", field="reporter"), "356")
        self.assertEqual(validate_m49_code("49", field="partner"), "49")

    def test_preserves_leading_zeroes(self):
        self.assertEqual(validate_m49_code("004", field="reporter"), "004")

    def test_rejects_empty_values(self):
        for value in (None, "", "   "):
            with self.subTest(value=value), self.assertRaisesRegex(
                ValueError, "non-empty UN M49 numeric code"
            ):
                validate_m49_code(value, field="reporter")

    def test_rejects_names_and_non_decimal_values(self):
        for value in ("India", "49.0", "-4", "4e2"):
            with self.subTest(value=value), self.assertRaisesRegex(
                ValueError, "UN M49 numeric code"
            ):
                validate_m49_code(value, field="partner")

    def test_rejects_codes_longer_than_three_digits(self):
        with self.assertRaisesRegex(ValueError, "1-3 digit"):
            validate_m49_code("1234", field="partner")

    def test_world_aggregate_is_allowed_only_when_explicit(self):
        with self.assertRaisesRegex(ValueError, "World aggregate"):
            validate_m49_code("0", field="partner")
        self.assertEqual(
            validate_m49_code("000", field="partner", allow_world=True), "0"
        )

    def test_errors_include_source_row_number(self):
        with self.assertRaisesRegex(ValueError, "Row 7"):
            validate_m49_code("India", field="reporter", row_number=7)


if __name__ == "__main__":
    unittest.main()
