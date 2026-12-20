# Installation

Requires InvenTree 1.7.0 or later, with plugins enabled (`INVENTREE_PLUGINS_ENABLED=True`). 1.7.7 or later is recommended.

## Compatibility

| InvenTree | Status |
| --- | --- |
| 1.7.0 to 1.7.7 | Supported. Every test passed on each of these releases for version 0.8.0 |
| Later releases | Tested automatically each week: the oldest supported release, and the latest release of each minor version, are tested on every change and once a week |
| Before 1.7.0 | Not supported: stock usage is not recorded in the audit log, from which the forecasts are calculated |

1.7.7 is recommended as it also masks the values of plugin settings for which it has no definition, such as those of a plugin which is no longer installed. The API keys of the assistant were masked in every case that was tested with 1.7.0 to 1.7.6, including while the plugin was disabled.

1. Install the plugin into the InvenTree Python environment, with `pip install inventree-ai-inventory-assistant` or [from InvenTree](../README.md#install). To install a copy of this repository instead, use `pip install -e .`.
2. As an administrator, turn on **Enable app integration**, **Enable URL integration** and **Enable interface integration** in the InvenTree plugin settings. The last is for the web interface, and is not needed to use only the API.
3. Activate **AI Inventory Assistant** in the list of plugins.
4. Create the database tables with `invoke migrate`. The plugin must already be active, otherwise its migrations are skipped.
5. Install the files of the web interface with `invoke static`.
6. Restart the InvenTree server and the background worker.

`GET /plugin/ai-inventory-assistant/api/v1/status/` then returns the plugin version, and an **Inventory Assistant** tab is shown in the header of InvenTree. If the tab is there but its page does not load, repeat steps 5 and 6.

The web interface is included in the package ready to use, so Node.js is not needed. It is only needed to install a copy of this repository: [build the web interface](development.md#web-interface) first.

Forecasting is off by default: turn on **Forecasting enabled** in the plugin settings. It also needs the InvenTree audit log to be enabled, as that is where stock usage is recorded.

To start analysis runs automatically, see [scheduled analysis](../README.md#scheduled-analysis).

## Upgrading

Install the new version, then repeat steps 4 to 6. When upgrading from a version before 0.6.0, also turn on **Enable interface integration**.

## Removing old runs

Runs are kept until they are deleted, which can be done from the InvenTree admin interface. Scheduled runs are also kept. A user cannot be deleted while they have runs.
