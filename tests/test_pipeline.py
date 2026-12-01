"""Tests for transform rules and warehouse integrity. Run: python -m unittest discover tests -v"""
import sqlite3
import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import pipeline  # noqa: E402

COLS = list(pipeline.COLUMN_MAP.values())


def row(**overrides):
    base = dict(customer_id="100001", transaction_id="1000000001", gender="Female",
                age_group="25-45", purchase_date="30-08-23 20:27", category="Electronics",
                discount_availed="Yes", discount_name="SAVE10", discount_amount="100.0",
                gross_amount="1000.0", net_amount="900.0", payment_method="Credit Card",
                city="Delhi")
    base.update(overrides)
    return base


def frame(*rows):
    return pd.DataFrame(list(rows), columns=COLS)


def reasons(*rows):
    _, rej, _ = pipeline.transform(frame(*rows))
    return list(rej["reason"])


class TransformTests(unittest.TestCase):
    def test_valid_row_passes(self):
        clean, rej, _ = pipeline.transform(frame(row()))
        self.assertEqual((len(clean), len(rej)), (1, 0))

    def test_exact_duplicates_removed(self):
        _, _, stats = pipeline.transform(frame(row(), row()))
        self.assertEqual(stats["exact_duplicates_removed"], 1)

    def test_discount_exceeding_gross_is_rejected(self):
        r = row(discount_amount="300", gross_amount="200", net_amount="-100")
        self.assertEqual(reasons(r), ["discount_exceeds_gross"])

    def test_net_amount_mismatch_is_rejected(self):
        self.assertEqual(reasons(row(net_amount="850.0")), ["net_amount_mismatch"])

    def test_invalid_date_is_rejected(self):
        self.assertEqual(reasons(row(purchase_date="31-02-23 10:00")), ["invalid_date"])

    def test_missing_id_is_rejected(self):
        self.assertEqual(reasons(row(customer_id=None)), ["missing_id"])

    def test_non_numeric_amount_is_rejected(self):
        self.assertEqual(reasons(row(gross_amount="abc")), ["non_numeric_amount"])

    def test_inconsistent_discount_flag_is_rejected(self):
        self.assertEqual(reasons(row(discount_availed="No")), ["discount_flag_inconsistent"])

    def test_no_discount_row_gets_label(self):
        r = row(discount_availed="No", discount_name=None, discount_amount="0",
                net_amount="1000.0")
        clean, rej, _ = pipeline.transform(frame(r))
        self.assertEqual(len(rej), 0)
        self.assertEqual(clean["discount_name"].iloc[0], "No Discount")
        self.assertEqual(clean["discount_availed"].iloc[0], 0)

    def test_duplicate_transaction_id_with_different_content(self):
        r1, r2 = row(), row(customer_id="100002")
        self.assertEqual(reasons(r1, r2), ["duplicate_transaction_id"])

    def test_whitespace_is_trimmed(self):
        clean, _, _ = pipeline.transform(frame(row(city="  Delhi ")))
        self.assertEqual(clean["city"].iloc[0], "Delhi")

    def test_purchase_hour_extracted(self):
        clean, _, _ = pipeline.transform(frame(row(purchase_date="30-08-23 4:41")))
        self.assertEqual(clean["purchase_hour"].iloc[0], 4)


class WarehouseTests(unittest.TestCase):
    """Need the warehouse: run `python src/pipeline.py` first."""

    @classmethod
    def setUpClass(cls):
        if not pipeline.DB_PATH.exists():
            raise unittest.SkipTest("warehouse.db not built yet")
        cls.con = sqlite3.connect(pipeline.DB_PATH)

    def q(self, sql):
        return self.con.execute(sql).fetchone()[0]

    def test_no_orphan_foreign_keys(self):
        for dim, key in [("dim_date", "date_key"), ("dim_customer", "customer_key"),
                         ("dim_category", "category_key"), ("dim_location", "location_key"),
                         ("dim_payment", "payment_key"), ("dim_discount", "discount_key"),
                         ("dim_demographic", "demographic_key")]:
            n = self.q(f"SELECT COUNT(*) FROM fact_sales f LEFT JOIN {dim} d "
                       f"ON d.{key} = f.{key} WHERE d.{key} IS NULL")
            self.assertEqual(n, 0, f"orphans in {dim}")

    def test_transaction_ids_unique(self):
        self.assertEqual(self.q("SELECT COUNT(*) - COUNT(DISTINCT transaction_id) FROM fact_sales"), 0)

    def test_no_negative_revenue(self):
        self.assertEqual(self.q("SELECT COUNT(*) FROM fact_sales WHERE net_amount < 0"), 0)

    def test_net_equals_gross_minus_discount(self):
        bad = self.q("SELECT COUNT(*) FROM fact_sales "
                     "WHERE ABS(gross_amount - discount_amount - net_amount) > 0.01")
        self.assertEqual(bad, 0)

    def test_every_raw_row_accounted_for(self):
        raw = pipeline.extract()
        dupes = len(raw) - len(raw.drop_duplicates())
        loaded = self.q("SELECT COUNT(*) FROM fact_sales")
        rejected = self.q("SELECT COUNT(*) FROM rejected_rows")
        self.assertEqual(loaded + rejected + dupes, len(raw))


if __name__ == "__main__":
    unittest.main()
