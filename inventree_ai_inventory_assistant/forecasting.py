"""Usage forecasting arithmetic.

This module is deliberately free of InvenTree and Django imports, so that it can be
tested without an InvenTree installation.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

# Usage of a newly created part is averaged over at least this many days,
# so that a single withdrawal is not mistaken for a high daily usage
MINIMUM_OBSERVATION_DAYS = 7

# 'days_until_stockout' is capped at this value (100 years)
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


def forecast_usage(
    in_stock: Decimal, consumed: Decimal, observed_days: int, horizon_days: int
) -> Forecast:
    """Project stock over the horizon, assuming that average daily usage is unchanged.

    'projected_stock' is negative if demand exceeds the current stock.
    """
    daily = consumed / observed_days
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
