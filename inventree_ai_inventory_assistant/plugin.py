from plugin import InvenTreePlugin
from plugin.mixins import AppMixin, SettingsMixin, UrlsMixin

from . import __version__


class AIInventoryAssistantPlugin(AppMixin, SettingsMixin, UrlsMixin, InvenTreePlugin):
    NAME = "AI Inventory Assistant"
    SLUG = "ai-inventory-assistant"
    TITLE = "InvenTree AI Inventory Assistant"
    DESCRIPTION = "Inventory analysis foundation"
    VERSION = __version__
    AUTHOR = "Contributors"
    LICENSE = "MIT"
    MIN_VERSION = "1.7.7"
    MAX_VERSION = "1.7.7"
    WEBSITE = "https://github.com/inventree-ai-inventory-assistant/inventree-ai-inventory-assistant"
    SETTINGS = {
        "FORECASTING_ENABLED": {"name": "Forecasting enabled", "default": False, "validator": bool},
        "DEFAULT_FORECASTING_HORIZON": {"name": "Forecast horizon (days)", "default": 30, "validator": int},
        "MINIMUM_STOCK_THRESHOLD": {"name": "Minimum stock threshold", "default": 10, "validator": int},
        "STOCKOUT_ALERT_ENABLED": {"name": "Stockout alerts enabled", "default": True, "validator": bool},
        "AUTOMATIC_PURCHASING_ENABLED": {"name": "Automatic purchasing (unavailable)", "default": False, "validator": bool},
        "DEBUG_LOGGING_ENABLED": {"name": "Debug logging", "default": False, "validator": bool},
    }

    def setup_urls(self):
        from django.urls import path
        from .views import AnalysisRunsView, ConfigView, StatusView

        return [
            path("api/v1/status/", StatusView.as_view(plugin=self)),
            path("api/v1/config/", ConfigView.as_view(plugin=self)),
            path("api/v1/analysis-runs/", AnalysisRunsView.as_view()),
        ]
