# Changelog

## 0.8.0

### Compatibility

- The plugin now supports InvenTree 1.7.0 and later (previously 1.7.7 and later). Every test passed on each release from 1.7.0 to 1.7.7. 1.7.7 is still recommended: see [compatibility](docs/installation.md#compatibility).
- The tests run against the oldest supported release of InvenTree, and the latest release of each minor version since then. A new release of InvenTree is tested within a week, without a change to the plugin.

### Security

- OAuth2 tokens can now be used, and their scopes are enforced. Previously InvenTree refused every OAuth2 token for the URLs of plugins, before their scopes were checked. The endpoints are now authenticated as InvenTree's own API is: with a session, an API token, basic authentication or an OAuth2 token. See the [scopes](README.md#api) which each endpoint requires. Supplier data requires `r:view:purchase_order`, and a token is always limited by the permissions of its user.
- An API token must be sent as `Authorization: Token ...`, as for InvenTree's own API. `Bearer` is for OAuth2 tokens.
- A user can no longer start another analysis while one is in progress. The request is refused with status 409 until the run has finished, or for 5 minutes if it does not finish. Previously any number of runs could be queued.

### Performance

Measured with 5,000 parts, a year of stock usage (439,000 audit log entries) and a year of daily analysis runs (1.8 million results), on PostgreSQL and an Apple M2 processor. The scripts are in `perf/`: see [development](docs/development.md#performance).

| | 0.7.1 | 0.8.0 |
| --- | ---: | ---: |
| Analysis, 90 days of history (default) | 1.37 to 1.53 s | 1.30 s |
| Analysis, 365 days of history | 3.6 to 3.9 s | 2.98 s |
| Latest result of a part, warm (without the index: PostgreSQL 17 and earlier, MySQL, SQLite) | 58 ms | 0.7 ms |
| Latest result of a part, from disk (as above) | 1,222 ms | 40 to 95 ms |

- The analysis reads only the values of the audit log which it uses. An audit log entry with unexpected data now counts as no usage, rather than failing the analysis.
- Results are indexed by part. The latest result of a part, which the panel on each part page shows, was otherwise read from every result of every run. PostgreSQL 18 could already use the existing index.
- The results API, the purchasing report and the assistant tools did not need changes: each uses the same number of database queries for any number of parts. A page of 50 results takes 10 to 30 ms, the purchasing report 41 to 50 ms (1,944 parts to order), and each assistant tool 2 to 29 ms.

### Tests

- Added tests of the web interface, with Vitest and React Testing Library: the dashboard item, the filters of the results table, the purchasing report and the assistant chat. They run in CI.
- Added tests of OAuth2 tokens with the right, missing and unrelated scopes, of expired tokens, API tokens and anonymous requests, for every endpoint.

This version includes a database migration, which adds an index: run `invoke migrate` after upgrading, and restart the server. The web interface has not changed.

## 0.7.1

- Changed the default models of the assistant to smaller, less expensive ones: `claude-haiku-5-5` (previously `claude-opus-5-5`) for Anthropic, and `gpt-6-luna` (previously `gpt-6.2-sol`) for OpenAI. This applies if **Assistant model** is empty. To keep using the previous model, enter its name there.

There is no database migration.

## 0.7.0

- Added an assistant, which answers questions such as "What should I order this week?" from the results of this plugin. It is a tab on the Inventory Assistant page, and is **off by default**.
  - Supports OpenAI, Anthropic, and your own Ollama server. OpenAI and Anthropic receive the questions and the inventory data needed to answer them: see [privacy](README.md#privacy).
  - Each answer lists the data which was used. Answers with numbers which do not match that data are corrected or withheld.
  - It can only read data, and follows the permissions of the user. Suppliers and prices require permission to view purchase orders.
  - The number of questions per user per day, the tokens per answer, and the time per answer are limited.
- Added `assistant/` and `assistant/chat/` to the API.

This version includes a database migration: run `invoke migrate` after upgrading. Then run `invoke static` to install the files of the web interface, and restart the server.

## 0.6.0

- Added screens to the InvenTree web interface, which require **Enable interface integration** to be turned on in the InvenTree plugin settings:
  - A dashboard item with the latest run, the number of parts which need ordering, need building or are at risk of running out, and a button to run an analysis.
  - An "Inventory Assistant" page with a table of results, a chart of forecast stock for each part, and the purchasing report with a CSV download.
  - A "Stock Forecast" panel on the page of each part.
- Nothing is shown to users who may not view parts and stock. Suppliers, prices and the purchasing report are only shown to users who may view purchase orders.
- Added `parts/<part id>/latest-result/` to the API, with the most recent result for a part.
- Added `search`, `ordering` and `needs_building` for results, `status` for runs, and `limit` and `offset` for both. `status/` now includes `can_view_suppliers`.

There is no database migration. After upgrading, run `invoke static` to install the files of the web interface, and restart the server.

## 0.5.1

- The package now includes its author, keywords and project links, and the links to the documentation work on PyPI.
- Added instructions for installing the plugin from PyPI, with pip or from InvenTree.

There are no changes to the plugin itself, and no database migration.

## 0.5.0

- Added a purchasing report for each analysis run, at `analysis-runs/<id>/purchasing-report/`: the parts which need ordering, grouped by suggested supplier, with a subtotal for each supplier and a grand total. Add `?format=csv` to download it as CSV. It requires permission to view purchase orders.
- Added scheduled analysis runs, daily or weekly, which are off by default. A chosen group is notified if parts need ordering, with a link to the report. This uses the new "Scheduled analysis", "Schedule frequency" and "Notify group" settings, and requires schedule integration to be enabled in InvenTree.
- Runs include a `scheduled` field. Scheduled runs can be seen by all users who may view parts and stock.

This version includes a database migration: run `invoke migrate` after upgrading.

## 0.4.0

- Added supplier suggestions for parts to purchase: the supplier with the lowest total cost, based on price breaks, pack size and order multiple. If no supplier has price breaks, the last purchase price is used, and otherwise the default supplier is suggested.
- Added `suggested_supplier_id`, `suggested_supplier_name`, `suggested_supplier_part_sku`, `price_source`, `unit_price`, `total_price`, `currency` and `currency_conversion_failed` to results. They are null for users who do not have permission to view purchase orders.
- Added a `supplier` filter for results, which requires permission to view purchase orders.
- Changed `recommended_order_quantity` to be rounded up to the pack size and order multiple of the suggested supplier, rather than those of the default supplier. Inactive supplier parts are no longer used for this.

This version includes a database migration: run `invoke migrate` after upgrading. The new fields are null for existing results.

## 0.3.2

- Fixed parts being marked as needing building while a build order which covers the shortage is already open. The remaining quantity of open build orders (pending, in production or on hold) is now deducted from the quantity to build, and delays the order-by date.
- Added `incoming_build_quantity` to results. It is null for parts which are not built.

This version includes a database migration: run `invoke migrate` after upgrading. The new field is null for existing results.

## 0.3.1

- Fixed parts which are built being recommended for purchase. Results now include a `recommended_action`, which is `purchase`, `build`, or null if nothing is needed.
- `needs_ordering` is now only set for parts to purchase. Added `needs_building` for parts to build, to both the results and the summary of each run.
- Added a `recommended_action` filter for results. Parts which need building are listed after those which need ordering.
- Quantities to build are not rounded up to a supplier's pack size.

This version includes a database migration: run `invoke migrate` after upgrading. The new fields are null for existing results, which keep their earlier `needs_ordering` value.

## 0.3.0

- Added reorder recommendations to the results of analysis runs: incoming quantity, lead time, recommended order quantity, order-by date, and whether the part needs ordering now. Recommendations require forecasting to be enabled.
- Added a `needs_ordering` filter for results, and a `needs_ordering` count in the summary of each run.
- Results now list parts which need ordering first.
- Added the "Default lead time" setting (14 days).
- Added the "Forecast method" setting, with an optional weighted moving average. The simple moving average remains the default.
- `POST analysis-runs/` accepts `lead_time_days` and `forecast_method`.

This version includes a database migration: run `invoke migrate` after upgrading. The new fields are null for existing results.

## 0.2.0

- Fixed the plugin failing to load in InvenTree 1.7.7, as its models were imported before it was registered as an app.
- Added analysis runs, which report low stock and forecast stockouts, and API endpoints to start them and read the results.
- Added stockout notifications.
- Added the "Usage history" setting, and limits for the numeric settings.
- Changed `analysis-runs/` to require permission to view parts and stock.
- OAuth2 tokens now require suitable scopes.
- Runs are listed newest first, and `page_size` is supported.
- Added runs and results to the admin interface.
- Removed the maximum InvenTree version, so the plugin can be used with versions later than 1.7.7. These have not been tested.
- Corrected the plugin author and website.
- Added a "Known limitations" section to the README.
- The full test suite now runs in GitHub Actions, against InvenTree 1.7.7 and PostgreSQL.

## 0.1.0

- Initial plugin foundation.
