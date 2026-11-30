# inventory-sale-management-automation

## Weekly XGBoost Forecasting

XGBoost is a weekly candidate alongside naive, MA(4), and SES(alpha=0.35), not a
replacement forced to win. Monthly forecasting still uses the three baselines.
No table changes or new migration are required. Existing runs remain unchanged.

### Data flow and readable code map

```text
Covered historical sales -> completed weekly totals
    -> past-only features and historical labels
    -> identical multi-step validation/test windows for eligible candidates
    -> lowest validation MAE selects a model
    -> selected model fits all completed history and forecasts recursively
    -> saved predictions/evidence -> existing replenishment service
```

| File | Responsibility |
|---|---|
| `backend/app/services/forecast_features.py` | Build training rows and future feature rows using the same definition |
| `backend/app/services/forecast_xgboost.py` | Fit one small per-product model and predict a whole weekly horizon |
| `backend/app/services/forecast_evaluation.py` | Candidate eligibility, shared origins, metrics, validation-based selection |
| `backend/app/services/forecast_engine.py` | Run orchestration, metadata, and persistence |
| `backend/app/services/replenishment.py` | Accept new forecast-v3 runs as well as baseline-v2; ordering rules unchanged |
| `backend/tests/test_xgboost_forecast.py` | Feature values, leakage, recursion, determinism, eligibility, persistence/DSS integration |

### Features and labels

The ten ordered inputs are lagged quantities 1/2/4/8, previous-four-week mean and
population standard deviation, previous-eight-week mean and population standard
deviation, target month, and target ISO week number. Calendar values are known at
prediction time. No price, promotion, stock, or invented supplier data is used.

For a target week, the label is that week's actual sales. All lag/rolling features
exclude that target's actual. The first eight history rows are warmup, not supervised
examples: 156 observations give 148 final-fit examples. Contiguous Monday dates,
finite nonnegative quantities, and matching training feature order are required.

XGBoost uses CPU histogram trees, 80 fixed rounds, depth 2, learning rate 0.05,
regularization, seed 42, and one thread. These are a conservative starting configuration,
not optimized parameters. No early stopping or final-test parameter tuning is performed.
Parameters are centralized in `forecast_xgboost.py`, not scattered among API functions.

### Evaluation and eligibility

The existing final test remains the last requested full horizon. Up to three preceding
disjoint horizons provide expanding-origin validation. Candidate predictions inside
each horizon use earlier predictions, never the actuals from that horizon. Selection
uses validation MAE only; ties favor the earlier/simpler candidates. The final test is
reported independently, then all available completed history is used for production.

XGBoost requires at least 32 observations (eight warmup + 24 supervised rows) at the
EARLIEST existing validation origin. This is a transparent project policy, not a universal
statistical sufficiency threshold. If ineligible, exclude XGBoost from the entire
comparison and record why; do not silently move origins or compare unequal windows.
For example, 52 weeks with horizon 8 has earliest origin 20 and is ineligible; the
156-week default seed has earliest origin 124 and is eligible. Short horizons may
make a shorter series eligible. Monthly status is `weekly_only`.

Each eligible default weekly comparison now has 128 backtest points: four models x
32 points (24 validation + eight test). Monthly and short-history baseline behavior
is unchanged. The generation response still counts future rows, not backtest rows.
One product with horizons 8/6 still produces 14 future predictions if both series work.

Prediction bounds remain null: this addition does not calibrate uncertainty. Negative
XGBoost outputs are clipped to zero in both backtests and future prediction. This policy
is stored in model metadata. Forecasts can be flat or variable; neither proves quality.

### Reproducibility and storage

New runs use settings version `forecast-v3`. Run settings record the XGBoost/NumPy/SciPy/
Python versions, feature order/version, minimum data requirement, parameters, rounds,
seed, and strategy. Accuracy details record candidate eligibility/reasons, the actual
aggregate history, source configuration, and all comparison metrics. Backtest points
are saved with model name `xgboost`. Database structure does not need to change.

The model is refit per product/origin/run; no model file or cross-run cache is saved.
Training occurs synchronously in the generation request, so large catalogs can take
longer. A job queue, shared/global model, tuning, artifact registry, and monthly XGBoost
are later work. Repeatability is tested in the same runtime; bit-identical results across
different library builds/hardware are not promised. Pin/test dependencies when deploying.

### Run against your existing data

Rebuild for the new Python packages and Linux OpenMP library; do not reset volumes:

```bash
docker compose build backend
docker compose up -d backend
```

If the existing database was already migrated, this change needs no `alembic upgrade`.
Do not reseed just to add XGBoost. For a completely new environment, apply the existing
migrations and seed using the established setup procedure first.

In Swagger `/docs`, authorize and submit `POST /forecast/generate` with the actual
seeded product ID (1 is an example):

```json
{"as_of_date":"2026-11-16","weekly_horizon":8,"monthly_horizon":6,"product_ids":[1]}
```

Inspect `/forecast/accuracy?run_id=YOUR_RUN_ID&granularity=weekly`. Look for
`details.candidate_status.xgboost`, the four candidate comparisons, and the selected
model. It is valid for a baseline to win. Use `/forecast/backtest-points` with explicit
run/product to inspect historical XGBoost predictions. Old runs will not acquire an
XGBoost comparison retroactively; generate a new run.

The existing simulated recommendation API works with the new run whether XGBoost
or a baseline wins. Keep Monday cutoffs, evaluated status, explicit historical stock
assumptions, and sufficient protection horizon. No replenishment formula was changed.

### Local tests and platform requirements

Use Python 3.11+ and a virtual environment:

```bash
pip install -r backend/requirements-dev.txt
python -m unittest discover -s backend/tests -v
```

Docker's Debian image now installs `libgomp1`. Native macOS installs also need OpenMP
(normally `brew install libomp`, if Homebrew is your chosen package manager). Do not
silently skip real model tests when native loading fails; fix the runtime or use Docker.
No scikit-learn dependency is needed: training uses XGBoost's native DMatrix/train API.

Tests use isolated SQLite and controlled datasets, not the application database. They
exercise real native XGBoost fitting as well as a forced-winner integration path, because
a baseline may legitimately win a particular fixture. PostgreSQL/Docker deployment
should still be verified separately; SQLite cannot prove production lock behavior.
