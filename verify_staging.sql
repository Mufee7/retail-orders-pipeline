WITH orders_quality AS (
    SELECT count(*) AS orders,
           count(DISTINCT order_id) AS unique_order_keys,
           count(*) FILTER (WHERE order_id IS NULL OR btrim(order_id) = '') AS missing_order_keys,
           count(*) FILTER (WHERE order_approved_at IS NULL) AS missing_approval,
           count(*) FILTER (WHERE order_delivered_carrier_date IS NULL) AS missing_carrier,
           count(*) FILTER (WHERE order_delivered_customer_date IS NULL) AS missing_actual,
           count(*) FILTER (WHERE order_estimated_delivery_date IS NULL) AS missing_estimate,
           count(*) FILTER (WHERE order_status = 'delivered' AND order_delivered_customer_date IS NULL) AS delivered_without_actual,
           count(*) FILTER (WHERE order_status <> 'delivered' AND order_delivered_customer_date IS NOT NULL) AS actual_with_other_status,
           count(*) FILTER (WHERE order_delivered_customer_date < order_purchase_timestamp) AS actual_before_purchase,
           count(*) FILTER (WHERE order_delivered_customer_date < order_delivered_carrier_date) AS actual_before_carrier,
           count(*) FILTER (WHERE order_delivered_carrier_date < order_approved_at) AS carrier_before_approval,
           count(*) FILTER (WHERE order_estimated_delivery_date::date < order_purchase_timestamp::date) AS estimate_before_purchase,
           count(*) FILTER (WHERE order_delivered_customer_date::date > order_estimated_delivery_date::date) AS after_estimate
    FROM staging.orders
), items_quality AS (
    SELECT count(*) AS items,
           count(DISTINCT (i.order_id, i.order_item_id)) AS unique_item_keys,
           count(*) FILTER (WHERE i.order_id IS NULL OR btrim(i.order_id) = '' OR i.order_item_id IS NULL) AS missing_item_keys,
           count(*) FILTER (WHERE o.order_id IS NULL) AS orphan_items
    FROM staging.order_items i
    LEFT JOIN staging.orders o USING (order_id)
)
SELECT orders_quality.*, items_quality.*,
       (SELECT count(*) FROM staging.orders o WHERE NOT EXISTS
           (SELECT 1 FROM staging.order_items i WHERE i.order_id = o.order_id)) AS orders_without_items,
       (SELECT count(*) FROM staging.load_manifest) AS manifest_rows
FROM orders_quality CROSS JOIN items_quality;
