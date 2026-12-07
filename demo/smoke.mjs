import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { PGlite } from '@electric-sql/pglite';

const source = (name) => readFile(new URL('../' + name, import.meta.url), 'utf8');
const [fixtures, model, scenarios] = await Promise.all([
  source('reporting_fixture.sql'),
  source('order_summary.sql'),
  source('verify_power_bi.sql'),
]);

function useFixture(sql, name, fixtureName) {
  assert.ok(sql.includes(name), 'Expected fixture substitution: ' + name);
  return sql.replaceAll(name, fixtureName);
}

const fixtureModel = useFixture(
  useFixture(model, 'staging.order_items', 'fixture_items'),
  'staging.orders', 'fixture_orders',
);
const fixtureScenarios = useFixture(scenarios, 'reporting.order_summary', 'fixture_summary');

const db = await PGlite.create();
try {
  // The SQL and fixtures are from this repository. No real DB or Olist data is used.
  await db.exec('CREATE TEMP TABLE fixture_summary AS WITH ' + fixtures +
    ', summary AS (' + fixtureModel + ') SELECT * FROM summary');
  const { rows: mismatches } = await db.query(
    'WITH ' + fixtures + `
      SELECT COALESCE(e.order_id, s.order_id) AS order_id
      FROM expected e FULL JOIN fixture_summary s USING (order_id)
      WHERE e.order_id IS NULL OR s.order_id IS NULL
        OR NOT (to_jsonb(s) @> to_jsonb(e))
      ORDER BY 1`,
  );
  assert.deepEqual(mismatches, [], 'Synthetic reporting row mismatch');
  const { rows: [counts] } = await db.query(`
    SELECT (SELECT COUNT(*)::int FROM fixture_summary) AS observed,
           (SELECT COUNT(DISTINCT order_id)::int FROM fixture_summary) AS distinct_orders
  `);
  assert.deepEqual(counts, { observed: 6, distinct_orders: 6 }, 'Expected one row per fixture order');

  const { rows } = await db.query(fixtureScenarios);
  const results = Object.fromEntries(rows.map((row) => [row.scenario, {
    orders: Number(row.orders),
    items: Number(row.items),
    eligible: Number(row.eligible_orders),
    late: Number(row.late_orders),
    rate: row.late_rate === null ? null : Number(row.late_rate),
  }]));
  assert.deepEqual(results, {
    'August 2018': { orders: 0, items: 0, eligible: 0, late: 0, rate: null },
    'Shipped status': { orders: 1, items: 0, eligible: 1, late: 1, rate: 1 },
    Unfiltered: { orders: 6, items: 3, eligible: 4, late: 2, rate: 0.5 },
  }, 'Synthetic filtered rollups mismatch');

  console.log('Synthetic SQL smoke check passed: 6 order rows and 3 filter scenarios.');
  console.log('No Olist records or Power BI execution: these figures are from synthetic test data.');
  for (const [scenario, row] of Object.entries(results)) {
    const rate = row.rate === null ? 'NULL (no eligible orders)' : (row.rate * 100).toFixed(2) + '%';
    console.log(scenario + ': ' + row.orders + ' orders, ' + row.late + '/' + row.eligible + ' late/eligible, ' + rate);
  }
} catch (error) {
  console.error('Synthetic SQL smoke check failed:', error.message);
  process.exitCode = 1;
} finally {
  await db.close();
}
