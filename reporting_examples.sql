-- Monthly purchase cohorts. Includes every order status.
SELECT purchase_month,
       count(*) AS orders,
       count(*) FILTER (WHERE has_items) AS orders_with_items,
       sum(item_value) AS known_item_value
FROM reporting.order_summary
GROUP BY purchase_month
ORDER BY purchase_month;

-- Overall late rate. The numerator and denominator use the same date-based population.
SELECT count(*) FILTER (WHERE is_late_against_estimate) AS late_orders,
       count(*) FILTER (WHERE delivery_comparison_eligible) AS eligible_orders,
       count(*) FILTER (WHERE is_late_against_estimate)::numeric
           / nullif(count(*) FILTER (WHERE delivery_comparison_eligible), 0) AS late_rate
FROM reporting.order_summary;

-- Data quality flags can overlap. Each column counts orders with that flag.
SELECT count(*) FILTER (WHERE NOT has_items) AS orders_without_items,
       count(*) FILTER (WHERE missing_approval) AS missing_approval,
       count(*) FILTER (WHERE missing_carrier_handoff) AS missing_carrier,
       count(*) FILTER (WHERE missing_actual_delivery) AS missing_actual,
       count(*) FILTER (WHERE missing_estimated_delivery) AS missing_estimate,
       count(*) FILTER (WHERE delivered_without_actual) AS delivered_without_actual,
       count(*) FILTER (WHERE actual_with_other_status) AS actual_with_other_status,
       count(*) FILTER (WHERE actual_before_purchase) AS actual_before_purchase,
       count(*) FILTER (WHERE actual_before_carrier) AS actual_before_carrier,
       count(*) FILTER (WHERE carrier_before_approval) AS carrier_before_approval,
       count(*) FILTER (WHERE estimate_before_purchase) AS estimate_before_purchase
FROM reporting.order_summary;
