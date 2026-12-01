CREATE SCHEMA staging;
REVOKE ALL ON SCHEMA staging FROM PUBLIC;

CREATE TABLE staging.orders (
    order_id text PRIMARY KEY CHECK (btrim(order_id) <> ''),
    customer_id text NOT NULL CHECK (btrim(customer_id) <> ''),
    order_status text NOT NULL CHECK (btrim(order_status) <> ''),
    order_purchase_timestamp timestamp without time zone NOT NULL,
    order_approved_at timestamp without time zone,
    order_delivered_carrier_date timestamp without time zone,
    order_delivered_customer_date timestamp without time zone,
    order_estimated_delivery_date timestamp without time zone NOT NULL
);

CREATE TABLE staging.order_items (
    order_id text NOT NULL REFERENCES staging.orders (order_id),
    order_item_id integer NOT NULL CHECK (order_item_id > 0),
    product_id text NOT NULL CHECK (btrim(product_id) <> ''),
    seller_id text NOT NULL CHECK (btrim(seller_id) <> ''),
    shipping_limit_date timestamp without time zone NOT NULL,
    price numeric NOT NULL,
    freight_value numeric NOT NULL,
    PRIMARY KEY (order_id, order_item_id)
);

CREATE TABLE staging.load_manifest (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    orders_sha256 text NOT NULL CHECK (orders_sha256 ~ '^[0-9a-f]{64}$'),
    items_sha256 text NOT NULL CHECK (items_sha256 ~ '^[0-9a-f]{64}$'),
    status text NOT NULL CHECK (status = 'completed'),
    orders_count bigint NOT NULL CHECK (orders_count > 0),
    items_count bigint NOT NULL CHECK (items_count > 0),
    completed_at timestamp with time zone NOT NULL DEFAULT clock_timestamp()
);

GRANT USAGE ON SCHEMA staging TO retail_loader;
GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA staging TO retail_loader;
