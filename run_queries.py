"""Run the analytical queries, save results as CSV, and benchmark the effect of indexes."""
import re
import sqlite3
import statistics
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "warehouse.db"
SQL_PATH = ROOT / "sql" / "analytics.sql"
OUT_DIR = ROOT / "outputs"


def load_queries() -> dict:
    text = SQL_PATH.read_text()
    parts = re.split(r"^-- name: (\w+)\s*$", text, flags=re.MULTILINE)
    return {parts[i]: parts[i + 1].strip() for i in range(1, len(parts), 2)}


def run_all(con) -> None:
    OUT_DIR.mkdir(exist_ok=True)
    for name, sql in load_queries().items():
        df = pd.read_sql_query(sql, con)
        df.to_csv(OUT_DIR / f"{name}.csv", index=False)
        print(f"\n== {name} ({len(df)} rows) ==")
        print(df.head(8).to_string(index=False))


def time_query(con, sql: str, repeats: int = 7) -> float:
    times = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        con.execute(sql).fetchall()
        times.append((time.perf_counter() - t0) * 1000)
    return statistics.median(times)


def _compare(con, label: str, sql: str, index_name: str, index_ddl: str) -> dict:
    with_idx = time_query(con, sql)
    con.execute(f"DROP INDEX {index_name}")
    without_idx = time_query(con, sql)
    con.execute(index_ddl)
    result = {"query": label, "with_index_ms": round(with_idx, 3),
              "without_index_ms": round(without_idx, 3),
              "speedup": round(without_idx / with_idx, 1)}
    print(result)
    return result


def benchmark(con) -> list:
    """Median query time (ms) with and without an index, for two query shapes.

    A selective lookup should benefit hugely; a broad range scan that touches a
    large share of the table may not benefit at all. Both are reported honestly.
    """
    print("\n== index benchmark ==")
    return [
        _compare(con, "selective: one customer's orders",
                 "SELECT SUM(net_amount), COUNT(*) FROM fact_sales WHERE customer_key = 4321",
                 "idx_fact_customer",
                 "CREATE INDEX idx_fact_customer ON fact_sales(customer_key)"),
        _compare(con, "broad: one quarter's revenue by category (~5% of rows)",
                 "SELECT c.category_name, SUM(f.net_amount) FROM fact_sales f "
                 "JOIN dim_category c ON c.category_key = f.category_key "
                 "WHERE f.date_key BETWEEN 20240101 AND 20240331 GROUP BY c.category_name",
                 "idx_fact_date",
                 "CREATE INDEX idx_fact_date ON fact_sales(date_key)"),
    ]


if __name__ == "__main__":
    con = sqlite3.connect(DB_PATH)
    run_all(con)
    benchmark(con)
    con.close()
