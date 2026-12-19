from rest_framework import serializers

from . import models
from .forecasting import FORECAST_METHODS
from .limits import MAX_DAYS, MAX_STOCK_THRESHOLD


class RunSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.InventoryAnalysisRun
        fields = (
            "id",
            "status",
            "created_at",
            "started_at",
            "completed_at",
            "configuration",
            "summary",
            "error_message",
        )
        read_only_fields = fields


class RunRequestSerializer(serializers.Serializer):
    """Optional values which replace the plugin settings for a single run."""

    horizon_days = serializers.IntegerField(min_value=1, max_value=MAX_DAYS, required=False)
    history_days = serializers.IntegerField(min_value=1, max_value=MAX_DAYS, required=False)
    minimum_stock_threshold = serializers.IntegerField(
        min_value=0, max_value=MAX_STOCK_THRESHOLD, required=False
    )
    lead_time_days = serializers.IntegerField(min_value=0, max_value=MAX_DAYS, required=False)
    forecast_method = serializers.ChoiceField(choices=list(FORECAST_METHODS), required=False)


class ResultSerializer(serializers.ModelSerializer):
    """Supplier fields are null unless the 'show_suppliers' context is set."""

    SUPPLIER_FIELDS = (
        "suggested_supplier_id",
        "suggested_supplier_name",
        "suggested_supplier_part_sku",
        "price_source",
        "unit_price",
        "total_price",
        "currency",
        "currency_conversion_failed",
    )

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self.context.get("show_suppliers"):
            data.update(dict.fromkeys(self.SUPPLIER_FIELDS))
        return data

    class Meta:
        model = models.InventoryAnalysisResult
        fields = (
            "part_id",
            "part_name",
            "part_ipn",
            "units",
            "in_stock",
            "minimum_stock",
            "low_stock",
            "incoming_quantity",
            "incoming_build_quantity",
            "lead_time_days",
            "consumed",
            "average_daily_usage",
            "forecast_demand",
            "projected_stock",
            "days_until_stockout",
            "stockout_risk",
            "recommended_order_quantity",
            "order_by_date",
            "needs_ordering",
            "needs_building",
            "recommended_action",
            "suggested_supplier_id",
            "suggested_supplier_name",
            "suggested_supplier_part_sku",
            "price_source",
            "unit_price",
            "total_price",
            "currency",
            "currency_conversion_failed",
        )
        read_only_fields = fields


class ResultFilterSerializer(serializers.Serializer):
    supplier = serializers.IntegerField(min_value=1, required=False)
    low_stock = serializers.BooleanField(required=False, allow_null=True, default=None)
    stockout_risk = serializers.BooleanField(required=False, allow_null=True, default=None)
    needs_ordering = serializers.BooleanField(required=False, allow_null=True, default=None)
    recommended_action = serializers.ChoiceField(
        choices=models.InventoryAnalysisResult.Action.choices, required=False
    )
