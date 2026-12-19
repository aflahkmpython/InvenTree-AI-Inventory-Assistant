"""Usage forecasting arithmetic.

This module is deliberately free of InvenTree and Django imports, so that it can be
tested without an InvenTree installation.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal
from typing import Optional

# Usage of a newly created part is averaged over at least this many days,
# so that a single withdrawal is not mistaken for a high daily usage
MINIMUM_OBSERVATION_DAYS = 7

# Forecast periods are capped at this value (100 years)
MAXIMUM_STOCKOUT_DAYS = 36500

PRECISION = Decimal("0.000001")


@dataclass(frozen=True)
class Forecast:
    average_daily_usage: Decimal
    forecast_demand: Decimal
    projected_stock: Decimal
    days_until_stockout: Optional[int]
    stockout_risk: bool


def observation_days(history_days: int, part_age_days: Optional[int]) -> int:
    """Return the number of days over which the usage of a part should be averaged."""
    if part_age_days is None:
        return history_days

    return min(history_days, max(part_age_days, MINIMUM_OBSERVATION_DAYS))


def simple_average(usage: dict[int, Decimal], observed_days: int) -> Decimal:
    """Return the average daily usage, with every day given the same weight.

    'usage' is the quantity used, by the number of whole days before the analysis.
    """
    return sum(usage.values(), Decimal(0)) / observed_days


def weighted_average(usage: dict[int, Decimal], observed_days: int) -> Decimal:
    """Return the average daily usage, with recent days given more weight.

    Weights fall linearly, from 'observed_days' for the most recent day to 1 for the oldest.
    """
    total = sum(
        (quantity * max(observed_days - days_ago, 1) for days_ago, quantity in usage.items()),
        Decimal(0),
    )
    return total / (observed_days * (observed_days + 1) // 2)


FORECAST_METHODS = {"simple": simple_average, "weighted": weighted_average}


def forecast_usage(in_stock: Decimal, daily: Decimal, horizon_days: int) -> Forecast:
    """Project stock over the horizon, assuming that average daily usage is unchanged.

    'projected_stock' is negative if demand exceeds the current stock.
    """
    demand = daily * horizon_days

    if daily > 0:
        remaining = max(in_stock, Decimal(0)) / daily
        days = int(min(remaining, Decimal(MAXIMUM_STOCKOUT_DAYS)))
    else:
        days = None

    return Forecast(
        average_daily_usage=daily.quantize(PRECISION),
        forecast_demand=demand.quantize(PRECISION),
        projected_stock=(in_stock - demand).quantize(PRECISION),
        days_until_stockout=days,
        stockout_risk=daily > 0 and in_stock <= demand,
    )


@dataclass(frozen=True)
class Reorder:
    # Before rounding up to the quantities which can be ordered
    required_quantity: Decimal
    order_by_date: Optional[date]
    is_due: bool


def replenishment_action(purchaseable: bool, assembly: bool, has_supplier: bool) -> Optional[str]:
    """Return how stock of a part is replenished: "purchase", "build", or None if it cannot be."""
    if purchaseable and (has_supplier or not assembly):
        return "purchase"

    return "build" if assembly else None


def round_up_to_multiple(quantity: Decimal, multiple: Decimal) -> Decimal:
    # Discard the error of earlier divisions, which could otherwise add a whole pack
    quantity = quantity.quantize(PRECISION)

    if quantity <= 0:
        return Decimal(0)

    count = (quantity / multiple).quantize(PRECISION).to_integral_value(ROUND_CEILING)
    return (max(count, Decimal(1)) * multiple).quantize(PRECISION)


def recommend_order(
    in_stock: Decimal,
    incoming: Decimal,
    minimum_stock: Decimal,
    daily: Decimal,
    lead_time_days: int,
    horizon_days: int,
    today: date,
) -> Reorder:
    """Recommend how much to order (or build), and the latest date on which to do so.

    Incoming stock is assumed to arrive before it is needed.
    """
    # Stock which can be used before reaching the minimum
    spare = in_stock + incoming - minimum_stock
    required = (daily * (lead_time_days + horizon_days) - spare).quantize(PRECISION)
    required = max(required, Decimal(0))

    if daily > 0:
        # If stock is already below the minimum, this is the lead time before today
        days = min(max(spare, Decimal(0)) / daily, Decimal(MAXIMUM_STOCKOUT_DAYS))
        order_by = today + timedelta(days=int(days.quantize(PRECISION)) - lead_time_days)
    else:
        order_by = None

    return Reorder(
        required_quantity=required,
        order_by_date=order_by,
        # Without usage, an order is only recommended if stock is already below the minimum
        is_due=required > 0 and (order_by is None or order_by <= today),
    )
