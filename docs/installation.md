# Installation

Requires InvenTree 1.7.7 or later, with plugins enabled (`INVENTREE_PLUGINS_ENABLED=True`). The plugin is tested against 1.7.7; later versions have not been tested.

1. Install the plugin into the InvenTree Python environment, with `pip install inventree-ai-inventory-assistant` or [from InvenTree](../README.md#install). To install a copy of this repository instead, use `pip install -e .`.
2. As an administrator, turn on **Enable app integration** and **Enable URL integration** in the InvenTree plugin settings.
3. Activate **AI Inventory Assistant** in the list of plugins.
4. Create the database tables with `invoke migrate`. The plugin must already be active, otherwise its migrations are skipped.
5. Restart the InvenTree server and the background worker.

`GET /plugin/ai-inventory-assistant/api/v1/status/` then returns the plugin version.

Forecasting is off by default: turn on **Forecasting enabled** in the plugin settings. It also needs the InvenTree audit log to be enabled, as that is where stock usage is recorded.

To start analysis runs automatically, see [scheduled analysis](../README.md#scheduled-analysis).

## Upgrading

Install the new version, then repeat steps 4 and 5.

## Removing old runs

Runs are kept until they are deleted, which can be done from the InvenTree admin interface. Scheduled runs are also kept. A user cannot be deleted while they have runs.
