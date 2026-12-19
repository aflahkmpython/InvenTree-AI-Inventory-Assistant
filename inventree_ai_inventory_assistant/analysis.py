"""Creation and execution of inventory analysis runs."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

import structlog

# Note: The classes in 'models' are always accessed via the module, as InvenTree
# replaces them when the plugin registry is reloaded
from . import models
from .forecasting import (
    FORECAST_METHODS,
    forecast_usage,
    observation_days,
    recommend_order,
    replenishment_action,
    round_up_to_multiple,
)
from .inventory_service import (
    all_stock_items,
    analysed_parts,
    can_view_inventory,
    exchange_rates,
    include_variants,
    incoming_by_build,
    incoming_by_part,
    local_date,
    parts_with_suppliers,
    purchasing_users,
    stock_by_part,
    stock_items_for_user,
    supplier_offers,
    usage_by_day,
    variant_parents,
)
from .suppliers import suggest_supplier

logger = structlog.get_logger("inventree")

PLUGIN_SLUG = "ai-inventory-assistant"
TASK_NAME = "inventree_ai_inventory_assistant.tasks.run_inventory_analysis"
BATCH_SIZE = 500
SCHEDULE_DAYS = {"daily": 1, "weekly": 7}


class AnalysisError(Exception):
    """An expected failure, with a message which may be shown to the user."""


def create_run(plugin, user, overrides=None):
    """Create a new run. The plugin settings are recorded, so that the run is reproducible."""
    configuration = {
        "forecasting_enabled": plugin.get_setting("FORECASTING_ENABLED"),
        "horizon_days": plugin.get_setting("DEFAULT_FORECASTING_HORIZON"),
        "history_days": plugin.get_setting("USAGE_HISTORY_DAYS"),
        "forecast_method": plugin.get_setting("FORECAST_METHOD"),
        "lead_time_days": plugin.get_setting("DEFAULT_LEAD_TIME"),
        "minimum_stock_threshold": plugin.get_setting("MINIMUM_STOCK_THRESHOLD"),
        "stockout_alert_enabled": plugin.get_setting("STOCKOUT_ALERT_ENABLED"),
        "debug_logging_enabled": plugin.get_setting("DEBUG_LOGGING_ENABLED"),
        **(overrides or {}),
    }
    return models.InventoryAnalysisRun.objects.create(created_by=user, configuration=configuration)


def start_scheduled_run(plugin):
    """Start a scheduled run, if they are enabled and one is due. Returns the run, or None.

    This is called every day. The settings are checked here, as InvenTree does not update
    the tasks of a plugin when its settings are changed.
    """
    from InvenTree.helpers import current_date

    if not plugin.get_setting("SCHEDULED_ANALYSIS_ENABLED"):
        return None

    Run = models.InventoryAnalysisRun
    previous = (
        Run.objects.filter(created_by=None).exclude(status=Run.Status.FAILED).order_by("-created_at").first()
    )
    if previous:
        elapsed = current_date() - local_date(previous.created_at)
        if elapsed.days < SCHEDULE_DAYS[plugin.get_setting("SCHEDULE_FREQUENCY")]:
            return None

    run = create_run(plugin, None, {"notify_group": plugin.get_setting("SCHEDULE_NOTIFY_GROUP")})
    start_run(run)
    return run


def start_run(run):
    """Hand the run to the background worker, or execute it now if no worker is running."""
    from InvenTree.tasks import offload_task

    if not offload_task(TASK_NAME, run.pk, group="plugin"):
        fail_run(run.pk, "The analysis could not be started")


def fail_run(run_id, message):
    models.InventoryAnalysisRun.objects.filter(pk=run_id).update(
        status=models.InventoryAnalysisRun.Status.FAILED,
        completed_at=timezone.now(),
        error_message=message,
    )


def execute_run(run_id):
    """Execute a pending run, and record the outcome against it."""
    from InvenTree.exceptions import log_error

    Run = models.InventoryAnalysisRun
    runs = Run.objects.filter(pk=run_id)

    # Claim the run atomically, so that it cannot be executed twice
    if not runs.filter(status=Run.Status.PENDING).update(
        status=Run.Status.RUNNING, started_at=timezone.now()
    ):
        # The worker only delivers a task again once the earlier attempt has timed out
        if runs.filter(status=Run.Status.RUNNING).exists():
            fail_run(run_id, "The analysis was interrupted before it completed")
        return

    run = runs.select_related("created_by").get()

    try:
        with transaction.atomic():
            results, summary = analyse(run)
            models.InventoryAnalysisResult.objects.bulk_create(results, batch_size=BATCH_SIZE)
            run.summary = summary
            run.status = Run.Status.COMPLETED
            run.completed_at = timezone.now()
            run.save(update_fields=["summary", "status", "completed_at"])
    except AnalysisError as error:
        fail_run(run_id, str(error))
        return
    except Exception:
        # Details are available to administrators, via the InvenTree error log
        log_error("execute_run", plugin=PLUGIN_SLUG)
        fail_run(run_id, "The analysis failed due to an unexpected error")
        return

    if run.configuration["debug_logging_enabled"]:
        logger.info("Inventory analysis completed", run=run.pk, **summary)

    notify = notify_group if run.is_scheduled else notify_user

    try:
        notify(run)
    except Exception:
        # The analysis itself is complete
        log_error("notify", plugin=PLUGIN_SLUG)


def analyse(run):
    """Return a tuple of (results, summary) for the provided run."""
    from common.currency import currency_code_default
    from common.settings import get_global_setting
    from InvenTree.helpers import current_date

    if run.is_scheduled:
        stock_items = all_stock_items()
    elif can_view_inventory(run.created_by):
        stock_items = stock_items_for_user(run.created_by)
    else:
        raise AnalysisError("The user does not have permission to view parts and stock")

    config = run.configuration
    forecasting = config["forecasting_enabled"]
    history_days = config["history_days"]
    horizon_days = config["horizon_days"]
    default_minimum = Decimal(config["minimum_stock_threshold"])
    # InvenTree does not record a lead time for supplier parts, so all parts share this value
    lead_time_days = config["lead_time_days"]

    parents = variant_parents()
    stock = include_variants(stock_by_part(stock_items), parents)
    incoming = include_variants(incoming_by_part(), parents)
    building = include_variants(incoming_by_build(), parents)
    supplied = parts_with_suppliers()
    usage = defaultdict(dict)  # {part_id: {days_ago: quantity}}

    if forecasting:
        offers = supplier_offers()
        currency = currency_code_default()
        get_rate = exchange_rates(currency)
        average = FORECAST_METHODS[config["forecast_method"]]
        since = run.started_at - timedelta(days=history_days)

        for days_ago, quantities in usage_by_day(since, run.started_at).items():
            for part_id, quantity in include_variants(quantities, parents).items():
                usage[part_id][days_ago] = quantity

    today = current_date()
    results = []

    for part in analysed_parts():
        in_stock = stock.get(part["pk"], Decimal(0))
        minimum = part["minimum_stock"] or default_minimum
        on_order = incoming.get(part["pk"], Decimal(0))
        action = replenishment_action(part["purchaseable"], part["assembly"], part["pk"] in supplied)
        purchased = action == models.InventoryAnalysisResult.Action.PURCHASE
        built = action == models.InventoryAnalysisResult.Action.BUILD
        being_built = building.get(part["pk"], Decimal(0)) if built else None

        result = models.InventoryAnalysisResult(
            run=run,
            part_id=part["pk"],
            part_name=part["name"],
            part_ipn=part["IPN"] or "",
            units=part["units"] or "",
            in_stock=in_stock,
            minimum_stock=minimum,
            low_stock=in_stock < minimum,
            incoming_quantity=on_order,
            incoming_build_quantity=being_built,
            lead_time_days=lead_time_days,
        )

        if forecasting:
            created = part["creation_date"]
            age = (today - created).days if created else None
            part_usage = usage.get(part["pk"], {})
            daily = average(part_usage, observation_days(history_days, age))
            forecast = forecast_usage(in_stock, daily, horizon_days)
            result.consumed = sum(part_usage.values(), Decimal(0))
            result.average_daily_usage = forecast.average_daily_usage
            result.forecast_demand = forecast.forecast_demand
            result.projected_stock = forecast.projected_stock
            result.days_until_stockout = forecast.days_until_stockout
            result.stockout_risk = forecast.stockout_risk

            reorder = recommend_order(
                in_stock=in_stock,
                incoming=on_order + (being_built or 0),
                minimum_stock=minimum,
                daily=daily,
                lead_time_days=lead_time_days,
                horizon_days=horizon_days,
                today=today,
            )
            required = reorder.required_quantity
            result.recommended_order_quantity = round_up_to_multiple(required, Decimal(1))
            result.order_by_date = reorder.order_by_date
            result.recommended_action = action if required > 0 else None
            result.needs_ordering = purchased and reorder.is_due
            result.needs_building = built and reorder.is_due

            if purchased and required > 0:
                suggestion = suggest_supplier(offers.get(part["pk"], []), required, currency, get_rate)
                if suggestion:
                    apply_suggestion(result, suggestion)

        results.append(result)

    summary = {
        "parts_analysed": len(results),
        "low_stock": sum(result.low_stock for result in results),
        "stockout_risk": sum(result.stockout_risk for result in results) if forecasting else None,
        "needs_ordering": sum(result.needs_ordering for result in results) if forecasting else None,
        "needs_building": sum(result.needs_building for result in results) if forecasting else None,
        # If the audit log is disabled then stock usage is not being recorded
        "usage_recorded": bool(get_global_setting("AUDIT_LOG_ENABLED")),
    }
    return results, summary


def apply_suggestion(result, suggestion):
    # The recommended quantity is one which can be ordered from this supplier
    result.recommended_order_quantity = suggestion.quantity
    result.suggested_supplier_id = suggestion.offer.supplier_id
    result.suggested_supplier_name = suggestion.offer.supplier_name
    result.suggested_supplier_part_sku = suggestion.offer.sku
    result.price_source = suggestion.price_source
    result.unit_price = suggestion.unit_price
    result.total_price = suggestion.total_price
    result.currency = suggestion.currency
    result.currency_conversion_failed = suggestion.conversion_failed


def notify_user(run):
    """Notify the user who started the run, if any parts are expected to run out."""
    from common.notifications import trigger_notification
    from InvenTree.helpers_model import construct_absolute_url

    at_risk = run.summary["stockout_risk"]

    if not run.configuration["stockout_alert_enabled"] or not at_risk:
        return

    trigger_notification(
        None,
        "ai_inventory.stockout",
        notification_uid=run.pk,
        targets=[run.created_by],
        check_recent=False,
        context={
            "name": "Stockout alert",
            "message": (
                f"Parts expected to run out within {run.configuration['horizon_days']} days: {at_risk}"
            ),
            "link": construct_absolute_url(
                f"/plugin/{PLUGIN_SLUG}/api/v1/analysis-runs/{run.pk}/results/?stockout_risk=true"
            ),
        },
    )


def notify_group(run):
    """Notify the chosen group after a scheduled run, if any parts need ordering.

    Only the members who may open the purchasing report are notified.
    """
    from common.notifications import trigger_notification
    from InvenTree.helpers_model import construct_absolute_url

    if not run.configuration["forecasting_enabled"]:
        logger.warning("Scheduled analysis makes no recommendations, as forecasting is off", run=run.pk)
        return

    count = run.summary["needs_ordering"]

    if not count:
        return

    users = purchasing_users(run.configuration.get("notify_group"))

    if not users:
        logger.warning("No users to notify of parts which need ordering", run=run.pk)
        return

    trigger_notification(
        None,
        "ai_inventory.purchasing",
        notification_uid=run.pk,
        targets=users,
        check_recent=False,
        context={
            "name": "Parts need ordering",
            "message": f"Parts which need ordering: {count}",
            "link": construct_absolute_url(
                f"/plugin/{PLUGIN_SLUG}/api/v1/analysis-runs/{run.pk}/purchasing-report/"
            ),
        },
    )
