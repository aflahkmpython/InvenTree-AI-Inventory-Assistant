# InvenTree AI Inventory Assistant

A plugin for InvenTree (1.7.7 or later) which reports low stock, and forecasts which parts are going to run out.

An *analysis run* takes a snapshot of every active, non-virtual part:

- **Low stock:** stock is below the part's minimum, or below a default minimum if the part has none.
- **Stockout forecast** (optional): average daily usage is calculated from recorded stock usage, and projected over the forecast horizon.

Forecasts are a moving average. No machine learning model or external service is used, and no data leaves your InvenTree server. The plugin never modifies stock, parts or orders.

## Getting started

See [installation](docs/installation.md). Then, using an InvenTree API token:

```sh
API=https://inventree.example.com/plugin/ai-inventory-assistant/api/v1

curl -X POST -H "Authorization: Token $TOKEN" $API/analysis-runs/
curl -H "Authorization: Token $TOKEN" "$API/analysis-runs/1/results/?stockout_risk=true"
```

## API

All paths are relative to `/plugin/ai-inventory-assistant/api/v1/`. Authenticate with a session or a token: InvenTree does not accept basic authentication for plugin URLs.

| Request | Description |
| --- | --- |
| `GET status/` | Plugin version and state |
| `GET config/` | Current analysis settings |
| `GET analysis-runs/` | Your runs, newest first. Staff see the runs of all users |
| `POST analysis-runs/` | Start a run |
| `GET analysis-runs/<id>/` | Status and summary of a run |
| `GET analysis-runs/<id>/results/` | Result for each part, soonest stockout first. Filter with `low_stock` and `stockout_risk` |

Lists accept `page` and `page_size` (up to 100). The `analysis-runs` endpoints require permission to view both parts and stock.

`POST` accepts optional `horizon_days`, `history_days` and `minimum_stock_threshold` values, which replace the settings for that run. The run is executed by the InvenTree background worker, so poll it until its status is `completed` or `failed`. If no worker is running, it is executed before the response is returned.

## Settings

| Setting | Default | Description |
| --- | --- | --- |
| Forecasting enabled | Off | Forecast demand. If off, only low stock is reported |
| Forecast horizon | 30 days | How far ahead to forecast |
| Usage history | 90 days | Period over which usage is averaged |
| Minimum stock threshold | 10 | Minimum for parts which do not specify their own. 0 disables it |
| Stockout alerts enabled | On | Notify the user who started a run if parts are forecast to run out |
| Automatic purchasing | Off | Not implemented, and has no effect |
| Debug logging | Off | Log a summary of each run, at the INFO level |

## Known limitations

- Forecasts use a simple moving average. They do not account for trends, seasons or incoming orders.
- OAuth2 token access is untested.
- Automatic purchasing is not implemented.

## Documentation

- [Installation](docs/installation.md)
- [Architecture, and how forecasts are calculated](docs/architecture.md)
- [Development](docs/development.md)
