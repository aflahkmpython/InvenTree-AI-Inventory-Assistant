# Architecture

| Module | Purpose |
| --- | --- |
| `plugin.py` | Plugin metadata, settings and URLs |
| `views.py`, `serializers.py`, `permissions.py` | API |
| `analysis.py` | Creates and executes runs, and sends notifications |
| `tasks.py` | Entry point for the background worker |
| `inventory_service.py` | All access to InvenTree parts, stock and usage. Read-only |
| `forecasting.py` | Forecast arithmetic. Does not depend on InvenTree or Django |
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

**Average daily usage** is usage divided by the number of days of history. For a part created during that period, it is divided by the age of the part instead, with a minimum of 7 days.

**Stockout risk** is set if projected demand over the horizon is at least the current stock. A part without any recorded usage is never at risk, but can still be low on stock.

Forecasts assume that usage continues at the same rate. They do not allow for trends, seasons, open orders or incoming deliveries. Usage is missing if the audit log is disabled (shown by `usage_recorded` in the run summary), or if old entries are deleted before the end of the history period.

## InvenTree constraints

- The URL patterns are provided by the `urlpatterns` property, and not by `setup_urls()`. InvenTree calls `setup_urls()` before the plugin is registered as a Django app, when its models cannot yet be imported.
- InvenTree re-creates the model classes when it reloads plugins, so they are accessed as `models.InventoryAnalysisRun`.
- Every model must be registered in `admin.py`, otherwise reloading fails.
