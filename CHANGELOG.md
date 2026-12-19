# Changelog

## 0.2.0

- Fixed the plugin failing to load in InvenTree 1.7.7, as its models were imported before it was registered as an app.
- Added analysis runs, which report low stock and forecast stockouts, and API endpoints to start them and read the results.
- Added stockout notifications.
- Added the "Usage history" setting, and limits for the numeric settings.
- Changed `analysis-runs/` to require permission to view parts and stock.
- OAuth2 tokens now require suitable scopes.
- Runs are listed newest first, and `page_size` is supported.
- Added runs and results to the admin interface.

## 0.1.0

- Initial plugin foundation.
