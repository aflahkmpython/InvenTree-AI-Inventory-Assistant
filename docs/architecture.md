# Architecture

| Module | Purpose |
| --- | --- |
| `plugin.py` | Plugin metadata, settings, URLs, and what is added to the web interface |
| `views.py`, `serializers.py`, `permissions.py` | API |
| `analysis.py` | Creates and executes runs, and sends notifications |
| `tasks.py` | Entry points for the background worker |
| `inventory_service.py` | All access to InvenTree parts, stock, usage, purchasing and build data. Read-only |
| `forecasting.py` | Forecast and reorder arithmetic. Does not depend on InvenTree or Django |
| `suppliers.py` | Choice of supplier. Does not depend on InvenTree or Django |
| `reports.py` | Grouping and totals of purchasing reports. Does not depend on InvenTree or Django |
| `queries.py` | Queries for stored results, shared by the API and the assistant |
| `assistant.py` | Answers a question: limits, instructions for the model, and the loop in which it calls tools |
| `assistant_tools.py` | The tools which the assistant can call. Read-only |
| `assistant_settings.py` | Settings of the assistant |
| `providers.py` | Requests to OpenAI, Anthropic and Ollama. Does not depend on InvenTree or Django |
| `grounding.py` | Checks the numbers in an answer. Does not depend on InvenTree or Django |
| `renderers.py` | CSV output of purchasing reports |
| `models.py` | `InventoryAnalysisRun`, an `InventoryAnalysisResult` for each part, and `AssistantUsage` for each user and day |
| `frontend/` | Source of the web interface |
| `static/` | The built web interface. Not stored in git |

## Life of a run

1. `POST analysis-runs/` stores a run, with a copy of the settings that apply to it, and queues a task.
2. The worker changes the run from `pending` to `running`. This is atomic, so a run is never executed twice.
3. Results are written in the same transaction which marks the run `completed`. On an error nothing is written, and the run is marked `failed`.
4. If the worker is stopped part way through, InvenTree delivers the task again later, and the run is marked `failed`.

## Scheduled runs

The plugin registers one task with InvenTree's `ScheduleMixin`, which is always called daily. The task reads the settings, and starts a run if scheduled runs are enabled and one is due. The settings are not used to register the task, as InvenTree only updates the tasks of a plugin when plugins are reloaded, and not when a setting is changed.

A run is due if the last scheduled run was started at least 1 day (daily) or 7 days (weekly) earlier, by date. Failed runs are not counted, so are repeated the next day.

Scheduled runs have no user (`created_by` is null). They analyse all stock, and are visible to every user who may view parts and stock. When one completes with parts that need ordering, the members of the chosen group are notified. Members who are inactive, or who may not open the purchasing report, are skipped.

## Web interface

The plugin uses InvenTree's `UserInterfaceMixin` to add a dashboard item, a page, a tab in the header which opens it, and a panel for parts. Each is a JavaScript module with a function which InvenTree calls:

| Module | Function | Shown |
| --- | --- | --- |
| `Dashboard.tsx` | `renderDashboardItem` | Dashboard item |
| `Page.tsx` | `renderPage` | Page, at `/web/plugin/ai-inventory-assistant/analysis` |
| `Panel.tsx` | `renderPanel` | Panel on the page of a part |

They use the API of the plugin, with the session of the user. React and Mantine are provided by InvenTree, and not included in the modules, so the theme and dark mode of InvenTree apply. The table is InvenTree's own.

**Permissions** are checked on the server. `get_ui_features` returns nothing to users who may not view parts and stock. Supplier data is withheld by the API, and `can_view_suppliers` from `status/` is only used to leave out the empty columns and the purchasing report.

**Progress.** While a run is pending or running, its status is requested every 2 seconds. A run has no percentage, as its results are stored all at once when it completes. After 5 minutes the user is told to check the background worker, and can start another run.

**Forecast chart.** The line is the current stock less the average daily usage for each day of the horizon. As with `stockout_risk`, it does not include incoming stock.

## Assistant

1. `POST assistant/chat/` receives the conversation, as it is not stored on the server. The settings are checked, and the question is counted towards the daily limit of the user. This is a single query, so simultaneous questions cannot exceed the limit. A question is not counted if the provider could not be reached or refused the request.
2. The model receives instructions, the conversation, and the definitions of the tools.
3. It replies with tool calls. Each is run as the user who asked, and the output is returned to the model. This is repeated up to 6 times, with at most 5 tools at once.
4. The numbers in the answer are checked. If any are not supported, the model is asked once to correct the answer, which is otherwise withheld.

| Tool | Data |
| --- | --- |
| `get_latest_run` | Date, settings and summary of the latest completed run |
| `get_parts_to_order`, `get_parts_to_build` | Parts which are due within a number of days |
| `get_stockout_forecast` | Parts which are forecast to run out, soonest first |
| `get_low_stock_parts` | Parts below their minimum stock |
| `get_part_forecast` | Latest result for a part, by name, IPN or ID |
| `search_parts` | Parts by name or IPN |
| `get_purchasing_report` | Purchasing report, optionally for one supplier |

**Read-only.** The tools contain only queries. As a second barrier, each runs in a transaction in which every database statement other than `SELECT` raises an error. The plugin itself only writes the usage of the user.

**Permissions.** The tools use the same queries as the API, so include the runs which the user may view. Without permission to view purchase orders, supplier fields are left out and the purchasing report is not offered to the model.

**Missing data.** A tool without data returns an error which says why, for example that no analysis was completed or that forecasting was off, and not an empty list.

**Checking numbers.** The numbers and dates in an answer must occur in the output of a tool, or in the conversation, and may be rounded. If a line names a part, its numbers must be from the data of that part, or from data which is not about a part, such as the date of the run. Counts and totals are therefore calculated by the tools and not by the model.

**Incomplete lists.** The parts which are named in the answer are counted for each tool, so that the web interface can show if some were left out.

**Conversation.** The web interface keeps it in the query cache of InvenTree, which is in the memory of the browser, separately for each user. InvenTree discards the components of a page when another is opened, so they cannot hold it. It is gone when the browser tab is reloaded.

**Limits.** The maximum number of tokens applies to the whole answer, with all of its requests, as does the timeout. The web interface waits 10 seconds longer than the timeout, instead of its usual 5 seconds.

**Providers** are called with `requests`, which InvenTree includes, so that the plugin does not add a package for each of them to the InvenTree environment. Redirects are not followed, and the content of error responses is not shown or logged, as it can include part of the API key. OpenAI is asked not to store the conversation.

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

It is never below 0. For a part to purchase, it is rounded up to a multiple of the pack quantity × order multiple of the [suggested supplier part](#supplier-suggestions). If there is none, or the part is built, it is rounded up to a whole number. InvenTree has no separate minimum order quantity. Minimum stock is the part's own minimum, or the "Minimum stock threshold" setting if it has none.

**Order-by date** is the latest date to order so that stock does not fall below the minimum:

```
today + (current stock + incoming − minimum stock) ÷ average daily usage − lead time
```

The number of days is rounded down. If stock is already below the minimum then it counts as 0 days, so the date is the lead time before today. It is null if the part has no usage.

**Needs ordering** (for parts to purchase) and **needs building** (for parts to build) are set if the recommended quantity is above 0, and the order-by date is today or earlier. A part without usage is also due if its stock, including incoming stock, is below the minimum.

Incoming stock is assumed to arrive in time: expected delivery dates are not considered. Open build orders for a part to purchase are not counted. If a build order is fulfilled externally, by a purchase order for the same part to build, then both are counted. A template and its variants each have a recommendation for the same demand, so order for one or the other, and not both.

### Supplier suggestions

A supplier is suggested for each part with a recommended action of `purchase`. Only the supplier parts of the part itself are considered, and not those of its variants. They are ignored if either the supplier part or the supplier is inactive.

**Price source.** The first of these which applies to at least one supplier part is used:

1. `price_break`: the price breaks of the supplier parts. Supplier parts without any are not considered.
2. `last_purchase`: the price on the most recently completed purchase order, for each supplier part.
3. `default_supplier`: the default (primary) supplier part, without a price. If that is inactive, there is no suggestion.

**Total price.** For each supplier part, the quantity required is rounded up to whole packs and to the order multiple. InvenTree prices, and the quantities of price breaks, are per pack:

```
packs × price per pack + base cost
```

The price is that of the largest price break reached by the number of packs, or the smallest price break if none are reached. This is the same calculation as InvenTree uses for purchase orders. The supplier part with the lowest total price is suggested. If several are equal, the default supplier is preferred, and then the oldest supplier part.

For example, 20 of a part are required. One supplier sells packs of 100 for 100.00, and another sells single parts for 1.50. The first has the lower unit price, but the second is suggested, as 30.00 is less than 100.00.

**Unit price** is the price per pack divided by the pack quantity. It does not include the base cost.

**Currencies.** Prices are converted to the InvenTree default currency, with the exchange rates in InvenTree. If there is no exchange rate for at least one of the prices then `currency_conversion_failed` is set, and:

- if other prices can be converted, the cheapest of those is suggested
- otherwise, if all prices have the same currency, they are compared in that currency
- otherwise they cannot be compared, so the default supplier is preferred

In the last two cases the price is shown in the currency of the supplier.

**Permissions.** InvenTree requires the purchase order role to view supplier prices. Suggestions are stored with every run, but are only shown to users who have that role. This is checked for each request, as staff can see the runs of other users.

### Purchasing reports

A report is created from the stored results each time it is requested, and is not stored. It includes results with a recommended action of `purchase` which need ordering. Lines are in order of order-by date, and suppliers in order of name.

**Totals** are in the InvenTree default currency at the time of the request. Line totals which were stored in another currency are converted with the current exchange rates, so a total may become complete once an exchange rate is added. Lines without a price, or which still cannot be converted, are left out of the total and counted in `lines_not_in_total`. The total is null if this applies to every line.

`currency_conversion_failed` is set on a total if a line could not be converted, or if the price of another supplier could not be converted during the analysis. In the second case the total is complete, but a cheaper supplier may exist.

In CSV output, text which a spreadsheet would treat as a formula is prefixed with a quote, as in InvenTree's own exports.

## InvenTree constraints

- The URL patterns are provided by the `urlpatterns` property, and not by `setup_urls()`. InvenTree calls `setup_urls()` before the plugin is registered as a Django app, when its models cannot yet be imported.
- InvenTree does not pass the query string of the page to tables in plugins. The page reads it itself, so that the counts on the dashboard can link to filtered results.
- InvenTree re-creates the model classes when it reloads plugins, so they are accessed as `models.InventoryAnalysisRun`.
- Every model must be registered in `admin.py`, otherwise reloading fails.
