-- Compare each case separately against the report. Clear all other slicers.
WITH scopes AS (
    SELECT 'Unfiltered' AS scenario, NULL::date AS month, NULL::text AS status
    UNION ALL SELECT 'August 2018', DATE '2018-08-01', NULL
    UNION ALL SELECT 'Shipped status', NULL, 'shipped'
)
SELECT s.scenario, count(v.order_id) AS orders, coalesce(sum(v.item_count), 0) AS items,
       sum(v.item_value) AS recorded_item_value, sum(v.freight_value) AS recorded_freight,
       count(*) FILTER (WHERE v.delivery_comparison_eligible) AS eligible_orders,
       count(*) FILTER (WHERE v.delivery_comparison_eligible AND v.is_late_against_estimate) AS late_orders,
       count(*) FILTER (WHERE v.delivery_comparison_eligible AND v.is_late_against_estimate)::numeric
           / nullif(count(*) FILTER (WHERE v.delivery_comparison_eligible), 0) AS late_rate,
       count(*) FILTER (WHERE v.missing_actual_delivery) AS actual_delivery_timestamp_missing,
       count(*) FILTER (WHERE NOT v.has_items) AS orders_without_items
FROM scopes s
LEFT JOIN reporting.order_summary v
    ON (s.month IS NULL OR v.purchase_month = s.month)
   AND (s.status IS NULL OR v.order_status = s.status)
GROUP BY s.scenario
ORDER BY s.scenario;
