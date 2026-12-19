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
- Removed the maximum InvenTree version, so the plugin can be used with versions later than 1.7.7. These have not been tested.
- Corrected the plugin author and website.
- Added a "Known limitations" section to the README.
- The full test suite now runs in GitHub Actions, against InvenTree 1.7.7 and PostgreSQL.

## 0.1.0

- Initial plugin foundation.
