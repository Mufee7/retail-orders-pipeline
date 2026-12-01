\set ON_ERROR_STOP on
CREATE ROLE retail_loader LOGIN;
\password retail_loader
CREATE DATABASE retail_orders;
CREATE DATABASE retail_orders_rollback;
REVOKE ALL ON DATABASE retail_orders FROM PUBLIC;
REVOKE ALL ON DATABASE retail_orders_rollback FROM PUBLIC;
GRANT CONNECT ON DATABASE retail_orders, retail_orders_rollback TO retail_loader;

\connect retail_orders
BEGIN;
\ir staging.sql
COMMIT;

\connect retail_orders_rollback
BEGIN;
\ir staging.sql
COMMIT;
