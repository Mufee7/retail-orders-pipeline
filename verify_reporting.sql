DO $checks$
BEGIN
    IF (SELECT count(*) FROM reporting.order_summary) <> (SELECT count(*) FROM staging.orders) THEN
        RAISE EXCEPTION 'Order counts differ';
    END IF;
    IF EXISTS (SELECT order_id FROM reporting.order_summary GROUP BY order_id
               HAVING order_id IS NULL OR btrim(order_id) = '' OR count(*) <> 1) THEN
        RAISE EXCEPTION 'Reporting keys are missing or duplicated';
    END IF;
    IF EXISTS (
        (SELECT order_id FROM staging.orders EXCEPT SELECT order_id FROM reporting.order_summary)
        UNION ALL
        (SELECT order_id FROM reporting.order_summary EXCEPT SELECT order_id FROM staging.orders)
    ) THEN
        RAISE EXCEPTION 'Source and reporting order IDs differ';
    END IF;
    IF (SELECT sum(item_count) FROM reporting.order_summary) IS DISTINCT FROM
       (SELECT count(*) FROM staging.order_items) THEN
        RAISE EXCEPTION 'Item counts do not reconcile';
    END IF;
    IF (SELECT sum(item_value) FROM reporting.order_summary) IS DISTINCT FROM
       (SELECT sum(price) FROM staging.order_items)
       OR (SELECT sum(freight_value) FROM reporting.order_summary) IS DISTINCT FROM
          (SELECT sum(freight_value) FROM staging.order_items) THEN
        RAISE EXCEPTION 'Exact monetary totals do not reconcile';
    END IF;
    IF EXISTS (
        SELECT 1 FROM reporting.order_summary r
        LEFT JOIN LATERAL (
            SELECT count(*) AS n, count(DISTINCT seller_id) AS sellers,
                   sum(price) AS value, sum(freight_value) AS freight
            FROM staging.order_items i WHERE i.order_id = r.order_id
        ) i ON true
        WHERE (r.item_count, r.distinct_seller_count, r.item_value, r.freight_value, r.has_items)
           IS DISTINCT FROM (i.n, i.sellers, i.value, i.freight, i.n > 0)
    ) THEN
        RAISE EXCEPTION 'Per-order item aggregation or empty-order semantics differ';
    END IF;
    IF EXISTS (
        SELECT 1 FROM reporting.order_summary r JOIN staging.orders o USING (order_id)
        WHERE (r.order_status, r.purchase_timestamp, r.purchase_date, r.purchase_month,
               r.estimated_delivery_date, r.actual_delivery_timestamp, r.actual_delivery_date)
            IS DISTINCT FROM
              (o.order_status, o.order_purchase_timestamp, o.order_purchase_timestamp::date,
               date_trunc('month', o.order_purchase_timestamp)::date,
               o.order_estimated_delivery_date::date, o.order_delivered_customer_date,
               o.order_delivered_customer_date::date)
           OR r.delivery_comparison_eligible IS DISTINCT FROM
               (r.actual_delivery_date IS NOT NULL AND r.estimated_delivery_date IS NOT NULL)
           OR r.is_late_against_estimate IS DISTINCT FROM
               (r.actual_delivery_date > r.estimated_delivery_date)
           OR r.delivery_days_vs_estimate IS DISTINCT FROM
               (r.actual_delivery_date - r.estimated_delivery_date)
           OR r.delivered_without_actual IS DISTINCT FROM
               (r.order_status = 'delivered' AND r.actual_delivery_date IS NULL)
           OR r.actual_with_other_status IS DISTINCT FROM
               (r.order_status <> 'delivered' AND r.actual_delivery_date IS NOT NULL)
    ) THEN
        RAISE EXCEPTION 'Order attributes, delivery eligibility, null handling or status handling differ';
    END IF;
END
$checks$;
