# InvenTree AI Inventory Assistant

A plugin for InvenTree (1.7.0 or later) which reports low stock, forecasts which parts are going to run out, and recommends what to order.

An *analysis run* takes a snapshot of every active, non-virtual part:

- **Low stock:** stock is below the part's minimum, or below a default minimum if the part has none.
- **Stockout forecast** (optional): average daily usage is calculated from recorded stock usage, and projected over the forecast horizon.
- **Reorder recommendation** (with the forecast): how much of each part to purchase or build, and by when, allowing for lead time, open purchase orders and open build orders.
- **Supplier suggestion**: which supplier to purchase each part from, and what it is expected to cost.
- **Purchasing report**: the parts to order now, grouped by supplier with totals, as JSON or CSV. Analysis can be scheduled, and a group notified when parts need ordering.
- **Assistant** (optional, off by default): answers questions such as "What should I order this week?" from these results, with OpenAI, Anthropic or your own Ollama server.

The results are shown in the InvenTree web interface: on the dashboard, on a page of their own, and on the page of each part. Everything is also available through an API.

![The AI Inventory Assistant page, with a table of results](https://raw.githubusercontent.com/aflahkmpython/InvenTree-AI-Inventory-Assistant/main/docs/images/page.png)

Forecasts are a moving average, and do not use a machine learning model. No data leaves your InvenTree server, unless you turn on the [assistant](#assistant) with an external provider. The plugin never modifies stock or parts, and never creates or modifies purchase orders or build orders.

## Install

Either install the package into the InvenTree Python environment:

```sh
pip install inventree-ai-inventory-assistant
```

Or install it from InvenTree, as a superuser:

1. Open **Admin Center** → **Plugins**, and select **Install Plugin**.
2. Enter `inventree-ai-inventory-assistant` as the **Package Name**. Leave the other fields blank to install the latest version.
3. Confirm the installation, and submit.

The plugin must then be activated and its database tables created: follow the [installation guide](https://github.com/aflahkmpython/InvenTree-AI-Inventory-Assistant/blob/main/docs/installation.md) from step 2.

## Getting started

1. Turn on **Forecasting enabled** in the settings of the plugin.
2. On the InvenTree dashboard, open the menu at the top right, select **Add Widget**, and add **Inventory Assistant**.
3. Select **Run analysis now**. The analysis runs in the background worker, and the counts are updated when it finishes.

## Web interface

**Dashboard item.** The date and status of the latest run, and how many parts need ordering, need building, or are at risk of running out. Select a count to see those parts. InvenTree first shows a newly added item very small: reload the dashboard to give it its normal size.

<img src="https://raw.githubusercontent.com/aflahkmpython/InvenTree-AI-Inventory-Assistant/main/docs/images/dashboard.png" alt="The Inventory Assistant dashboard item" width="480">

**Inventory Assistant page**, opened from the tab in the header. The results table can be searched, sorted, and filtered by parts which need ordering or building, stockout risk, and supplier. Select a row to see a chart of forecast stock for that part. The **Purchasing report** tab lists the parts to order from each supplier, with totals, and can be downloaded as CSV.

![The purchasing report, grouped by supplier](https://raw.githubusercontent.com/aflahkmpython/InvenTree-AI-Inventory-Assistant/main/docs/images/report.png)

**Stock Forecast panel**, on the page of each part: its latest forecast, recommendation and suggested supplier.

![The Stock Forecast panel on the page of a part](https://raw.githubusercontent.com/aflahkmpython/InvenTree-AI-Inventory-Assistant/main/docs/images/part.png)

**Assistant**, a tab of the page, if it has been [turned on](#assistant).

What is shown depends on the permissions of the user:

| Permission to view | Shown |
| --- | --- |
| Parts and stock | Everything except suppliers, prices and the purchasing report |
| Parts, stock and purchase orders | Everything |
| Otherwise | Nothing |

## Assistant

The assistant answers questions about the latest analysis. It is off by default.

![A conversation with the assistant, with the data which was used for the first answer](https://raw.githubusercontent.com/aflahkmpython/InvenTree-AI-Inventory-Assistant/main/docs/images/assistant.png)

This conversation used Ollama with the `llama3.2:3b` model. Examples of questions:

- What should I order this week?
- Which parts will run out first?
- When will the ESP32 run out?
- How much will the parts from Bolt & Co cost?
- What did the latest analysis find?

### Setup

In the settings of the plugin, choose the **Assistant provider**, complete the steps below for that provider, and then turn on **Assistant enabled**. An analysis must have been completed, with forecasting on for most questions. The **Assistant** tab then appears on the Inventory Assistant page.

| Provider | Steps | Default model |
| --- | --- | --- |
| Ollama | Install [Ollama](https://ollama.com) and run `ollama pull llama3.2:3b`. Enter the **Ollama address** as seen from the InvenTree server: if InvenTree runs in Docker and Ollama on the same computer, this is usually `http://host.docker.internal:11434` | `llama3.2:3b` |
| OpenAI | Enter the **OpenAI API key** | `gpt-6-luna` |
| Anthropic | Enter the **Anthropic API key** | `claude-haiku-5-5` |

The default models are small and inexpensive. To use another model, such as a larger one for better answers, enter its name as the **Assistant model**. It must support tools (function calling). Clear this setting if you change the provider.

### Privacy

- **OpenAI and Anthropic receive inventory data**: each question, the earlier messages of the conversation, and the data needed for the answer, such as part names, stock, forecasts, suppliers and prices. The assistant shows a notice above the conversation. Their terms apply to this data, and they charge for each question.
- With Ollama, this data is only sent to the Ollama server you entered.
- The name and email address of the user are not sent.
- Questions and answers are not stored or logged by the plugin. The conversation is only kept in the browser, until the tab is reloaded. Only the number of questions and tokens per user and day is stored, and can be seen in the admin interface.
- API keys are never sent to the browser, and never logged. InvenTree stores them as plain text in its database, as it does for all settings, so they are included in database backups. Use a key which is only for InvenTree, with a spending limit.

### What it can do

- **It can only read.** There is no tool which creates or changes anything, and database queries which would write are blocked while a tool runs.
- **Its answers are based on the data of this plugin.** Each answer lists the data which was used: open it to see exactly what the model received. If there is no data, the assistant says so.
- **Numbers are checked.** If an answer contains a number which is not in the data, or which belongs to another part than the one named on the same line, it is corrected or withheld. This does not find every mistake, for example if the wrong number of the right part is used, or if a statement has no numbers. Check the data before you order.
- **Incomplete lists are marked.** If an answer does not name all of the parts which were found, this is shown next to the data.
- **It respects permissions.** It requires permission to view parts and stock. Suppliers, prices and the purchasing report are only available to users who may view purchase orders.

Small models make more mistakes than large ones, such as leaving parts out of a list. `llama3.2:3b` answered the example questions in 2 to 10 seconds once loaded, on a computer with an Apple M2 processor.

## Using the API

With an InvenTree API token:

```sh
API=https://inventree.example.com/plugin/ai-inventory-assistant/api/v1

curl -X POST -H "Authorization: Token $TOKEN" $API/analysis-runs/
curl -H "Authorization: Token $TOKEN" "$API/analysis-runs/1/results/?needs_ordering=true"
```

## API

All paths are relative to `/plugin/ai-inventory-assistant/api/v1/`. Authenticate as for the API of InvenTree: with a session, an API token (`Authorization: Token ...`), basic authentication, or an OAuth2 token (`Authorization: Bearer ...`).

An OAuth2 token needs these scopes, and is still limited by the permissions of its user:

| Requests | Scopes |
| --- | --- |
| `status/`, `config/` | `g:read` |
| `analysis-runs/`, `parts/`, `assistant/`, including `POST analysis-runs/` and `POST assistant/chat/` | `r:view:part` and `r:view:stock` |
| `purchasing-report/` | `r:view:part`, `r:view:stock` and `r:view:purchase_order` |

Without `r:view:purchase_order`, supplier fields are null and the `supplier` filter is refused, as for a user who may not view purchase orders. Starting a run and asking the assistant only need view scopes, as neither changes any data in InvenTree.

| Request | Description |
| --- | --- |
| `GET status/` | Plugin version and state, and whether you can view supplier data |
| `GET config/` | Current analysis settings |
| `GET analysis-runs/` | Your runs and all scheduled runs, newest first. Staff see the runs of all users. Filter with `status` |
| `POST analysis-runs/` | Start a run |
| `GET analysis-runs/<id>/` | Status and summary of a run |
| `GET analysis-runs/<id>/results/` | Result for each part: those which need ordering first, then those which need building, then the soonest stockout. Filter with `needs_ordering`, `needs_building`, `recommended_action` (`purchase` or `build`), `supplier` (the ID of the suggested supplier), `low_stock` and `stockout_risk`. Use `search` to find a part by name or IPN, and `ordering` to sort by `part_name`, `in_stock`, `minimum_stock`, `average_daily_usage`, `days_until_stockout`, `recommended_order_quantity` or `order_by_date`, with a `-` before it for descending order |
| `GET analysis-runs/<id>/purchasing-report/` | [Purchasing report](#purchasing-report) of a run. Add `?format=csv` to download it as CSV |
| `GET parts/<part id>/latest-result/` | The most recent `result` for a part, and the `run` it is from. Both are null if the part has not been analysed |
| `GET assistant/` | Whether the [assistant](#assistant) is `enabled` and `ready`, its `provider`, whether it is `external`, and your `messages_remaining` for today |
| `POST assistant/chat/` | [Ask the assistant](#asking-the-assistant) |

Lists accept `page` and `page_size` (up to 100), or `limit` (up to 500) and `offset`. The `analysis-runs`, `parts` and `assistant` endpoints require permission to view both parts and stock.

`POST` accepts optional `horizon_days`, `history_days`, `forecast_method`, `lead_time_days` and `minimum_stock_threshold` values, which replace the settings for that run. The run is executed by the InvenTree background worker, so poll it until its status is `completed` or `failed`. If no worker is running, it is executed before the response is returned. A user can have one run in progress at a time: another is refused with status 409 until it has finished, or for 5 minutes if it does not finish.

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

All except the first three are null if forecasting is off. See [how they are calculated](https://github.com/aflahkmpython/InvenTree-AI-Inventory-Assistant/blob/main/docs/architecture.md#reorder-recommendations).

### Supplier suggestions

Each part with a `recommended_action` of `purchase` also includes the supplier with the lowest total cost. Inactive suppliers and supplier parts are ignored.

| Field | Description |
| --- | --- |
| `suggested_supplier_id`, `suggested_supplier_name` | The supplier to purchase from |
| `suggested_supplier_part_sku` | SKU of the supplier part |
| `price_source` | `price_break`, `last_purchase` (no supplier has price breaks), `default_supplier` (no price is known), or null if there is no suggestion |
| `unit_price` | Price for one unit of the part (not a pack) |
| `total_price` | Price of `recommended_order_quantity`, including the base cost of the supplier part |
| `currency` | The InvenTree default currency, or the currency of the supplier if the price could not be converted |
| `currency_conversion_failed` | True if the price of any supplier could not be converted. The suggestion may then not be the cheapest |

These fields are null, and the `supplier` filter is refused, for users who do not have permission to view purchase orders. See [how the supplier is chosen](https://github.com/aflahkmpython/InvenTree-AI-Inventory-Assistant/blob/main/docs/architecture.md#supplier-suggestions).

### Purchasing report

The report lists the parts which should be purchased now (`recommended_action` is `purchase` and `needs_ordering` is true), grouped by suggested supplier. Parts without a suggested supplier are in a last group, named "No supplier".

```json
{
  "run_id": 12,
  "run_date": "2026-12-20",
  "currency": "USD",
  "suppliers": [
    {
      "supplier_id": 7,
      "supplier_name": "Acme Components",
      "lines": [
        {
          "part_id": 31,
          "part_name": "Resistor 10k",
          "part_ipn": "R-10K",
          "supplier_part_sku": "AC-R10K",
          "quantity": "500.000000",
          "units": "",
          "unit_price": "0.020000",
          "line_total": "10.000000",
          "currency": "USD",
          "price_source": "price_break",
          "order_by_date": "2026-12-18",
          "currency_conversion_failed": false
        }
      ],
      "subtotal": {"total": "10.000000", "lines_not_in_total": 0, "currency_conversion_failed": false}
    },
    {
      "supplier_id": null,
      "supplier_name": "No supplier",
      "lines": [
        {
          "part_id": 45,
          "part_name": "Enclosure",
          "part_ipn": "ENC-1",
          "supplier_part_sku": null,
          "quantity": "20.000000",
          "units": "",
          "unit_price": null,
          "line_total": null,
          "currency": null,
          "price_source": null,
          "order_by_date": "2026-12-20",
          "currency_conversion_failed": null
        }
      ],
      "subtotal": {"total": null, "lines_not_in_total": 1, "currency_conversion_failed": false}
    }
  ],
  "grand_total": {"total": "10.000000", "lines_not_in_total": 1, "currency_conversion_failed": false}
}
```

Totals are in the InvenTree default currency. A total is incomplete if `lines_not_in_total` is above 0: those lines have no known price, or a price which cannot be converted. `currency_conversion_failed` is true if the price of any supplier could not be converted.

With `?format=csv` the same report is downloaded as, for example, `purchasing-report-run-12-2026-12-20.csv`. It has one row for each line, and no totals:

```csv
supplier_id,supplier_name,supplier_part_sku,part_id,part_name,part_ipn,quantity,units,unit_price,line_total,currency,price_source,order_by_date,currency_conversion_failed
7,Acme Components,AC-R10K,31,Resistor 10k,R-10K,500,,0.02,10,USD,price_break,2026-12-18,False
,No supplier,,45,Enclosure,ENC-1,20,,,,,,2026-12-20,
```

The report requires permission to view parts, stock and purchase orders. It is refused with status 409 if the run is not complete, or if forecasting was off.

### Asking the assistant

Send the conversation, which is not stored by the server. The last message is the question, and up to 20 messages are accepted:

```sh
curl -X POST -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "What should I order this week?"}]}' $API/assistant/chat/
```

| Field of the response | Description |
| --- | --- |
| `answer` | The answer, as plain text |
| `withheld` | True if the answer is not shown, as its numbers did not match the data |
| `sources` | Each tool which was used: its `tool` name, `label`, `arguments`, either the `data` or the `error` which the model received, and `parts_named`, the number of parts in the data which are named in the answer. Empty if no inventory data was used |
| `provider`, `messages_remaining` | The provider, and your remaining questions for today |

Errors have a `detail` with the reason. The status is 409 if the assistant is off or not set up, 429 if you have reached the daily limit, 502 if the provider failed or the token limit was reached, and 504 after the timeout.

### Scheduled analysis

To start an analysis automatically:

1. As an administrator, turn on **Enable schedule integration** in the InvenTree plugin settings. The background worker must be running.
2. Turn on **Forecasting enabled** and **Scheduled analysis** in the settings of this plugin.
3. Choose the **Schedule frequency**, and the **Notify group**.

If any parts need ordering, each member of the group is sent a notification with a link to the purchasing report. Members who do not have permission to view the report are not notified. Scheduled runs do not belong to a user, so can be seen by everyone who may view parts and stock.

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
| Scheduled analysis | Off | Start an analysis automatically. See [scheduled analysis](#scheduled-analysis) |
| Schedule frequency | Daily | Daily or weekly |
| Notify group | None | Group to notify if parts need ordering after a scheduled analysis |
| Assistant enabled | Off | Turn on the [assistant](#assistant). Please read [privacy](#privacy) first |
| Assistant provider | Ollama | Ollama, OpenAI or Anthropic |
| Assistant model | | Name of the model. Empty for the default of the provider |
| OpenAI API key, Anthropic API key | | Only the key of the chosen provider is used |
| Ollama address | `http://localhost:11434` | Address of the Ollama server, as seen from the InvenTree server |
| Assistant daily limit | 50 | Questions per user per day |
| Assistant maximum tokens | 4000 | Tokens generated per answer, including the reasoning of the model |
| Assistant timeout | 60 seconds | Maximum time for an answer. Must be less than the timeout of the InvenTree web server (`INVENTREE_GUNICORN_TIMEOUT`, 90 seconds by default), and of any proxy in front of it |
| Automatic purchasing | Off | Not implemented, and has no effect |
| Debug logging | Off | Log a summary of each run, and the number of tokens of each question, at the INFO level |

## Known limitations

- Forecasts use a moving average, and do not account for trends or seasons.
- The stockout forecast (`stockout_risk` and `days_until_stockout`) does not include incoming purchase orders or build orders. The reorder recommendations do, and assume that they arrive in time.
- InvenTree 1.7 does not record supplier lead times, so the same lead time is used for every part.
- Supplier suggestions compare prices only, and not stock availability or delivery time. They do not suggest ordering more to reach a cheaper price break.
- The default lead time is also used as the build time.
- Open build orders are only counted for parts to build. They do not reduce the recommendation for a part to purchase.
- The assistant only knows the results of this plugin, and shows the model at most 20 parts for each tool. It cannot answer questions about, for example, orders or stock locations.
- A web server process is occupied while the assistant answers. With few processes, several simultaneous questions can make InvenTree slow.
- The assistant has been tried with Ollama. The connections to OpenAI and Anthropic follow their documentation and are covered by tests, but have not been tried with a real account.
- The web interface is in English only.
- Automatic purchasing is not implemented.

## Documentation

- [Installation](https://github.com/aflahkmpython/InvenTree-AI-Inventory-Assistant/blob/main/docs/installation.md)
- [Architecture, and how forecasts are calculated](https://github.com/aflahkmpython/InvenTree-AI-Inventory-Assistant/blob/main/docs/architecture.md)
- [Development](https://github.com/aflahkmpython/InvenTree-AI-Inventory-Assistant/blob/main/docs/development.md)
