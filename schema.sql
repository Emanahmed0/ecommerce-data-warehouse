-- Star schema for e-commerce transactions (SQLite syntax; portable to PostgreSQL with small changes)
--
-- Design note: in the source data the same customer id (CID) appears with different gender,
-- age group and location across orders, so those are stored per transaction
-- (dim_demographic, dim_location on the fact row), not as fixed customer attributes.

DROP TABLE IF EXISTS fact_sales;
DROP TABLE IF EXISTS dim_date;
DROP TABLE IF EXISTS dim_customer;
DROP TABLE IF EXISTS dim_category;
DROP TABLE IF EXISTS dim_location;
DROP TABLE IF EXISTS dim_payment;
DROP TABLE IF EXISTS dim_discount;
DROP TABLE IF EXISTS dim_demographic;
DROP TABLE IF EXISTS rejected_rows;

CREATE TABLE dim_date (
    date_key     INTEGER PRIMARY KEY,      -- YYYYMMDD
    full_date    TEXT NOT NULL,
    year         INTEGER NOT NULL,
    quarter      INTEGER NOT NULL,
    month        INTEGER NOT NULL,
    month_name   TEXT NOT NULL,
    day_of_week  TEXT NOT NULL,
    is_weekend   INTEGER NOT NULL
);

CREATE TABLE dim_customer (
    customer_key INTEGER PRIMARY KEY,
    customer_id  TEXT NOT NULL UNIQUE
);

CREATE TABLE dim_category (
    category_key  INTEGER PRIMARY KEY,
    category_name TEXT NOT NULL UNIQUE
);

CREATE TABLE dim_location (
    location_key INTEGER PRIMARY KEY,
    city         TEXT NOT NULL UNIQUE
);

CREATE TABLE dim_payment (
    payment_key    INTEGER PRIMARY KEY,
    payment_method TEXT NOT NULL UNIQUE
);

CREATE TABLE dim_discount (
    discount_key  INTEGER PRIMARY KEY,
    discount_name TEXT NOT NULL UNIQUE      -- 'No Discount' when none was used
);

CREATE TABLE dim_demographic (
    demographic_key INTEGER PRIMARY KEY,
    gender          TEXT NOT NULL,
    age_group       TEXT NOT NULL,
    UNIQUE (gender, age_group)
);

CREATE TABLE fact_sales (
    sales_key       INTEGER PRIMARY KEY,
    transaction_id  TEXT NOT NULL UNIQUE,
    date_key        INTEGER NOT NULL REFERENCES dim_date(date_key),
    purchase_hour   INTEGER NOT NULL CHECK (purchase_hour BETWEEN 0 AND 23),
    customer_key    INTEGER NOT NULL REFERENCES dim_customer(customer_key),
    category_key    INTEGER NOT NULL REFERENCES dim_category(category_key),
    location_key    INTEGER NOT NULL REFERENCES dim_location(location_key),
    payment_key     INTEGER NOT NULL REFERENCES dim_payment(payment_key),
    discount_key    INTEGER NOT NULL REFERENCES dim_discount(discount_key),
    demographic_key INTEGER NOT NULL REFERENCES dim_demographic(demographic_key),
    discount_availed INTEGER NOT NULL CHECK (discount_availed IN (0, 1)),
    discount_amount REAL NOT NULL CHECK (discount_amount >= 0),
    gross_amount    REAL NOT NULL CHECK (gross_amount > 0),
    net_amount      REAL NOT NULL CHECK (net_amount >= 0)
);

-- Quarantine table: rows that failed validation, with the reason
CREATE TABLE rejected_rows (
    transaction_id TEXT,
    reason         TEXT NOT NULL,
    raw_row        TEXT
);
