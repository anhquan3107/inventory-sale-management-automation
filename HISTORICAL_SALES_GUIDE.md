# Historical Sales: M5-only workspace

## Current data

The authorized reset removed all business data and non-retained users without a backup.
It retained the existing active `admin` account and its password. The database now contains:

- Dataset `m5-v2-7e2067f6698c44897803e9cf`, store `CA_1`.
- 20 products, IDs **1-20** (not the previous 33-52).
- 35,043 daily product observations, totaling **77,866 units sold**.
- 5,106 native Walmart-week price records.
- Overall observed date range January 29, 2011 through May 22, 2016.
- No inventory, inventory logs, sales orders, policies, recommendations, purchases or saved forecasts.

Start dates differ by product: import omits leading dates before the first positive sale.
Zeros after the first sale are preserved. Unknown dates are not manufactured as zero sales.
The data remains real reported unit sales, not proof of unconstrained customer demand.

## Historical Sales page

Open `/historical-sales` in the frontend and log in with the retained admin credentials.
The sidebar distinguishes **Historical sales** from **Sales orders**.

1. Initially, all M5 products and observed dates are included.
2. Select a product and optional inclusive start/end dates, then press Apply.
3. Choose Daily, Weekly or Monthly. These are per-product totals, not customer orders.
4. Summary values cover the entire applied filter, not just the current page.
5. Use pagination or change the page size. Reset clears product/date filters.

Example: select `FOODS_1_001 / CA_1`, May 2 through May 15, 2016.
Daily shows 14 rows; Weekly shows two full Monday-Sunday weeks; Monthly shows one
partial May row. Each view totals **18 units** for these same filters.

## Authenticated read-only API

`GET /historical-sales/products` lists M5 products with store/item IDs, dataset version,
actual observed date bounds, and daily observation counts. No IDs are hard-coded in the UI.

`GET /historical-sales` accepts:

| Parameter | Meaning |
| --- | --- |
| product_id | Optional M5 product ID; omitted means all M5 products |
| date_from / date_to | Optional inclusive ISO calendar dates |
| granularity | daily (default), weekly, monthly |
| limit / offset | Default 25 / 0, maximum page size 200 |

Example requests in authenticated Swagger at `http://localhost:8000/docs`:

```text
/historical-sales?product_id=1&date_from=2016-05-02&date_to=2016-05-15&granularity=daily
/historical-sales?product_id=1&date_from=2016-05-02&date_to=2016-05-15&granularity=weekly
/historical-sales?product_id=1&date_from=2016-05-02&date_to=2016-05-15&granularity=monthly
```

Responses include paginated `items`, total matching bucket count, and full-filter `summary`:
total units, daily records (product-day pairs), distinct products, distinct calendar dates,
and first/last observed dates. A calendar day with 20 product rows is 20 daily observations,
not 20 calendar days or 20 customer orders.

Weekly boundaries are Monday-Sunday. Monthly boundaries are calendar months. Filters
apply **before** aggregation. Rows retain their natural period boundaries while
`observed_from`, `observed_through`, `observed_days` and `is_partial` describe the included
observations. Missing days or clipped date ranges flag a partial period; no extrapolation
or zero-filling occurs. Walmart price weeks remain separate Saturday-Friday periods.

This browser intentionally includes partial sales periods for inspection. Forecast data
preparation still excludes unfinished/incomplete periods independently.

Bad date ranges/parameters return 422; unknown or non-M5 product filters return 404.
An empty valid range returns an empty page and zero totals. Authentication is required.
There are no create/update/delete routes for historical observations.

## Forecast and replenishment testing

Use `POST /forecast/generate` with the IDs returned by `/historical-sales/products`:

```json
{
  "product_ids": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20],
  "as_of_date": "2016-05-23",
  "weekly_horizon": 8,
  "monthly_horizon": 6
}
```

Expect 20 products, 280 predictions and zero unavailable series. Inspect `/forecast/accuracy`,
`/forecast/predictions` and `/forecast/backtest-points` using the returned run ID. Importing
prices does not enable price model features. Existing naive/MA/ES/weekly XGBoost remain.

For replenishment, create a policy through `PUT /decisions/policies/1`, then use
`POST /decisions/generate` in **simulation** mode with explicitly assumed on-hand stock
and incoming receipts. Recommendations start pending and are reviewed in the Simulation
Decision Inbox. The reset did not create a policy or invent stock. Historical M5 forecasts
cannot create current operational purchase orders.

## Repeat the destructive reset only when intended

Run from the repository root. This removes ALL business data again, including anything
you create while testing; it is not the normal repeat-import command. Stop application
writers while resetting. Source files are fully validated first. PostgreSQL table reset
and reimport share a transaction, so import failure rolls back the deletion.

```bash
docker compose stop backend
docker compose run --rm --no-deps \
  -v "${PWD}/m5-forecasting-accuracy:/data/m5:ro" \
  backend python utils/scripts/reset_to_m5.py /data/m5 \
  --store CA_1 --products 20 --confirm-reset
docker compose start backend
```

One active admin is retained (preferring username `admin`). Without an active admin or
explicit `--confirm-reset`, the command refuses to reset. Migrations and the retained
account are preserved. Normal idempotent import remains `import_m5.py --with-prices`.

## Verification

Backend tests cover authentication, inclusive dates, zero-sales days, product isolation,
pagination, Monday/month/year boundaries, filtered totals, partial periods, empty ranges,
and absence of inventory/order/log mutations. Actual PostgreSQL and browser checks
verified 77,866 total units, the 18-unit example, filtering, pagination, and mobile layout.
The full backend suite passed 108 tests. Frontend production build and ESLint passed;
Vite still reports its existing large-bundle warning. Reset tests check missing-admin
refusal, PostgreSQL-only operation, rollback on import failure, and preservation of users
and migration state. The live reset was also verified against actual PostgreSQL counts.
