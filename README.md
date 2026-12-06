# Retail Orders Pipeline

A Python and PostgreSQL pipeline that validates and loads Olist retail data, builds a SQL view with one row per order, and feeds a Power BI dashboard for delivery performance and data quality.

The verified local load contains **99,441 orders** and **112,650 line items**. Replaying the same snapshot left the data unchanged. A forced failure rolled back all writes. Of 96,476 orders with both delivery dates recorded, 6,535 (6.77%) arrived after the recorded estimated delivery date.

The project runs locally on Windows using one static snapshot for noncommercial analysis.

## Run the synthetic SQL demo

With Node.js 22+ and npm, run these from the repository root:

```sh
npm --prefix demo ci --ignore-scripts
npm --prefix demo run smoke
```

The first command installs one locked dependency (PGlite). The second runs the existing reporting SQL and filter query against six synthetic orders in an embedded PostgreSQL database. No Kaggle download, database server, credentials, or Power BI installation is needed. It checks one row per order, same-day versus late delivery, missing dates, and a blank rate when no orders qualify. Expect **2 of 4 eligible** fixture orders to be late (50%); these are demonstration figures, not the Olist results above.

[View the historical Power BI capture](docs/power-bi-dashboard.png). The smoke check does not reproduce that capture, test the loader or refresh the report.

Source: Brazilian E-Commerce Public Dataset by Olist, version 2 requested from the publisher's Kaggle listing.
https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce

Licence: CC BY-NC-SA 4.0. Credit Olist and retain supplied notices, link the source and licence, identify changes when sharing, and use the same or a compatible licence when sharing adapted material. Reproduction and redistribution under this licence are for noncommercial purposes. This milestone leaves the publisher's bytes intact and keeps raw files local.
https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode

Access: the two public Kaggle API file requests returned HTTP 200 without a login or API key. The website download has a separate login flow. No account was used.

Orders has one row per order, keyed by order_id. Order items has one row per item sequence within an order, keyed by (order_id, order_item_id). Join on order_id. An order may contain items from different sellers.

order_delivered_customer_date records delivery to the customer. order_estimated_delivery_date is the recorded delivery estimate. Olist describes using the estimate date to trigger the customer survey when due. The source does not establish a contractual promise or the history of estimate revisions. Measure delivery against the recorded estimate by calendar date. shipping_limit_date is an item fulfilment deadline and is a separate field.

To acquire the input files into an empty raw folder, run:

    New-Item -ItemType Directory -Path raw -Force | Out-Null
    foreach ($name in 'olist_orders_dataset.csv','olist_order_items_dataset.csv') {
        $url = "https://www.kaggle.com/api/v1/datasets/download/olistbr/brazilian-ecommerce/${name}?datasetVersionNumber=2"
        $dest = "raw/$name.download"
        if (Test-Path -LiteralPath $dest) { throw "File already exists: $dest" }
        curl.exe --fail --silent --show-error --location --max-time 60 --output $dest $url
        if ($LASTEXITCODE -ne 0) { throw "Download failed: $name" }
    }

The input downloads are ZIP archives. The profiler reads the single expected member in memory, records SHA-256 for archive and CSV bytes, and emits a JSON profile. Missingness, invalid dates, and anomalies are counted without repairing or dropping source records. The filenames ending in .download stay under the ignored raw directory.

From this folder in PowerShell, use Python 3.12 and run:

    py -3.12 -m venv --without-pip .venv
    & .venv/Scripts/python.exe -B profile_olist.py

## PostgreSQL staging on Windows

Use the PostgreSQL 17.12 x64 binary archive linked by the Windows download page.
https://www.postgresql.org/download/windows/

The setup helper checks EDB's published SHA-256 before extracting. Run it from an elevated, interactive local PowerShell console. Enter the database administrator and loader passwords only when prompted. The service uses LocalService and is configured to start on demand. Its data directory is outside this project.

    .\setup_postgres.ps1 -Archive 'C:\path\postgresql-17.12-2-windows-x64-binaries.zip'

The helper is for a fresh install. After an interrupted run, inspect the paths, configuration and service state before retrying. To start the existing service later, use an elevated terminal and run Start-Service postgresql-retail-17.

For the staging loader, bootstrap pip into the existing isolated environment, then install the pinned driver there.

    & .venv/Scripts/python.exe -m ensurepip
    & .venv/Scripts/python.exe -m pip install -r requirements.txt
    & .venv/Scripts/python.exe -m pip check
    & .venv/Scripts/python.exe -B load_staging.py --validate-only
    & .venv/Scripts/python.exe -B load_staging.py
    & .venv/Scripts/python.exe -B load_staging.py --verify
    & .venv/Scripts/python.exe -B load_staging.py
    & .venv/Scripts/python.exe -B load_staging.py --verify
    & .venv/Scripts/python.exe -B load_staging.py --rollback-test

Compare both verification outputs, including all three content hashes. The rollback test uses the separate retail_orders_rollback database and forces a database error after copying both tables and inserting the manifest. All three relations must remain empty there.

staging.orders contains one row per order, with a text order ID primary key. staging.order_items contains one row for each item sequence under an order, with a text order ID foreign key and an integer sequence as its composite primary key. One purchase can group multiple items, so putting the delivery timestamps at item grain would repeat the same order information. The remaining identifiers and order status are text. Monetary amounts use exact numeric values. Source timestamps use timestamp without time zone, and absent optional timestamps stay NULL. The source timezone is unknown. Delivery estimates serve as estimates and do not establish a promise.

A transaction makes the two copies, row-count check, and completed manifest one atomic operation. The transaction lock serializes loader sessions. The manifest stores both CSV hashes, completion status, row counts and a timestamp with time zone. Rollback leaves no partial staging or manifest writes. The role can read and insert but cannot update, delete, or manage schema objects.

This release accepts one identified snapshot. The same successfully loaded pair of hashes returns an explicit no-op. A changed pair requires a future replacement policy. Repeatability here concerns replay of a static snapshot. Incremental ingestion would require source change tracking and rules for inserts, updates, and deletions.

Validation executed against the local files: 99,441 orders and 112,650 items passed source validation, including hashes, headers, typed fields, key uniqueness, and referential checks. The live verification below was run through psql.

To run all database acceptance checks with one private loader password prompt:

    & .venv/Scripts/python.exe -B load_staging.py --acceptance

This writes staging-verification.json only after the database counts and quality checks match the source profile, the no-op has identical content hashes, and the isolated rollback test leaves both databases in the expected state.

### Observed Windows installation and staging verification

The EDB PostgreSQL 17.12 x64 archive matched its published SHA-256. The installed executable had a valid EnterpriseDB signature. Windows PowerShell's effective Restricted policy required interactive installation commands. Initialization succeeded after a temporary ACL grant to the Windows initializer. That grant was removed and cluster ownership assigned to Administrators before service start.

The live PostgreSQL server reported 17.12. The demand-start postgresql-retail-17 service ran as NT AUTHORITY\LocalService, listening only on 127.0.0.1 and ::1 on port 5432. All four parsed host rules used SCRAM-SHA-256. retail_loader could connect to the two retail databases. It had no database-level CREATE access, and its superuser, create-database, create-role, replication and bypass-RLS flags were false.

On this machine the setup SQL created both databases and the role, then stopped at psql reconnection. The schema step was resumed explicitly for each newly created database. Enter the postgres password privately when prompted.

    $psql = 'C:\Program Files\PostgreSQL\17\bin\psql.exe'
    foreach ($db in 'retail_orders', 'retail_orders_rollback') {
        & $psql -X -h 127.0.0.1 -p 5432 -U postgres -d $db -W -v ON_ERROR_STOP=1 -1 -f .\staging.sql
        if ($LASTEXITCODE -ne 0) { throw "Staging setup failed in $db." }
    }

The Python acceptance command reached PostgreSQL but failed password authentication before writing. The same role authenticated in psql. To verify the live staging behavior, temporary psql checks outside the project validated both source CSV hashes, copied the original CSV bytes, used the loader transaction's advisory lock and manifest contract, and reused verify_staging.sql. These checks ran as retail_loader.

| Check | Observed result |
| --- | --- |
| Initial atomic load | 99,441 orders, 112,650 items and one completed manifest committed together. |
| Identical snapshot | Second invocation explicitly returned already loaded (no-op). |
| Content stability | Ordered SHA-256 content fingerprints matched before and after the no-op for orders, items and manifest. |
| Keys and joins | Both keys were unique and complete. Zero orphan items. 775 orders without items were retained. |
| Missing timestamps | Approval 160, carrier handoff 1,783, actual delivery 2,965, estimated delivery zero. |
| Delivery checks | 8 delivered without an actual timestamp, 6 actual timestamps under a different status, 23 actual deliveries before carrier handoff, 1,359 carrier handoffs before approval and 6,535 deliveries after the recorded estimate. Zero actual deliveries or estimated calendar dates preceded purchase. |
| Isolated rollback | Forced division by zero (SQLSTATE 22012) after both copies and the manifest insert. A subsequent query in retail_orders_rollback found zero orders, zero items and zero manifests. |

The database-side results above are verified through psql. The psql run established the first committed load. The later Python acceptance results are recorded below.
### Python authentication and acceptance

The failing console prompt reached PostgreSQL, which rejected the supplied password (invalid_password, SQLSTATE 28P01). The initial Psycopg traceback did not expose a SQLSTATE field. The explicit connection was 127.0.0.1:5432, retail_orders, retail_loader. The retail virtual environment uses Python 3.12.10 and Psycopg 3.2.12 with bundled libpq 16.9. The same role authenticated through psql 17.12 at the same endpoint. No PG environment variable names were present in the diagnostic process. The default libpq password and service files were absent.

With the original interpreter, driver and endpoint, a masked Windows dialog authenticated successfully. This isolated the failure to the console input path. The loader now uses that same local dialog on Windows. The Windows CPython tkinter component must be available. No change was made to SCRAM, pg_hba.conf or database privileges.

    & .\.venv\Scripts\python.exe -B .\load_staging.py --validate-only
    & .\.venv\Scripts\python.exe -B .\load_staging.py --acceptance

The Python command completed against PostgreSQL 17.12. It returned explicit no-ops on both invocations against retail_orders. Orders, items and manifest content hashes remained identical across the repeat and the isolated failure test. The quality queries matched profile.json for all checked counts. Both CSV hashes matched the original profile. In retail_orders_rollback the Python loader copied both tables and wrote the manifest inside its transaction, then caught the intentional division-by-zero. All three relations were empty afterward. See staging-verification.json for the verified counts and Python content fingerprints.

The first committed load into retail_orders was performed through psql. The isolated Python first-commit test is recorded below. Keep regular staging intact and keep the original staging schema in retail_orders_rollback empty between failure tests.
### Isolated Python first commit

Run on 28 November 2026 against PostgreSQL 17.12. The setup checked the database identity, confirmed staging_first_load did not exist, and verified that the original rollback staging was empty before creating the test schema. It granted retail_loader only schema USAGE and table SELECT and INSERT. Live checks confirmed no elevated role flags and no schema CREATE, database CREATE, or TEMP privilege. The successful test used the existing loader and verification logic. A temporary cursor adapter selected the test schema in the SQL sent to PostgreSQL.

The retained schema is historical evidence. To repeat the test, use a separate empty database. The disposable database steps below passed on the existing local PostgreSQL installation.

1. As the local database administrator, connect to the postgres database with psql -W. Check that retail_orders_release_test is absent in pg_database. If it exists, inspect it and stop.
2. Run CREATE DATABASE retail_orders_release_test; then REVOKE ALL ON DATABASE retail_orders_release_test FROM PUBLIC; and GRANT CONNECT ON DATABASE retail_orders_release_test TO retail_loader;.
3. In elevated PowerShell, append only the following rule to the cluster's pg_hba.conf if absent, then reload with pg_ctl reload -D and the same cluster data path. Keep the existing rules.

       host retail_orders_release_test retail_loader 127.0.0.1/32 scram-sha-256

4. From the project root run the following. Enter the administrator and loader passwords in their respective private prompts.

       & 'C:\Program Files\PostgreSQL\17\bin\psql.exe' -X -W -h 127.0.0.1 -p 5432 -U postgres -d retail_orders_release_test -v ON_ERROR_STOP=1 -1 -f .\staging.sql
       & .\.venv\Scripts\python.exe -B .\test_first_load.py

The test checks emptiness, forces rollback after writes, commits the first full load, verifies it from a second connection, and checks unchanged content on replay. It refuses a populated target and leaves committed test data in place. The reporting verifier separately checks the live manifest against profile.json and compares live fingerprints before and after verification. A retained first-commit schema is inspected only if present. No private verification JSON is needed.

## Milestone 3 · Order summary

`reporting.order_summary` has one row per `staging.orders.order_id`. The [view SQL](order_summary.sql) aggregates item rows by order ID before the left join. This keeps multi-item orders from multiplying order rows, preserves orders without items, and counts distinct sellers within each order. An ordinary view is sufficient for this small local snapshot and avoids maintaining a second copy or refresh process.

| Fields | Meaning |
| --- | --- |
| Order ID, status, purchase timestamp, date and month | The source order grain and status. Purchase month is the first calendar day of the purchase month. The timestamp has no source timezone. |
| Estimated delivery date and actual timestamp/date | The recorded estimate and customer delivery observation. The estimate does not establish a contractual promise. |
| Item count, distinct seller count, and has_items | Per-order item coverage. Counts are zero when no item records are available. |
| Item value and freight value | Exact numeric sums of source item price and freight, reported separately. These amounts do not measure recognised revenue or payment received. Orders without item records have NULL totals. |
| Delivery comparison eligibility | True when both calendar dates are present, regardless of status or anomaly flags. Date completeness and status are separate. |
| Late flag and days versus estimate | Actual calendar date greater than estimate means late. Actual minus estimate is negative for early, zero for same-day, and positive for late. Both outputs are NULL if either date is missing. |
| Data-quality flags | Missing actual, estimate, approval, or carrier handoff. Delivered status without actual, actual under another status, actual before purchase or carrier handoff, carrier before approval, and estimate calendar date before purchase. A timestamp-order flag requires both values. Flags can overlap. |

Olist documents Brazilian marketplace orders, item price and freight. The publisher listing and the two source CSVs used here do not explicitly identify the currency of the monetary columns. The view therefore keeps source monetary units and uses no BRL label or conversion.
https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce

From this folder in PowerShell:

    & .\.venv\Scripts\python.exe -B .\build_verify_reporting.py
    & .\.venv\Scripts\python.exe -B .\build_verify_reporting.py --verify-only

The first command creates the view and runs acceptance checks in one transaction, then confirms that a separate connection sees the committed view. If the view name is occupied, the build stops and leaves it untouched. Use the second command to check an existing installation without DDL. Enter the postgres password in the private masked Windows dialog. The runner uses the owner for view creation and switches to the built-in pg_read_all_data role within each verification transaction. It does not persist role memberships or grant retail_loader access to the view.

The verified build command ran on 28 November 2026 against local PostgreSQL 17.12 in retail_orders. It exited 0. [SQL acceptance checks](verify_reporting.sql), the [synthetic fixture](reporting_fixture.sql), and all three [example queries](reporting_examples.sql) ran during that command. The same examples can be run from psql by an authorised reporting reader using:

    \i reporting_examples.sql

The examples show monthly purchase cohorts across every status, the total late numerator and eligible denominator, and separate quality counts. The late rate is calculated from total counts and is NULL when nobody is eligible. Cohort value sums known item amounts and remains NULL for an entirely itemless cohort.

| Acceptance result | Observed |
| --- | --- |
| Order grain | 99,441 view rows. IDs are unique, complete, and match staging in both directions. |
| Item coverage and totals | 112,650 items. Exact totals reconcile across the view, staging, and raw CSV: item value 13,591,643.70 and freight 2,251,909.54 in source units. |
| Orders without items | 775, with zero counts and NULL monetary totals. Inspected one unavailable order with no items and one delivered order with 2 items from 1 seller. |
| Delivery comparison | 6,535 late of 96,476 eligible, or 6.77%. 2,965 had no actual timestamp, and none lacked an estimate. |
| Status and timestamp quality | 8 delivered without actual, 6 actual under another status, 23 actual before carrier handoff, and 1,359 handoffs before approval. No actual deliveries or estimate dates preceded purchase. Missing approval and carrier counts were 160 and 1,783. |
| Synthetic checks | Six cases passed for same-day, early, late, missing actual, missing estimate and anomalous timestamps. Zero eligible rows produced a NULL rate. |
| Preservation | Counts and SHA-256 fingerprints matched milestone 2 and the post-commit snapshot for staging, manifest, and the retained first-commit schema. Original rollback staging stayed empty. |

The complete local evidence is [reporting-verification.json](reporting-verification.json). The reporting view uses one static source snapshot and assumes no timezone. Its date-eligible rate includes unusual statuses and anomalous records if both dates are present, so read the quality flags alongside it. There is no incremental ingestion.
## Milestone 4 · Local Power BI report

![Power BI report showing monthly order counts, late delivery percentage and data-quality counts](docs/power-bi-dashboard.png)

*Across 96,476 orders with both delivery dates recorded, 6,535 (6.77%) arrived after the estimated delivery date. Another 2,965 orders had no actual delivery timestamp.*

SQL prerequisite verified on 28 November 2026 with:

    & .\.venv\Scripts\python.exe -B .\build_verify_reporting.py --verify-only

The fresh reporting-verification.json records 99,441 orders, 112,650 items, recorded item value 13,591,643.70, freight 2,251,909.54, 96,476 delivery-eligible orders, 6,535 late orders (6.77%), 2,965 missing actual delivery timestamps and 775 orders without items. These are verified SQL results. The local **Retail Orders Pipeline.pbix** is saved in the project folder and excluded from Git. The maintainer confirmed a successful 99,441-row refresh and all three DAX scenarios matched earlier SQL checks: unfiltered 6,535 late / 96,476 eligible (6.77%), August 2018 393 / 6,351 (6.19%) and 6,512 orders, and shipped status 1,107 orders with zero eligible and a blank late rate. These are maintainer-confirmed Power BI results.

To build a local copy, in Power BI Desktop choose Home > Get data > PostgreSQL database. The Desktop connection is PostgreSQL at 127.0.0.1:5432, database retail_orders, Import mode. Select only reporting.order_summary in Navigator and name the imported table order_summary. Use a dedicated reporting login with database CONNECT, schema USAGE and SELECT on that view. The current PostgreSQL access rules name only the existing roles. The new role requires a narrowly scoped loopback SCRAM rule before it can connect. Enter the password privately in Desktop's Database authentication dialog. Keep credentials outside source files.

Use [power-bi-measures.dax](power-bi-measures.dax) for the report measures. Keep date columns as Date, timestamps as Date/Time, flags as True/False, counts as Whole Number and values as Fixed Decimal Number. Retain SQL NULLs as blanks. Format Late Delivery % as a percentage and both monetary totals with two decimals and no currency symbol. Label the item-value visual "Recorded item value (source monetary units)".

Use purchase_date and order_status slicers. For both monthly charts, use purchase_month itself on the X axis rather than the automatic date hierarchy, and sort ascending. Plot Total Orders and Late Delivery % separately. Display the selected quality counts with "Actual delivery timestamp missing" as the missing-delivery label. Include this scope note: "Historical static snapshot. Delivery compared with the recorded estimate by calendar date. Currency and timezone not established."

[verify_power_bi.sql](verify_power_bi.sql) supplies the unfiltered, August 2018 and shipped-status SQL comparisons. Test those filters separately in Desktop, clear them again, then use Home > Refresh and verify the unfiltered numbers. The imported PBIX contains a local copy of the view data. Refresh requires the PostgreSQL service, the reporting login and access to the view. There is no scheduled refresh, incremental ingestion or publication. Save the PBIX locally in the project folder and keep it out of version control.

To open the existing local PBIX, use File > Open and select Retail Orders Pipeline.pbix. Clear the date and status slicers, then use Home > Refresh. On a fresh database, provision retail_reporting as a LOGIN with CONNECT on retail_orders, USAGE on reporting and SELECT only on reporting.order_summary. Set its password using psql's private password prompt. Add only the matching IPv4 SCRAM rule in the cluster's pg_hba.conf and reload:

    host retail_orders retail_reporting 127.0.0.1/32 scram-sha-256

The Windows install helper is an unverified fresh-install route. If Restricted policy blocks the script, use the reviewed commands individually in an elevated console without changing policy. The observed install required a temporary initialization-user ACL grant, removed before service start, and explicit psql logins to recover schema creation after the reconnect failed. Configure loopback listeners and SCRAM before the first service start.

### Clean release verification

The proposed release files were copied to a new folder without private verification reports. With the existing pinned archives and Python environment, profiling matched profile.json, CSV hash validation passed, and build_verify_reporting.py --verify-only exited 0. It confirmed 99,441 orders, 112,650 items, six passing synthetic checks, and unchanged staging and manifest fingerprints.

From that copy, test_first_load.py exited 0 against the newly provisioned retail_orders_release_test database. The destination started empty. The forced failure after writes rolled back to zero orders, items, and manifests. A separate connection observed the first commit of 99,441 orders, 112,650 items, and one completed manifest. The repeat returned already loaded (no-op) and all three fingerprints stayed unchanged. This test used the existing Windows PostgreSQL installation.

Fresh Kaggle acquisition remains unverified. The retry failed with curl exit 28 while connecting to www.kaggle.com:443, so source checks used the previously acquired pinned archives. Fresh Windows PostgreSQL installation remains unverified. The imported PBIX and generated verification reports stay local.