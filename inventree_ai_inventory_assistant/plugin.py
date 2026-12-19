from django.core.validators import MaxValueValidator, MinValueValidator

from plugin import InvenTreePlugin
from plugin.mixins import AppMixin, ScheduleMixin, SettingsMixin, UrlsMixin

from . import __version__
from .limits import MAX_DAYS, MAX_STOCK_THRESHOLD

DAYS_VALIDATOR = [int, MinValueValidator(1), MaxValueValidator(MAX_DAYS)]


class AIInventoryAssistantPlugin(AppMixin, ScheduleMixin, SettingsMixin, UrlsMixin, InvenTreePlugin):
    NAME = "AI Inventory Assistant"
    SLUG = "ai-inventory-assistant"
    TITLE = "InvenTree AI Inventory Assistant"
    DESCRIPTION = "Low stock analysis, stockout forecasting and purchasing reports"
    VERSION = __version__
    AUTHOR = "Aflah KM"
    LICENSE = "MIT"
    MIN_VERSION = "1.7.7"
    WEBSITE = "https://github.com/aflahkmpython/InvenTree-AI-Inventory-Assistant"
    SCHEDULED_TASKS = {
        # Settings are checked by the task itself: see start_scheduled_run()
        "scheduled_analysis": {
            "func": "inventree_ai_inventory_assistant.tasks.run_scheduled_analysis",
            "schedule": "D",
        },
    }
    SETTINGS = {
        "FORECASTING_ENABLED": {
            "name": "Forecasting enabled",
            "description": "Forecast demand from recorded stock usage",
            "default": False,
            "validator": bool,
        },
        "DEFAULT_FORECASTING_HORIZON": {
            "name": "Forecast horizon",
            "description": "Number of days to forecast",
            "default": 30,
            "units": "days",
            "validator": DAYS_VALIDATOR,
        },
        "USAGE_HISTORY_DAYS": {
            "name": "Usage history",
            "description": "Number of days of stock usage from which demand is estimated",
            "default": 90,
            "units": "days",
            "validator": DAYS_VALIDATOR,
        },
        "FORECAST_METHOD": {
            "name": "Forecast method",
            "description": "How daily usage is averaged. The weighted average gives recent usage more weight",
            "choices": [("simple", "Simple moving average"), ("weighted", "Weighted moving average")],
            "default": "simple",
        },
        "DEFAULT_LEAD_TIME": {
            "name": "Default lead time",
            "description": "Number of days between ordering a part and receiving it",
            "default": 14,
            "units": "days",
            "validator": [int, MinValueValidator(0), MaxValueValidator(MAX_DAYS)],
        },
        "MINIMUM_STOCK_THRESHOLD": {
            "name": "Minimum stock threshold",
            "description": "Minimum stock level for parts which do not specify their own",
            "default": 10,
            "validator": [int, MinValueValidator(0), MaxValueValidator(MAX_STOCK_THRESHOLD)],
        },
        "STOCKOUT_ALERT_ENABLED": {
            "name": "Stockout alerts enabled",
            "description": "Notify the user who started an analysis if parts are forecast to run out",
            "default": True,
            "validator": bool,
        },
        "SCHEDULED_ANALYSIS_ENABLED": {
            "name": "Scheduled analysis",
            "description": "Start an analysis automatically. Requires schedule integration and forecasting",
            "default": False,
            "validator": bool,
        },
        "SCHEDULE_FREQUENCY": {
            "name": "Schedule frequency",
            "description": "How often to start a scheduled analysis",
            "choices": [("daily", "Daily"), ("weekly", "Weekly")],
            "default": "daily",
        },
        "SCHEDULE_NOTIFY_GROUP": {
            "name": "Notify group",
            "description": "Group to notify if parts need ordering after a scheduled analysis",
            "model": "auth.group",
        },
        "AUTOMATIC_PURCHASING_ENABLED": {
            "name": "Automatic purchasing (unavailable)",
            "description": "Not implemented: this setting has no effect",
            "default": False,
            "validator": bool,
        },
        "DEBUG_LOGGING_ENABLED": {
            "name": "Debug logging",
            "description": "Log a summary of each analysis (requires the INFO log level)",
            "default": False,
            "validator": bool,
        },
    }

    @property
    def has_urls(self):
        return True

    @property
    def urlpatterns(self):
        """Return the URL patterns for this plugin.

        The views depend on this plugin's models, which cannot be imported until InvenTree has
        registered the plugin as a Django app. UrlsMixin calls setup_urls() before that point,
        so the patterns are provided here instead.
        """
        from django.apps import apps

        if not apps.is_installed(__package__):
            return None

        from django.urls import path

        from . import views

        return [
            path("api/v1/status/", views.StatusView.as_view(plugin=self), name="status"),
            path("api/v1/config/", views.ConfigView.as_view(plugin=self), name="config"),
            path(
                "api/v1/analysis-runs/",
                views.AnalysisRunsView.as_view(plugin=self),
                name="analysis-runs",
            ),
            path(
                "api/v1/analysis-runs/<int:pk>/",
                views.AnalysisRunView.as_view(),
                name="analysis-run",
            ),
            path(
                "api/v1/analysis-runs/<int:pk>/results/",
                views.AnalysisResultsView.as_view(),
                name="analysis-results",
            ),
            path(
                "api/v1/analysis-runs/<int:pk>/purchasing-report/",
                views.PurchasingReportView.as_view(),
                name="purchasing-report",
            ),
        ]
