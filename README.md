# inventory-sale-management-automation

## M5 Forecasting Data

See [M5_IMPORT_GUIDE.md](M5_IMPORT_GUIDE.md) for downloading the official data,
importing a reproducible CA_1 / 20-product subset, and testing existing forecasting
models. Imported daily demand stays separate from invoices, revenue and inventory.

Optional `--with-prices` imports versioned historical selling prices for display and
inspection. Price features remain disabled in normal XGBoost runs; see section 10
of the guide for importing and verifying the historical price timeline.

## Historical Sales

See [HISTORICAL_SALES_GUIDE.md](HISTORICAL_SALES_GUIDE.md) for the read-only
`/historical-sales` page/API, product/date filters, daily/weekly/monthly quantities,
partial-period labels, current M5-only IDs **1-20**, and the explicitly destructive
reset command. Historical observations never create sales orders or deduct inventory.
