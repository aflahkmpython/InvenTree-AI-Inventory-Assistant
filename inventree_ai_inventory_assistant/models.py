from django.conf import settings
from django.db import models


class InventoryAnalysisRun(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        RUNNING = "running", "Running"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    # Null for scheduled runs, which do not belong to a user
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    configuration = models.JSONField(default=dict)
    summary = models.JSONField(default=dict)
    error_message = models.TextField(blank=True, default="")

    def __str__(self):
        return f"Inventory analysis {self.pk} ({self.status})"

    @property
    def is_scheduled(self):
        return self.created_by_id is None


class InventoryAnalysisResult(models.Model):
    """The outcome of an analysis run for a single part.

    Part details are copied, rather than referenced with a foreign key: results remain a
    record of the run, and parts can still be deleted while this plugin is disabled.
    """

    class Action(models.TextChoices):
        PURCHASE = "purchase", "Purchase"
        BUILD = "build", "Build"

    class PriceSource(models.TextChoices):
        PRICE_BREAK = "price_break", "Price break"
        LAST_PURCHASE = "last_purchase", "Last purchase"
        DEFAULT_SUPPLIER = "default_supplier", "Default supplier"

    id = models.BigAutoField(primary_key=True)
    run = models.ForeignKey(InventoryAnalysisRun, on_delete=models.CASCADE, related_name="results")
    part_id = models.PositiveBigIntegerField()
    part_name = models.CharField(max_length=255)
    part_ipn = models.CharField(max_length=255, blank=True, default="")
    units = models.CharField(max_length=32, blank=True, default="")
    in_stock = models.DecimalField(max_digits=25, decimal_places=6)
    minimum_stock = models.DecimalField(max_digits=25, decimal_places=6)
    low_stock = models.BooleanField(default=False)
    # Null for runs made before version 0.3.0
    incoming_quantity = models.DecimalField(max_digits=25, decimal_places=6, null=True)
    lead_time_days = models.PositiveIntegerField(null=True)
    # Null for parts which are not built, and for runs made before version 0.3.2
    incoming_build_quantity = models.DecimalField(max_digits=25, decimal_places=6, null=True)

    # The fields below are null if forecasting was disabled for the run
    consumed = models.DecimalField(max_digits=25, decimal_places=6, null=True)
    average_daily_usage = models.DecimalField(max_digits=25, decimal_places=6, null=True)
    forecast_demand = models.DecimalField(max_digits=25, decimal_places=6, null=True)
    projected_stock = models.DecimalField(max_digits=25, decimal_places=6, null=True)
    # Also null if the part has no recorded usage
    days_until_stockout = models.PositiveIntegerField(null=True)
    stockout_risk = models.BooleanField(null=True)
    recommended_order_quantity = models.DecimalField(max_digits=25, decimal_places=6, null=True)
    # Also null if the part has no recorded usage
    order_by_date = models.DateField(null=True)
    needs_ordering = models.BooleanField(null=True)
    # Null for runs made before version 0.3.1
    needs_building = models.BooleanField(null=True)
    # Also null if nothing is needed, or if the part can be neither purchased nor built
    recommended_action = models.CharField(max_length=16, choices=Action.choices, null=True)

    # The fields below are null unless a supplier is suggested. They are only shown to users
    # who may view purchase orders: see ResultSerializer.SUPPLIER_FIELDS
    suggested_supplier_id = models.PositiveBigIntegerField(null=True)
    suggested_supplier_name = models.CharField(max_length=255, null=True)
    suggested_supplier_part_sku = models.CharField(max_length=255, null=True)
    price_source = models.CharField(max_length=16, choices=PriceSource.choices, null=True)
    # Also null if the price is not known. The unit price is for one unit of the part, not a pack
    unit_price = models.DecimalField(max_digits=25, decimal_places=6, null=True)
    total_price = models.DecimalField(max_digits=25, decimal_places=6, null=True)
    currency = models.CharField(max_length=3, null=True)
    currency_conversion_failed = models.BooleanField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "part_id"], name="ai_inventory_unique_run_part"),
        ]
        indexes = [
            # The latest result of a part, which is looked up across all runs
            models.Index(fields=["part_id", "run"], name="ai_inventory_part_run"),
        ]

    def __str__(self):
        return f"{self.part_name} (run {self.run_id})"


class AssistantUsage(models.Model):
    """The number of questions which a user asked the assistant on a day. Their text is not stored."""

    id = models.BigAutoField(primary_key=True)
    # No database constraint, so that users can still be deleted while this plugin is disabled
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, db_constraint=False, related_name="+"
    )
    date = models.DateField()
    messages = models.PositiveIntegerField(default=0)
    input_tokens = models.PositiveBigIntegerField(default=0)
    output_tokens = models.PositiveBigIntegerField(default=0)

    class Meta:
        verbose_name_plural = "assistant usage"
        constraints = [
            models.UniqueConstraint(fields=["user", "date"], name="ai_inventory_unique_usage"),
        ]

    def __str__(self):
        return f"{self.messages} messages on {self.date}"
