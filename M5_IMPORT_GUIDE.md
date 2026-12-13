# Reproducible M5 import: one store, 20 products

**Current local state after the authorized M5-only reset:** product IDs **1-20**, one
retained admin, 35,043 daily observations, 5,106 prices, and no inventory or sales orders.
Old IDs 13-32 / 33-52 and previous run UUIDs must not be reused as cohort identifiers.
See [Historical Sales guide](HISTORICAL_SALES_GUIDE.md) for the read-only UI/API and reset steps.

## Scope

The default import reads **CA_1**, takes the first **20 lexicographically sorted
item IDs**, and preserves their historical daily unit sales. It never ranks products
using future sales or model accuracy. This is a small, reproducible demonstration
cohort, not a representative sample or the official M5 competition benchmark.

Existing MA(4), SES(alpha=0.35), naive, and weekly XGBoost are unchanged. Calendar
events, SNAP and prices are not new model features in this implementation.

M5 data is stored in `daily_demand`, not fabricated customer invoices. It therefore
does not alter revenue/order counts, deduct stock, create inventory, generate policies,
or manufacture supplier information. Product names are readable M5 item/store codes,
not invented commercial names. Sales-only import uses a **0 placeholder** product price;
`--with-prices` instead stores the last completed historical selling price and full price
history (section 10). Neither represents supplier cost or current stock availability.

## 1. Download the official dataset

Official sources:

- Data and rules: https://www.kaggle.com/competitions/m5-forecasting-accuracy/data
- Organizer reference: https://github.com/Mcompetitions/M5-methods
- Optional CLI: https://github.com/Kaggle/kaggle-cli

Sign in to Kaggle and accept the competition rules yourself. Download and unzip:

```text
data/m5/calendar.csv
data/m5/sales_train_evaluation.csv
```

Use these exact original filenames and headers. `sell_prices.csv` and submission
files are not required for the current ten-feature model. Do not concatenate the
validation and evaluation sales files; they overlap. Do not import submission/template
predictions as observed sales.

Browser download is sufficient. Alternatively, after installing/authenticating the
official Kaggle CLI according to its documentation, from the repository root:

```bash
mkdir -p data/m5
kaggle competitions download -c m5-forecasting-accuracy -p data/m5
unzip data/m5/m5-forecasting-accuracy.zip -d data/m5
```

The CLI is a download convenience, not a backend dependency. Keep Kaggle credentials
outside the repository. `/data/m5/` is gitignored; do not redistribute raw files without
checking the competition terms. No dataset has been downloaded by this implementation.

## 2. Apply the additive migration

From the repository root with Docker running:

```bash
docker compose up -d database
docker compose run --rm backend alembic upgrade head
docker compose up -d backend
```

New revision `c2d12eabc906` follows the purchasing migration `b1d12eabc905` and adds
`daily_demand(product_id, day, quantity)`. The first two columns form the primary key;
quantities must be nonnegative. Existing sales, inventory and forecast rows are retained.
No reset, reseed or additional Python dependency is needed. If using a stale backend
image without the existing dependencies, rebuild it first. The compose application-code
bind mount makes this importer available at `/app/utils/scripts/import_m5.py`.

## 3. Validate without database writes

```bash
docker compose run --rm --no-deps \
  -v "${PWD}/data/m5:/data/m5:ro" \
  backend python utils/scripts/import_m5.py /data/m5 \
  --store CA_1 --products 20 --dry-run
```

Expect a JSON manifest with importer version, exact item IDs, store, file SHA-256
checksums and dataset version. Dry-run does not connect to the database. Invalid
quantities, duplicate store-item rows, missing required columns, missing dates and
nonconsecutive calendar dates fail before any import writes.

## 4. Import the subset

```bash
docker compose run --rm --no-deps \
  -v "${PWD}/data/m5:/data/m5:ro" \
  backend python utils/scripts/import_m5.py /data/m5 \
  --store CA_1 --products 20 > data/m5/import-result.json
```

Open `data/m5/import-result.json`. It contains:

- `created`: true on first import, false on an identical retry.
- `dataset_version` and `checksum`: identity of source files plus selection/configuration.
- `product_ids`: your database IDs, which need not start at 1.
- `item_ids`: the 20 original M5 identifiers, ordered consistently.
- `products`: per-product coverage start and number of daily observations.
- `configuration`: source provenance and explicit data assumptions.
- `forecast_request`: a complete request body using these IDs and a historical cutoff.

Run the same import again. Expect the same IDs, `created: false`, and no extra daily
observations. The importer checks saved quantities/dates/configuration and stops if
existing evidence was edited or partially deleted rather than silently repairing it.

Changed source bytes, store, selected IDs, or importer configuration produce a new
isolated version and new products. Changing just CSV row order also changes raw-file
checksums, although the default chosen item IDs remain the same. Unrelated demo/public
products are never deleted. Concurrent identical imports may produce a unique-SKU
conflict in one process; retry after the other completes rather than deleting data.

For an explicitly frozen list, put a JSON array of exactly 20 M5 item IDs in
`data/m5/items.json`, then add `--items-file /data/m5/items.json` to both commands.
The count must agree with `--products`. For the original validation sales release,
use `--sales-file sales_train_validation.csv` explicitly; no silent fallback is used.

## 5. Generate a forecast with Swagger

1. Open http://localhost:8000/docs and authenticate as administrator.
2. Call `GET /forecast/coverage` and locate the imported `M5-...` product IDs/source `m5`.
3. Call `POST /forecast/generate` using the **forecast_request object inside the import
   result**, not the entire import-result document. It contains all 20 IDs, weekly
   horizon 8, monthly horizon 6, and the correct historical `as_of_date`.
4. Save the returned `run_id` for all subsequent reads.

Example shape only; replace the short example ID list with all 20 actual IDs:

```json
{
  "product_ids": [101, 102],
  "as_of_date": "2016-05-23",
  "weekly_horizon": 8,
  "monthly_horizon": 6
}
```

For the original evaluation release ending May 22, 2016, the recommended cutoff is
May 23, 2016. The importer calculates the cutoff from the actual files rather than
hardcoding it: the latest Monday whose preceding Sunday is covered. Validation-only
files end earlier. **Do not use today's date** against historical data.

With jq installed locally, an optional terminal shortcut is:

```bash
jq '.forecast_request' data/m5/import-result.json > data/m5/forecast-request.json
curl -X POST http://localhost:8000/forecast/generate \
  -H 'Authorization: Bearer YOUR_TOKEN' \
  -H 'Content-Type: application/json' \
  --data-binary @data/m5/forecast-request.json
```

## 6. Check predictions and evaluation

In Swagger, with the saved run ID:

| API | What to verify |
| --- | --- |
| GET /forecast/predictions, granularity=weekly | Eight future periods per available product, correct dates and selected model |
| GET /forecast/accuracy, granularity=weekly | Dataset version, daily-demand history source, training points, candidate status and comparisons |
| GET /forecast/backtest-points | Historical actual/predicted pairs, model, validation/test split and horizon step |
| GET /forecast/predictions, granularity=monthly | Six monthly periods per available product |
| GET /forecast/accuracy, granularity=monthly | Baseline comparisons; XGBoost remains weekly-only |

For well-established items with enough genuine history, weekly comparisons should
include naive, moving_average, exponential_smoothing and xgboost. XGBoost needs at
least 32 observations at the **earliest validation origin**, not merely 32 at the
final fit. Shorter/later-listed or all-zero series can legitimately be ineligible.
XGBoost is not forced to win. Selection uses validation MAE; final-test results do
not select the model. The comparison windows follow your requested horizon, not the
competition's fixed 28-day horizon or official hierarchical WRMSSE scoring.

Twenty fully available products with horizons 8/6 produce 280 future rows. With four
weekly candidates and three validation origins, they produce 2,560 weekly backtest
points; future prediction counts do not count backtest rows. Check actual statuses
instead of assuming every selected product is forecastable.

The last eight observed weeks are the held-out historical final test; preceding
origins provide validation. Future predictions after the dataset ends do **not**
have known labels in these imported files. To assess another eight-week forecast,
use an earlier cutoff with eight subsequent observed weeks and a separate evaluation.

## 7. Data preparation and reproducibility boundaries

The importer joins each `d_N` quantity to its `calendar.csv` date. It conservatively
omits leading zeros before each item's first positive sale, retaining genuine zero
observations thereafter. First sale is not proof of first listing or stock availability.
An all-zero item retains its reported dates and is flagged `no_sales_signal` later.

Weekly preparation includes only completed Monday-Sunday periods; monthly preparation
includes only completed calendar months. Lookback stays capped at 156 weeks / 60
months. Missing daily observations are errors, not zero-filled demand. Mixing imported
demand with invoice sales for the same product blocks forecasting to prevent double
counting. Existing synthetic/UCI/invoice forecasting paths remain unchanged.

M5 is observed unit sales, not unconstrained demand. No stockout correction is claimed.
The calendar's Walmart price-week key is not ISO week. Events/SNAP/price fields need
separate feature-engineering and point-in-time tests before use in XGBoost.

## 8. Replenishment and purchasing

You may configure a policy and test **simulation** recommendations using the historical
forecast and explicitly simulated stock/receipts. Imported products have no invented
inventory or supplier data. Historical simulations cannot create operational purchase
orders. A replay/sandbox business-date implementation is still separate work; this
importer does not bypass current Monday/live freshness checks or relabel old sales as
current data. Do not initialize fake current inventory simply to bypass these checks.

## 9. Automated checks

From the repository root, in a Python environment with requirements-dev.txt installed:

```bash
python -m unittest discover -s backend/tests -p 'test_m5_import.py' -v
python -m unittest discover -s backend/tests -v
```

Docker alternative (temporary test container, not your operational database):

```bash
docker compose run --rm --no-deps \
  -e PYTHONPATH=/workspace:/workspace/backend/app \
  -v "${PWD}/backend:/workspace/backend:ro" \
  backend sh -c 'pip install -r /workspace/backend/requirements-dev.txt && python -m unittest discover -s /workspace/backend/tests -v'
```

Tests generate small original-format CSV fixtures locally. They cover one store / 20
products, deterministic selection, raw-checksum versions, idempotence, changed evidence,
no fake stock/orders, invalid files, rollback, leading zeros, weekly/monthly boundaries,
cutoff isolation, migration preservation/PostgreSQL SQL, and actual model training and
persisted evaluation across all 20 fixture products. No Kaggle download is needed for
tests. Real Kaggle files and a live PostgreSQL import require a separate manual run.

## 10. Optional price history: storage only, not XGBoost features

Price import does not require or enable a new forecasting model. Normal API runs
still compare naive, MA, ES and the original ten-feature weekly XGBoost. Run settings
record `price_features_enabled: false`. The existing experimental price-aware code is
kept opt-in for research tests, not selected automatically when prices are present.

The price path requires `sell_prices.csv` and `wm_yr_wk` in `calendar.csv`. It preserves
each selected item/store's reported price by **native Saturday-Friday Walmart week**,
not ISO week. Historical prices are selling prices, not inventory quantities or supplier
purchase costs. No inventory, revenue or customer invoices are created by this import.

Apply migration `d3d12eabc907` using `docker compose exec backend alembic upgrade head`.
Using the root-level folder from the current download:

```bash
docker compose run --rm --no-deps \
  -v "${PWD}/m5-forecasting-accuracy:/data/m5:ro" \
  backend python utils/scripts/import_m5.py /data/m5 \
  --store CA_1 --products 20 --with-prices --dry-run

docker compose run --rm --no-deps \
  -v "${PWD}/m5-forecasting-accuracy:/data/m5:ro" \
  backend python utils/scripts/import_m5.py /data/m5 \
  --store CA_1 --products 20 --with-prices
```

If files are under data/m5 instead, change only the left side of the volume mount.
Price mode creates an isolated `m5-v2-...` cohort with new product IDs; it never modifies
the old sales-only `m5-v1` products or previous forecast runs. The new version includes
the sell_prices.csv checksum. The observation values remain the same for matching items.
Use the newly returned IDs when testing price-enabled catalog products. Repeating the
same command should return `created: false` and the same IDs. Altered saved price history
causes an error rather than silent overwrite.

`Product.unit_price` is populated with the last completed historical price at the sales
dataset's end as a **display snapshot only**. Full history stays in `m5_prices`; later
price records do not overwrite that snapshot. This is not today's market price.

After authorizing Swagger:

- `GET /forecast/price-history?product_id=NEW_ID&limit=500&offset=0` returns the price
  timeline, total, retailer-week IDs, native date ranges, and `used_in_forecast_models:
  false`. `catalog_price_week_end` identifies the historical date basis of the snapshot.
- `GET /products/NEW_ID` shows the historical display price rather than the old zero
  placeholder. Consult the price-history endpoint for its historical basis.
- Generate a forecast with the returned `forecast_request`. Weekly comparisons should
  still contain four models, not five. `candidate_status.xgboost_price.reason` is
  `disabled_by_configuration`. Importing prices is not an accuracy improvement by itself.
- Test identical daily quantities before/after price import: normal forecasts should
  be unchanged in the same runtime. Baselines do not use prices either.

Tests in `test_m5_prices.py` cover exact decimal prices, native week boundaries,
duplicate/malformed prices, checksum changes, reruns, API pagination, migration safety,
and default-model invariance when historical prices change. Other experimental tests
exercise explicitly opted-in research code; they do not enable that code in the API.

### Earlier two-cohort verification (superseded by the M5-only reset)

Before the authorized reset, the local files were imported and checked with these results.
The cohorts and runs in this subsection were removed. Numeric IDs can be reused after
reset and no longer identify these old records; use current IDs 1-20 instead:

- Price-history dataset: `m5-v2-7e2067f6698c44897803e9cf`, store `CA_1`.
- New product IDs: **33-52**. Old sales-only IDs **13-32** are preserved separately.
- 35,043 daily observations in the new cohort and 5,106 native-week price records.
- Source sales end on May 22, 2016; use forecast cutoff May 23, 2016.
- Repeated import returns `created: false`, the same IDs and no duplicate records.
- Product 33 has historical display price `2.24`, based on the week ending May 20, 2016.
- Price-history forecast run: `6bc66a29-e8ea-4a51-a824-b5fc325d3852`.
- Fresh sales-only comparison run: `1038a037-d412-45b4-8434-ba1a8fd5af5d`.
- Both runs created 280 forecasts with identical selected models and predicted quantities.
- Normal weekly comparison has four models; price features remain disabled.
- Existing inventory (12 rows, 1,175 units), 1,092 sales orders and 10,552 inventory logs
  were unchanged. M5 products still have no inventory records.
- All 95 backend tests passed in Docker.

In authenticated Swagger at `http://localhost:8000/docs`, inspect
`GET /forecast/price-history?product_id=33`, then send this to `POST /forecast/generate`:

```json
{
  "product_ids": [33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52],
  "as_of_date": "2016-05-23",
  "weekly_horizon": 8,
  "monthly_horizon": 6
}
```

Expect `total_products: 20`, `forecasts_created: 280`, and `unavailable_series: 0`.
Use the returned run ID in the forecast, accuracy-metrics and backtest-points endpoints.
Daily observations, not price records, remain the forecasting input. Do not omit the
product IDs: the database now contains synthetic, sales-only M5 and price-history M5
products. IDs and run UUIDs above describe this database, not a fresh installation.
