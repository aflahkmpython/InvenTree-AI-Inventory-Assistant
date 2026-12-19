# InvenTree AI Inventory Assistant

Phase 1 foundation targeting InvenTree 1.7.7. Install into an official InvenTree environment with `pip install -e .`, enable the plugin, and run InvenTree migrations. The plugin uses InvenTree authentication and database.

Authenticated GET endpoints: `/plugin/ai-inventory-assistant/api/v1/status/`, `/plugin/ai-inventory-assistant/api/v1/config/`, and `/plugin/ai-inventory-assistant/api/v1/analysis-runs/`. Settings are managed by InvenTree administrators. Forecasting and purchasing are future work; automatic purchasing has no implementation.

Integration against InvenTree and PostgreSQL has not yet been verified. See docs for installation and development.
