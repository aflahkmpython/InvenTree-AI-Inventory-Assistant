from rest_framework import serializers

from . import models
from .forecasting import FORECAST_METHODS
from .limits import MAX_DAYS, MAX_MESSAGE_LENGTH, MAX_MESSAGES, MAX_STOCK_THRESHOLD


class RunSerializer(serializers.ModelSerializer):
    scheduled = serializers.BooleanField(source="is_scheduled", read_only=True)

    class Meta:
        model = models.InventoryAnalysisRun
        fields = (
            "id",
            "status",
            "scheduled",
            "created_at",
            "started_at",
            "completed_at",
            "configuration",
            "summary",
            "error_message",
        )
        read_only_fields = fields


class RunFilterSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=models.InventoryAnalysisRun.Status.choices, required=False)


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
    needs_building = serializers.BooleanField(required=False, allow_null=True, default=None)
    recommended_action = serializers.ChoiceField(
        choices=models.InventoryAnalysisResult.Action.choices, required=False
    )


def amount_field():
    return serializers.DecimalField(max_digits=None, decimal_places=6, allow_null=True)


class ReportLineSerializer(serializers.Serializer):
    part_id = serializers.IntegerField()
    part_name = serializers.CharField()
    part_ipn = serializers.CharField()
    supplier_part_sku = serializers.CharField(allow_null=True)
    quantity = amount_field()
    units = serializers.CharField()
    unit_price = amount_field()
    line_total = amount_field()
    currency = serializers.CharField(allow_null=True)
    price_source = serializers.CharField(allow_null=True)
    order_by_date = serializers.DateField(allow_null=True)
    currency_conversion_failed = serializers.BooleanField(allow_null=True)


class ReportTotalSerializer(serializers.Serializer):
    total = amount_field()
    lines_not_in_total = serializers.IntegerField()
    currency_conversion_failed = serializers.BooleanField()


class ReportSupplierSerializer(serializers.Serializer):
    supplier_id = serializers.IntegerField(allow_null=True)
    supplier_name = serializers.CharField()
    lines = ReportLineSerializer(many=True)
    subtotal = ReportTotalSerializer()


class PurchasingReportSerializer(serializers.Serializer):
    run_id = serializers.IntegerField()
    run_date = serializers.DateField()
    currency = serializers.CharField()
    suppliers = ReportSupplierSerializer(many=True)
    grand_total = ReportTotalSerializer()


class ChatMessageSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=["user", "assistant"])
    content = serializers.CharField(max_length=MAX_MESSAGE_LENGTH)


class ChatRequestSerializer(serializers.Serializer):
    """The conversation so far, which is not stored by the server. The last message is the question."""

    messages = ChatMessageSerializer(many=True, allow_empty=False, max_length=MAX_MESSAGES)

    def validate_messages(self, messages):
        if messages[0]["role"] != "user" or messages[-1]["role"] != "user":
            raise serializers.ValidationError("The first and last message must be from the user")
        return messages
