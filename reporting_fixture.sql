-- Synthetic only. Missing estimate is included to exercise defensive null handling.
fixture_orders(order_id, order_status, order_purchase_timestamp, order_approved_at,
               order_delivered_carrier_date, order_delivered_customer_date,
               order_estimated_delivery_date) AS (
    VALUES
      ('same_day', 'delivered', timestamp '2020-01-01', NULL::timestamp,
       NULL::timestamp, timestamp '2020-01-05 23:59', timestamp '2020-01-05'),
      ('early', 'delivered', timestamp '2020-01-01', NULL, NULL,
       timestamp '2020-01-04', timestamp '2020-01-05'),
      ('late', 'shipped', timestamp '2020-01-01', NULL, NULL,
       timestamp '2020-01-06', timestamp '2020-01-05'),
      ('missing_actual', 'delivered', timestamp '2020-01-01', NULL, NULL,
       NULL, timestamp '2020-01-05'),
      ('missing_estimate', 'delivered', timestamp '2020-01-01', NULL, NULL,
       timestamp '2020-01-06', NULL),
      ('anomalous', 'delivered', timestamp '2020-01-04', timestamp '2020-01-06',
       timestamp '2020-01-05', timestamp '2020-01-03', timestamp '2020-01-02')
),
fixture_items(order_id, seller_id, price, freight_value) AS (
    VALUES ('same_day', 'a', 0.10::numeric, 0.20::numeric),
           ('same_day', 'a', 0.20, 0.10),
           ('same_day', 'b', 0.30, 0.40)
),
expected(order_id, delivery_comparison_eligible, is_late_against_estimate,
         delivery_days_vs_estimate, missing_actual_delivery, missing_estimated_delivery,
         delivered_without_actual, actual_with_other_status, actual_before_purchase,
         actual_before_carrier, carrier_before_approval, estimate_before_purchase,
         item_count, distinct_seller_count, has_items, item_value, freight_value) AS (
    VALUES
      ('same_day', true, false, 0, false, false, false, false, false, false, false, false,
       3::bigint, 2::bigint, true, 0.60::numeric, 0.70::numeric),
      ('early', true, false, -1, false, false, false, false, false, false, false, false,
       0, 0, false, NULL, NULL),
      ('late', true, true, 1, false, false, false, true, false, false, false, false,
       0, 0, false, NULL, NULL),
      ('missing_actual', false, NULL, NULL, true, false, true, false, false, false, false, false,
       0, 0, false, NULL, NULL),
      ('missing_estimate', false, NULL, NULL, false, true, false, false, false, false, false, false,
       0, 0, false, NULL, NULL),
      ('anomalous', true, true, 1, false, false, false, false, true, true, true, true,
       0, 0, false, NULL, NULL)
)
