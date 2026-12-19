# InvenTree AI Inventory Assistant

A plugin for InvenTree (1.7.7 or later) which reports low stock, forecasts which parts are going to run out, and recommends what to order.

An *analysis run* takes a snapshot of every active, non-virtual part:

- **Low stock:** stock is below the part's minimum, or below a default minimum if the part has none.
- **Stockout forecast** (optional): average daily usage is calculated from recorded stock usage, and projected over the forecast horizon.
- **Reorder recommendation** (with the forecast): how much of each part to purchase or build, and by when, allowing for lead time, open purchase orders and open build orders.

Forecasts are a moving average. No machine learning model or external service is used, and no data leaves your InvenTree server. The plugin never modifies stock or parts, and never creates or modifies purchase orders or build orders.

## Getting started

See [installation](docs/installation.md). Then, using an InvenTree API token:

```sh
API=https://inventree.example.com/plugin/ai-inventory-assistant/api/v1

curl -X POST -H "Authorization: Token $TOKEN" $API/analysis-runs/
curl -H "Authorization: Token $TOKEN" "$API/analysis-runs/1/results/?needs_ordering=true"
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
| `GET analysis-runs/<id>/results/` | Result for each part: those which need ordering first, then those which need building, then the soonest stockout. Filter with `needs_ordering`, `recommended_action` (`purchase` or `build`), `low_stock` and `stockout_risk` |

Lists accept `page` and `page_size` (up to 100). The `analysis-runs` endpoints require permission to view both parts and stock.

`POST` accepts optional `horizon_days`, `history_days`, `forecast_method`, `lead_time_days` and `minimum_stock_threshold` values, which replace the settings for that run. The run is executed by the InvenTree background worker, so poll it until its status is `completed` or `failed`. If no worker is running, it is executed before the response is returned.

### Reorder recommendations

Each result includes:

| Field | Description |
| --- | --- |
| `incoming_quantity` | Quantity still to be received on open purchase orders, including pending orders and those on hold |
| `incoming_build_quantity` | For parts to build, the quantity still to be completed on open build orders, including pending orders and those on hold. Null for other parts |
| `lead_time_days` | Lead time used for the part |
| `recommended_action` | `purchase` or `build`, and null if nothing is needed. It may be set before the part is due |
| `recommended_order_quantity` | Quantity to purchase or build, in the units of the part (not packs). 0 if nothing is needed |
| `order_by_date` | Latest date to order, or to start building, so that stock stays above the minimum. In the past if it is already too late, and null if the part has no usage |
| `needs_ordering` | True if the part should be purchased now |
| `needs_building` | True if the part should be built now |

All except the first three are null if forecasting is off. See [how they are calculated](docs/architecture.md#reorder-recommendations).

## Settings

| Setting | Default | Description |
| --- | --- | --- |
| Forecasting enabled | Off | Forecast demand. If off, only low stock and incoming quantities are reported |
| Forecast horizon | 30 days | How far ahead to forecast |
| Usage history | 90 days | Period over which usage is averaged |
| Forecast method | Simple moving average | How usage is averaged. The weighted moving average gives recent usage more weight |
| Default lead time | 14 days | Time between ordering a part and receiving it |
| Minimum stock threshold | 10 | Minimum for parts which do not specify their own. 0 disables it |
| Stockout alerts enabled | On | Notify the user who started a run if parts are forecast to run out |
| Automatic purchasing | Off | Not implemented, and has no effect |
| Debug logging | Off | Log a summary of each run, at the INFO level |

## Known limitations

- Forecasts use a moving average, and do not account for trends or seasons.
- The stockout forecast (`stockout_risk` and `days_until_stockout`) does not include incoming purchase orders or build orders. The reorder recommendations do, and assume that they arrive in time.
- InvenTree 1.7.7 does not record supplier lead times, so the same lead time is used for every part.
- The default lead time is also used as the build time.
- Open build orders are only counted for parts to build. They do not reduce the recommendation for a part to purchase.
- OAuth2 token access is untested.
- Automatic purchasing is not implemented.

## Documentation

- [Installation](docs/installation.md)
- [Architecture, and how forecasts are calculated](docs/architecture.md)
- [Development](docs/development.md)
