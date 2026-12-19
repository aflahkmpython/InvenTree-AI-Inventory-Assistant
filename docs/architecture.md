# Architecture

| Module | Purpose |
| --- | --- |
| `plugin.py` | Plugin metadata, settings and URLs |
| `views.py`, `serializers.py`, `permissions.py` | API |
| `analysis.py` | Creates and executes runs, and sends notifications |
| `tasks.py` | Entry point for the background worker |
| `inventory_service.py` | All access to InvenTree parts, stock, usage, purchasing and build data. Read-only |
| `forecasting.py` | Forecast and reorder arithmetic. Does not depend on InvenTree or Django |
| `models.py` | `InventoryAnalysisRun`, and an `InventoryAnalysisResult` for each part |

## Life of a run

1. `POST analysis-runs/` stores a run, with a copy of the settings that apply to it, and queues a task.
2. The worker changes the run from `pending` to `running`. This is atomic, so a run is never executed twice.
3. Results are written in the same transaction which marks the run `completed`. On an error nothing is written, and the run is marked `failed`.
4. If the worker is stopped part way through, InvenTree delivers the task again later, and the run is marked `failed`.

## How values are calculated

**Stock** is the quantity InvenTree considers to be in stock. The stock of a template part includes its variants, as it does in InvenTree. Stock allocated to orders is *not* deducted.

**Usage** is read from the InvenTree audit log. These events count as usage:

- stock removed manually, or consumed by a transfer order
- stock consumed by a build order, or installed into an assembly
- stock shipped against a sales order, or sent to a customer

Moves, splits, merges and stock counts do not. Returned stock is not deducted from usage.

**Average daily usage** is calculated over the days of history. For a part created during that period, the age of the part is used instead, with a minimum of 7 days. The "Forecast method" setting selects how usage is averaged over those *N* days:

- **Simple moving average** (default): total usage divided by *N*. Every day counts the same. It is steady, and best for parts with regular or occasional usage, but slow to respond if usage changes.
- **Weighted moving average**: each day's usage is multiplied by a weight, and the total is divided by the sum of the weights. The weight falls linearly from *N* for the most recent 24 hours to 1 for the oldest. It responds sooner if usage changes, but a single large withdrawal has more effect while it is recent.

For example, if a part was not used for 60 days, and then 3 per day for 30 days, the simple average over 90 days is 1 per day and the weighted average is 1.66 per day. Both methods give the same result if usage is constant.

**Stockout risk** is set if projected demand over the horizon is at least the current stock. A part without any recorded usage is never at risk, but can still be low on stock.

Forecasts assume that usage continues at the same rate. They do not allow for trends, seasons, open orders or incoming deliveries (although the reorder recommendations below do include incoming deliveries). Usage is missing if the audit log is disabled (shown by `usage_recorded` in the run summary), or if old entries are deleted before the end of the history period.

### Reorder recommendations

Recommendations are only advice: the plugin does not create purchase orders or build orders. Except for the incoming quantities and lead time, they require forecasting to be enabled.

**Recommended action** depends on the "purchaseable" and "assembly" options of the part:

| Purchaseable | Assembly | Action |
| --- | --- | --- |
| Yes | No | `purchase` |
| No | Yes | `build` |
| Yes | Yes | `purchase` if the part has a supplier part, otherwise `build` |
| No | No | None: the part is never marked as needing ordering or building |

It is null if the recommended quantity is 0.

**Incoming quantity** is the "on order" quantity shown by InvenTree: the outstanding quantity on purchase orders which are pending, placed or on hold, converted from packs to the units of the part. As with stock, a template part includes its variants, which the InvenTree figure does not.

**Incoming build quantity** is the "scheduled to build" quantity calculated by InvenTree: the quantity which is not yet completed on build orders which are pending, in production or on hold. Completed outputs are already in stock, so are not counted twice. It includes variants, and is null unless the part is one to build.

In the calculations below, **incoming** is the incoming quantity, plus the incoming build quantity if the part is one to build.

**Lead time** is the "Default lead time" setting for every part, as InvenTree 1.7.7 has no lead time field for supplier parts. It is also used for parts which are built.

**Recommended order quantity** is:

```
average daily usage × (lead time + forecast horizon) + minimum stock − current stock − incoming
```

It is never below 0. For a part to purchase, it is rounded up to a multiple of the pack quantity × order multiple of its default (primary) supplier part. If there is none, or the part is built, it is rounded up to a whole number. InvenTree has no separate minimum order quantity. Minimum stock is the part's own minimum, or the "Minimum stock threshold" setting if it has none.

**Order-by date** is the latest date to order so that stock does not fall below the minimum:

```
today + (current stock + incoming − minimum stock) ÷ average daily usage − lead time
```

The number of days is rounded down. If stock is already below the minimum then it counts as 0 days, so the date is the lead time before today. It is null if the part has no usage.

**Needs ordering** (for parts to purchase) and **needs building** (for parts to build) are set if the recommended quantity is above 0, and the order-by date is today or earlier. A part without usage is also due if its stock, including incoming stock, is below the minimum.

Incoming stock is assumed to arrive in time: expected delivery dates are not considered. Open build orders for a part to purchase are not counted. If a build order is fulfilled externally, by a purchase order for the same part to build, then both are counted. A template and its variants each have a recommendation for the same demand, so order for one or the other, and not both.

## InvenTree constraints

- The URL patterns are provided by the `urlpatterns` property, and not by `setup_urls()`. InvenTree calls `setup_urls()` before the plugin is registered as a Django app, when its models cannot yet be imported.
- InvenTree re-creates the model classes when it reloads plugins, so they are accessed as `models.InventoryAnalysisRun`.
- Every model must be registered in `admin.py`, otherwise reloading fails.
