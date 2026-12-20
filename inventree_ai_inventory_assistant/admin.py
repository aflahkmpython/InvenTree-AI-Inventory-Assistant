"""Admin integration.

Every model must be registered here: InvenTree reloads this module if it finds a model which
is not, and that fails for the models which are already registered.
"""

from django.contrib import admin

from . import models


class ReadOnlyAdmin(admin.ModelAdmin):
    """Records can be inspected and deleted, but not created or edited."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(models.InventoryAnalysisRun)
class InventoryAnalysisRunAdmin(ReadOnlyAdmin):
    list_display = ("id", "status", "created_by", "created_at", "completed_at")
    list_filter = ("status",)
    list_select_related = ("created_by",)


@admin.register(models.InventoryAnalysisResult)
class InventoryAnalysisResultAdmin(ReadOnlyAdmin):
    list_display = (
        "part_name",
        "run_id",
        "in_stock",
        "low_stock",
        "stockout_risk",
        "needs_ordering",
        "needs_building",
        "recommended_action",
        "recommended_order_quantity",
        "order_by_date",
        "suggested_supplier_name",
    )
    list_filter = ("needs_ordering", "needs_building", "recommended_action", "low_stock", "stockout_risk")
    search_fields = ("part_name", "part_ipn")


@admin.register(models.AssistantUsage)
class AssistantUsageAdmin(ReadOnlyAdmin):
    list_display = ("date", "user", "messages", "input_tokens", "output_tokens")
    list_filter = ("date",)
    list_select_related = ("user",)
