-- name: yearly_revenue
-- Orders and net revenue (INR) by year; note 2019 and 2024 are partial years in the data
SELECT d.year,
       COUNT(*)                      AS orders,
       ROUND(SUM(f.net_amount), 2)   AS net_revenue,
       ROUND(AVG(f.net_amount), 2)   AS avg_order_value
FROM fact_sales f
JOIN dim_date d ON d.date_key = f.date_key
GROUP BY d.year
ORDER BY d.year;

-- name: category_performance
-- Revenue and discount intensity by product category
SELECT c.category_name,
       COUNT(*)                                       AS orders,
       ROUND(SUM(f.net_amount), 2)                    AS net_revenue,
       ROUND(100.0 * SUM(f.net_amount) / SUM(SUM(f.net_amount)) OVER (), 1) AS pct_of_revenue,
       ROUND(100.0 * SUM(f.discount_amount) / SUM(f.gross_amount), 2)       AS discount_pct_of_gross
FROM fact_sales f
JOIN dim_category c ON c.category_key = f.category_key
GROUP BY c.category_name
ORDER BY net_revenue DESC;

-- name: city_category_share
-- Roll-up: share of each category inside each city's revenue (window function)
SELECT l.city, c.category_name,
       ROUND(SUM(f.net_amount), 2) AS net_revenue,
       ROUND(100.0 * SUM(f.net_amount) /
             SUM(SUM(f.net_amount)) OVER (PARTITION BY l.city), 1) AS pct_of_city
FROM fact_sales f
JOIN dim_location l ON l.location_key = f.location_key
JOIN dim_category c ON c.category_key = f.category_key
GROUP BY l.city, c.category_name
ORDER BY l.city, net_revenue DESC;

-- name: top_categories_per_year
-- RANK() window function: top 3 categories by revenue within each year
SELECT year, category_name, net_revenue, revenue_rank
FROM (
    SELECT d.year, c.category_name,
           ROUND(SUM(f.net_amount), 2) AS net_revenue,
           RANK() OVER (PARTITION BY d.year ORDER BY SUM(f.net_amount) DESC) AS revenue_rank
    FROM fact_sales f
    JOIN dim_date     d ON d.date_key     = f.date_key
    JOIN dim_category c ON c.category_key = f.category_key
    GROUP BY d.year, c.category_name
)
WHERE revenue_rank <= 3
ORDER BY year, revenue_rank;

-- name: discount_campaigns
-- Compare discount campaigns (and no discount) on order size and discount depth
SELECT di.discount_name,
       COUNT(*)                                     AS orders,
       ROUND(AVG(f.gross_amount), 2)                AS avg_gross,
       ROUND(AVG(f.net_amount), 2)                  AS avg_net,
       ROUND(100.0 * SUM(f.discount_amount) / SUM(f.gross_amount), 2) AS discount_pct_of_gross
FROM fact_sales f
JOIN dim_discount di ON di.discount_key = f.discount_key
GROUP BY di.discount_name
ORDER BY orders DESC;

-- name: payment_method_mix
SELECT p.payment_method,
       COUNT(*)                                       AS orders,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct_of_orders,
       ROUND(AVG(f.net_amount), 2)                    AS avg_net
FROM fact_sales f
JOIN dim_payment p ON p.payment_key = f.payment_key
GROUP BY p.payment_method
ORDER BY orders DESC;

-- name: age_group_by_category
-- Which categories each age group spends on
SELECT g.age_group, c.category_name,
       ROUND(SUM(f.net_amount), 2) AS net_revenue,
       ROUND(100.0 * SUM(f.net_amount) /
             SUM(SUM(f.net_amount)) OVER (PARTITION BY g.age_group), 1) AS pct_of_age_group
FROM fact_sales f
JOIN dim_demographic g ON g.demographic_key = f.demographic_key
JOIN dim_category    c ON c.category_key    = f.category_key
GROUP BY g.age_group, c.category_name
ORDER BY g.age_group, net_revenue DESC;

-- name: hour_of_day
SELECT purchase_hour, COUNT(*) AS orders, ROUND(SUM(net_amount), 2) AS net_revenue
FROM fact_sales
GROUP BY purchase_hour
ORDER BY purchase_hour;

-- name: weekend_vs_weekday
SELECT CASE d.is_weekend WHEN 1 THEN 'Weekend' ELSE 'Weekday' END AS day_type,
       COUNT(*)                    AS orders,
       ROUND(SUM(f.net_amount), 2) AS net_revenue,
       ROUND(AVG(f.net_amount), 2) AS avg_order_value
FROM fact_sales f
JOIN dim_date d ON d.date_key = f.date_key
GROUP BY d.is_weekend;
