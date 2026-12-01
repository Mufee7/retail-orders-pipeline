WITH items AS (
    SELECT order_id,
           count(*) AS item_count,
           count(DISTINCT seller_id) AS distinct_seller_count,
           sum(price) AS item_value,
           sum(freight_value) AS freight_value
    FROM staging.order_items
    GROUP BY order_id
)
SELECT o.order_id,
       o.order_status,
       o.order_purchase_timestamp AS purchase_timestamp,
       o.order_purchase_timestamp::date AS purchase_date,
       date_trunc('month', o.order_purchase_timestamp)::date AS purchase_month,
       o.order_estimated_delivery_date::date AS estimated_delivery_date,
       o.order_delivered_customer_date AS actual_delivery_timestamp,
       o.order_delivered_customer_date::date AS actual_delivery_date,
       coalesce(i.item_count, 0) AS item_count,
       coalesce(i.distinct_seller_count, 0) AS distinct_seller_count,
       i.item_value,
       i.freight_value,
       i.order_id IS NOT NULL AS has_items,
       o.order_estimated_delivery_date IS NOT NULL
           AND o.order_delivered_customer_date IS NOT NULL AS delivery_comparison_eligible,
       o.order_delivered_customer_date::date > o.order_estimated_delivery_date::date
           AS is_late_against_estimate,
       o.order_delivered_customer_date::date - o.order_estimated_delivery_date::date
           AS delivery_days_vs_estimate,
       o.order_delivered_customer_date IS NULL AS missing_actual_delivery,
       o.order_estimated_delivery_date IS NULL AS missing_estimated_delivery,
       o.order_approved_at IS NULL AS missing_approval,
       o.order_delivered_carrier_date IS NULL AS missing_carrier_handoff,
       o.order_status = 'delivered' AND o.order_delivered_customer_date IS NULL
           AS delivered_without_actual,
       o.order_status <> 'delivered' AND o.order_delivered_customer_date IS NOT NULL
           AS actual_with_other_status,
       coalesce(o.order_delivered_customer_date < o.order_purchase_timestamp, false)
           AS actual_before_purchase,
       coalesce(o.order_delivered_customer_date < o.order_delivered_carrier_date, false)
           AS actual_before_carrier,
       coalesce(o.order_delivered_carrier_date < o.order_approved_at, false)
           AS carrier_before_approval,
       coalesce(o.order_estimated_delivery_date::date < o.order_purchase_timestamp::date, false)
           AS estimate_before_purchase
FROM staging.orders AS o
LEFT JOIN items AS i USING (order_id)
