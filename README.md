# E-Commerce Data Warehouse: ETL Pipeline with Data-Quality Controls

![tests](https://github.com/Emanahmed0/ecommerce-data-warehouse/actions/workflows/tests.yml/badge.svg)

An end-to-end data engineering project. A raw e-commerce transactions file (55,000 rows) goes through an
ETL pipeline into a **star-schema data warehouse**, with validation rules, a quarantine table for
rejected rows, row-count reconciliation, automated tests, analytical SQL and an index benchmark.

**Data:** `E-com.csv` (55,000 transactions, 13 columns). It is not included here; it is the same file used in my
[applied-statistics-ecommerce-analysis](https://github.com/Emanahmed0/applied-statistics-ecommerce-analysis)
repository. Place it at `data/E-com.csv`. _[add the dataset's original source and licence]_

## Architecture

```
 E-com.csv  ->  EXTRACT  ->  TRANSFORM  ->  LOAD  ->  warehouse.db (star schema)
 (all text)     read as      rename, clean,   dims +       dim_date, dim_customer, dim_category,
                strings      validate,        fact         dim_location, dim_payment, dim_discount,
                             deduplicate                   dim_demographic, fact_sales, rejected_rows
                                  |
                                  +--> failed rows + reason -> rejected_rows (quarantine)
```

`fact_sales` holds one row per transaction (discount flag, discount, gross and net amounts, purchase
hour) and links to seven dimensions through surrogate keys.

## Validation rules

| Rule | Action |
|---|---|
| Exact duplicate rows | removed and counted |
| Missing customer or transaction id | rejected |
| Purchase date that does not parse (`dd-mm-yy HH:MM`) | rejected |
| Non-numeric amounts, or gross amount not above 0 | rejected |
| Discount flag not Yes/No, or flag inconsistent with name and amount | rejected |
| **Discount greater than gross amount (negative net)** | rejected |
| Net amount differing from gross minus discount by more than 0.01 | rejected |
| Repeated transaction id | rejected |
| Missing discount name when no discount was used | labelled `No Discount` |

Every raw row is either loaded, rejected or an exact duplicate, and the pipeline asserts this
(`loaded + rejected + duplicates = raw rows`).

## Run it

```bash
pip install -r requirements.txt
python src/pipeline.py               # builds data/warehouse.db and data/quality_report.json
python -m unittest discover tests -v # 17 tests (12 run without the data file; the 5 warehouse-integrity tests need step 1 first)
python src/run_queries.py            # analytical queries -> outputs/*.csv, plus index benchmark
```

## Results

| Measure | Value |
|---|---|
| Raw rows | 55,000 |
| Exact duplicates | 0 |
| Rejected rows | 613 (all: discount greater than gross amount) |
| Rows loaded into `fact_sales` | 54,387 |
| Reconciliation | passes |
| Pipeline runtime | about 1 second |
| Tests | 17 of 17 pass |

**Independent cross-check.** Row count, total net amount (158,244,626.21), total gross amount, per-year
revenue and per-category counts in the warehouse were recomputed directly from the raw file with
separate code and match exactly.

**Index benchmark** (median of 7 runs; exact numbers vary by machine). A selective lookup (one
customer's orders) was several hundred times faster with an index. A broader scan (one quarter, about 5%
of rows, joined to a dimension) was about 5 times faster.

## Analytical queries (`sql/analytics.sql`)

Yearly revenue, category performance with share of revenue (window function), city-by-category roll-up,
top-3 categories per year (`RANK()`), discount campaign comparison, payment-method mix, age group by
category, hour-of-day demand, and weekend versus weekday.

## Data notes and caveats

- **Customer ids are not stable identities.** The same `CID` appears with different gender, age group
  and location in 77% to 92% of repeat customers' orders. Because of this, those attributes are stored
  per transaction instead of in the customer dimension, and the project does not report customer-level
  metrics such as lifetime value or repeat-purchase rates.
- **Very uniform results across groups.** Average order value, discount share of gross and payment-method
  averages are nearly identical across categories, campaigns and payment methods, and the three gender
  values are almost equally frequent. Treat the query results as a demonstration of the pipeline, not as
  business findings.
- 2019 and 2024 are partial years (data runs from September 2019 to September 2024).
- Amounts are in INR as labelled in the source.

## Limitations

- Uses **SQLite** for zero setup; the SQL is portable to PostgreSQL with small changes.
- Single local batch job: no scheduler (Airflow/Prefect), containers or streaming.
- Dimensions are rebuilt on every run and are not tracked as slowly changing dimensions.

## Possible next steps

Move to PostgreSQL, add Docker and an Airflow DAG, add incremental loads, or process a larger dataset
with PySpark.

## Project layout

```
src/pipeline.py        extract, transform, validate, load, reconcile
src/run_queries.py     run analytics, export CSVs, index benchmark
sql/schema.sql         star schema DDL
sql/analytics.sql      analytical queries
tests/                 unit and integrity tests
outputs/               query results from the last run
```
