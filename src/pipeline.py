"""ETL pipeline: raw e-commerce CSV -> validated, cleaned data -> SQLite star schema.

Stages
  extract    read the raw CSV as text, so nothing is silently converted
  transform  rename, standardise, validate, deduplicate; failed rows go to a quarantine table
  load       build dimension tables with surrogate keys, then the fact table
  reconcile  assert that every raw row is accounted for
"""
import json
import sqlite3
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW_PATH = ROOT / "data" / "E-com.csv"
DB_PATH = ROOT / "data" / "warehouse.db"
REPORT_PATH = ROOT / "data" / "quality_report.json"
SCHEMA_PATH = ROOT / "sql" / "schema.sql"

# source column -> internal name
COLUMN_MAP = {
    "CID": "customer_id",
    "TID": "transaction_id",
    "Gender": "gender",
    "Age Group": "age_group",
    "Purchase Date": "purchase_date",
    "Product Category": "category",
    "Discount Availed": "discount_availed",
    "Discount Name": "discount_name",
    "Discount Amount (INR)": "discount_amount",
    "Gross Amount": "gross_amount",
    "Net Amount": "net_amount",
    "Purchase Method": "payment_method",
    "Location": "city",
}
DATE_FORMAT = "%d-%m-%y %H:%M"
AMOUNT_TOLERANCE = 0.01
TEXT_COLS = ["customer_id", "transaction_id", "gender", "age_group", "category",
             "discount_availed", "discount_name", "payment_method", "city"]


# --------------------------------------------------------------------- extract
def extract(path: Path = RAW_PATH) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str, keep_default_na=True)
    df.columns = [c.strip() for c in df.columns]
    missing = [c for c in COLUMN_MAP if c not in df.columns]
    if missing:
        raise ValueError(f"Raw file is missing required columns: {missing}")
    return df[list(COLUMN_MAP)].rename(columns=COLUMN_MAP)


# ------------------------------------------------------------------- transform
def transform(raw: pd.DataFrame):
    """Return (clean_df, rejected_df, stats)."""
    stats = {"raw_rows": len(raw)}

    # 1. exact duplicate rows
    df = raw.drop_duplicates().copy()
    stats["exact_duplicates_removed"] = len(raw) - len(df)

    # 2. standardise text
    for col in TEXT_COLS:
        df[col] = df[col].str.strip()
    df["discount_availed"] = df["discount_availed"].str.title()

    # 3. type conversion (failures become NaN/NaT and are caught by the rules below)
    df["purchase_ts"] = pd.to_datetime(df["purchase_date"], format=DATE_FORMAT, errors="coerce")
    for col in ["discount_amount", "gross_amount", "net_amount"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # 4. validation rules; the first failing rule is the recorded reason
    availed = df["discount_availed"]
    rules = [
        ("missing_id", df["transaction_id"].isna() | df["customer_id"].isna()),
        ("invalid_date", df["purchase_ts"].isna()),
        ("non_numeric_amount", df[["discount_amount", "gross_amount", "net_amount"]].isna().any(axis=1)),
        ("non_positive_gross", ~(df["gross_amount"] > 0)),
        ("invalid_discount_flag", ~availed.isin(["Yes", "No"])),
        ("discount_flag_inconsistent",
         ((availed == "No") & ((df["discount_amount"] > 0) | df["discount_name"].notna()))
         | ((availed == "Yes") & (df["discount_name"].isna() | ~(df["discount_amount"] > 0)))),
        ("discount_exceeds_gross", df["discount_amount"] > df["gross_amount"]),
        ("net_amount_mismatch",
         (df["gross_amount"] - df["discount_amount"] - df["net_amount"]).abs() > AMOUNT_TOLERANCE),
    ]
    reason = pd.Series(None, index=df.index, dtype="object")
    for name, failed in rules:
        reason[reason.isna() & failed] = name

    dup_tid = df["transaction_id"].duplicated(keep="first") & reason.isna()
    reason[dup_tid] = "duplicate_transaction_id"

    rejected = df[reason.notna()].copy()
    rejected["reason"] = reason[reason.notna()]
    clean = df[reason.isna()].copy()

    # 5. derived and filled fields
    clean["discount_name"] = clean["discount_name"].fillna("No Discount")
    clean["discount_availed"] = (clean["discount_availed"] == "Yes").astype(int)
    clean["purchase_hour"] = clean["purchase_ts"].dt.hour

    stats["rejected_rows"] = len(rejected)
    stats["rejected_by_reason"] = rejected["reason"].value_counts().to_dict()
    stats["clean_rows"] = len(clean)
    return clean, rejected, stats


# ------------------------------------------------------------------------ load
def build_dim_date(ts: pd.Series) -> pd.DataFrame:
    d = pd.DataFrame({"full_date": pd.Series(ts.dt.normalize().unique()).sort_values()})
    d["date_key"] = d["full_date"].dt.strftime("%Y%m%d").astype(int)
    d["year"] = d["full_date"].dt.year
    d["quarter"] = d["full_date"].dt.quarter
    d["month"] = d["full_date"].dt.month
    d["month_name"] = d["full_date"].dt.month_name()
    d["day_of_week"] = d["full_date"].dt.day_name()
    d["is_weekend"] = (d["full_date"].dt.day_of_week >= 5).astype(int)
    d["full_date"] = d["full_date"].dt.strftime("%Y-%m-%d")
    return d[["date_key", "full_date", "year", "quarter", "month", "month_name",
              "day_of_week", "is_weekend"]]


def make_dim(df: pd.DataFrame, cols: list, key_name: str) -> pd.DataFrame:
    dim = df[cols].drop_duplicates().sort_values(cols).reset_index(drop=True)
    dim.insert(0, key_name, range(1, len(dim) + 1))
    return dim


def load(clean: pd.DataFrame, rejected: pd.DataFrame, db_path: Path = DB_PATH) -> dict:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()  # full rebuild keeps every run idempotent
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA_PATH.read_text())

    dim_date = build_dim_date(clean["purchase_ts"])
    dim_customer = make_dim(clean, ["customer_id"], "customer_key")
    dim_category = make_dim(clean.rename(columns={"category": "category_name"}),
                            ["category_name"], "category_key")
    dim_location = make_dim(clean, ["city"], "location_key")
    dim_payment = make_dim(clean, ["payment_method"], "payment_key")
    dim_discount = make_dim(clean, ["discount_name"], "discount_key")
    dim_demo = make_dim(clean, ["gender", "age_group"], "demographic_key")

    for name, frame in [("dim_date", dim_date), ("dim_customer", dim_customer),
                        ("dim_category", dim_category), ("dim_location", dim_location),
                        ("dim_payment", dim_payment), ("dim_discount", dim_discount),
                        ("dim_demographic", dim_demo)]:
        frame.to_sql(name, con, if_exists="append", index=False)

    fact = clean.assign(date_key=clean["purchase_ts"].dt.strftime("%Y%m%d").astype(int))
    n_before = len(fact)
    fact = (fact
            .merge(dim_customer, on="customer_id")
            .merge(dim_category.rename(columns={"category_name": "category"}), on="category")
            .merge(dim_location, on="city")
            .merge(dim_payment, on="payment_method")
            .merge(dim_discount, on="discount_name")
            .merge(dim_demo, on=["gender", "age_group"])
            .reset_index(drop=True))
    assert len(fact) == n_before, "A dimension join changed the number of fact rows"
    fact.insert(0, "sales_key", range(1, len(fact) + 1))
    fact = fact[["sales_key", "transaction_id", "date_key", "purchase_hour", "customer_key",
                 "category_key", "location_key", "payment_key", "discount_key",
                 "demographic_key", "discount_availed", "discount_amount",
                 "gross_amount", "net_amount"]]
    fact.to_sql("fact_sales", con, if_exists="append", index=False)

    rej = pd.DataFrame({
        "transaction_id": rejected["transaction_id"].values,
        "reason": rejected["reason"].values,
        "raw_row": [json.dumps(r, default=str) for r in
                    rejected.drop(columns=["reason"]).to_dict(orient="records")],
    })
    rej.to_sql("rejected_rows", con, if_exists="append", index=False)

    for stmt in [
        "CREATE INDEX idx_fact_date ON fact_sales(date_key)",
        "CREATE INDEX idx_fact_customer ON fact_sales(customer_key)",
        "CREATE INDEX idx_fact_category ON fact_sales(category_key)",
        "CREATE INDEX idx_fact_location ON fact_sales(location_key)",
        "CREATE INDEX idx_fact_payment ON fact_sales(payment_key)",
        "CREATE INDEX idx_fact_discount ON fact_sales(discount_key)",
        "CREATE INDEX idx_fact_demographic ON fact_sales(demographic_key)",
    ]:
        con.execute(stmt)
    con.commit()

    tables = ["dim_date", "dim_customer", "dim_category", "dim_location", "dim_payment",
              "dim_discount", "dim_demographic", "fact_sales", "rejected_rows"]
    counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
    con.close()
    return counts


# ------------------------------------------------------------------------- run
def run() -> dict:
    t0 = time.perf_counter()
    raw = extract()
    clean, rejected, stats = transform(raw)
    counts = load(clean, rejected)
    stats["warehouse_table_rows"] = counts
    stats["runtime_seconds"] = round(time.perf_counter() - t0, 2)

    # every raw row is loaded, rejected, or an exact duplicate
    accounted = stats["clean_rows"] + stats["rejected_rows"] + stats["exact_duplicates_removed"]
    stats["reconciliation_ok"] = accounted == stats["raw_rows"]
    assert stats["reconciliation_ok"], "Row counts do not reconcile"
    assert counts["fact_sales"] == stats["clean_rows"], "Fact rows differ from clean rows"

    REPORT_PATH.write_text(json.dumps(stats, indent=2, default=int))
    return stats


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, default=int))
