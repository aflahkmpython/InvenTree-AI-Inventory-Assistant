"""Tests for the forecasting arithmetic. These do not require InvenTree."""

from datetime import date, timedelta
from decimal import Decimal
from unittest import TestCase

from inventree_ai_inventory_assistant.forecasting import (
    MAXIMUM_STOCKOUT_DAYS,
    forecast_usage,
    observation_days,
    recommend_order,
    replenishment_action,
    simple_average,
    weighted_average,
)


class ObservationDaysTest(TestCase):
    def test_observation_days(self):
        for history, age, expected in [
            (90, 400, 90),
            (90, None, 90),
            (90, 30, 30),
            (90, 0, 7),
            (3, 0, 3),
        ]:
            with self.subTest(history=history, age=age):
                self.assertEqual(observation_days(history, age), expected)


class ForecastTest(TestCase):
    def forecast(self, in_stock, consumed, observed=90, horizon=30):
        daily = simple_average({0: Decimal(consumed)}, observed)
        return forecast_usage(Decimal(in_stock), daily, horizon)

    def test_sufficient_stock(self):
        result = self.forecast(100, 90)
        self.assertEqual(result.average_daily_usage, 1)
        self.assertEqual(result.forecast_demand, 30)
        self.assertEqual(result.projected_stock, 70)
        self.assertEqual(result.days_until_stockout, 100)
        self.assertFalse(result.stockout_risk)

    def test_stockout(self):
        result = self.forecast(20, 90)
        self.assertEqual(result.projected_stock, -10)
        self.assertEqual(result.days_until_stockout, 20)
        self.assertTrue(result.stockout_risk)

    def test_stock_lasts_exactly_until_horizon(self):
        self.assertTrue(self.forecast(30, 90).stockout_risk)

    def test_no_usage(self):
        for in_stock in (0, 50):
            result = self.forecast(in_stock, 0)
            self.assertIsNone(result.days_until_stockout)
            self.assertFalse(result.stockout_risk)

    def test_already_out_of_stock(self):
        result = self.forecast(0, 9)
        self.assertEqual(result.days_until_stockout, 0)
        self.assertTrue(result.stockout_risk)

    def test_rounding_does_not_hide_usage(self):
        result = self.forecast(1, "0.00001")
        self.assertEqual(result.days_until_stockout, MAXIMUM_STOCKOUT_DAYS)
        self.assertFalse(result.stockout_risk)


class AverageTest(TestCase):
    def test_constant_usage(self):
        usage = {day: Decimal(2) for day in range(90)}
        self.assertEqual(simple_average(usage, 90), 2)
        self.assertEqual(weighted_average(usage, 90), 2)

    def test_recent_usage_has_more_weight(self):
        recent, old = {0: Decimal(10)}, {9: Decimal(10)}
        self.assertEqual(simple_average(recent, 10), simple_average(old, 10))
        # The weights are 10 for the most recent day to 1 for the oldest: 55 in total
        self.assertEqual(weighted_average(recent, 10), Decimal(100) / 55)
        self.assertEqual(weighted_average(old, 10), Decimal(10) / 55)

    def test_usage_before_the_observed_days(self):
        self.assertEqual(weighted_average({30: Decimal(10)}, 10), Decimal(10) / 55)

    def test_no_usage(self):
        self.assertEqual(simple_average({}, 90), 0)
        self.assertEqual(weighted_average({}, 90), 0)


class ReorderTest(TestCase):
    TODAY = date(2026, 1, 31)

    def reorder(self, in_stock, daily, incoming=0, minimum=10, lead=14, horizon=30, multiple=1):
        return recommend_order(
            in_stock=Decimal(in_stock),
            incoming=Decimal(incoming),
            minimum_stock=Decimal(minimum),
            daily=Decimal(daily),
            lead_time_days=lead,
            horizon_days=horizon,
            order_multiple=Decimal(multiple),
            today=self.TODAY,
        )

    def days_until_order(self, *args, **kwargs):
        return (self.reorder(*args, **kwargs).order_by_date - self.TODAY).days

    def test_recommended_quantity(self):
        # 2 per day for 14 + 30 days, plus a minimum of 10, less 50 in stock and 8 incoming
        result = self.reorder(50, 2, incoming=8)
        self.assertEqual(result.recommended_quantity, 88 + 10 - 50 - 8)

    def test_order_by_date(self):
        # 40 can be used before reaching the minimum, which lasts 20 days
        self.assertEqual(self.days_until_order(50, 2), 20 - 14)
        self.assertFalse(self.reorder(50, 2).is_due)
        # Part of a day does not count
        self.assertEqual(self.days_until_order(49, 2), 19 - 14)
        # Incoming stock delays the date
        self.assertEqual(self.days_until_order(50, 2, incoming=8), 24 - 14)

    def test_order_by_today(self):
        result = self.reorder(38, 2)
        self.assertEqual(result.order_by_date, self.TODAY)
        self.assertTrue(result.is_due)
        self.assertFalse(self.reorder(40, 2).is_due)

    def test_below_minimum(self):
        result = self.reorder(5, 2)
        self.assertEqual(result.order_by_date, self.TODAY - timedelta(days=14))
        self.assertTrue(result.is_due)

    def test_no_usage(self):
        result = self.reorder(50, 0)
        self.assertEqual(result.recommended_quantity, 0)
        self.assertIsNone(result.order_by_date)
        self.assertFalse(result.is_due)

    def test_no_usage_below_minimum(self):
        result = self.reorder(4, 0)
        self.assertEqual(result.recommended_quantity, 6)
        self.assertIsNone(result.order_by_date)
        self.assertTrue(result.is_due)

    def test_incoming_covers_demand(self):
        self.assertTrue(self.reorder(5, 2).is_due)
        for incoming in (93, 500):
            result = self.reorder(5, 2, incoming=incoming)
            self.assertEqual(result.recommended_quantity, 0)
            self.assertGreater(result.order_by_date, self.TODAY)
            self.assertFalse(result.is_due)

    def test_order_multiple(self):
        for multiple, expected in [(1, 48), (25, 50), (48, 48), (100, 100), ("0.5", 48), ("30.48", "60.96")]:
            with self.subTest(multiple=multiple):
                result = self.reorder(50, 2, multiple=multiple)
                self.assertEqual(result.recommended_quantity, Decimal(expected))

        # Nothing is ordered if nothing is required
        self.assertEqual(self.reorder(500, 2, multiple=100).recommended_quantity, 0)

    def test_division_error_does_not_add_a_pack(self):
        # 2/3 per day for 3 days is slightly more than 2, as a Decimal
        daily = Decimal(2) / 3
        result = self.reorder(0, daily, minimum=0, lead=1, horizon=2)
        self.assertEqual(result.recommended_quantity, 2)
        self.assertEqual(self.days_until_order(2, daily, minimum=0, lead=0), 3)

    def test_tiny_usage(self):
        result = self.reorder(50, "0.0000001")
        self.assertEqual(result.order_by_date, self.TODAY + timedelta(days=MAXIMUM_STOCKOUT_DAYS - 14))
        self.assertEqual(result.recommended_quantity, 0)


class ReplenishmentActionTest(TestCase):
    def test_action(self):
        for purchaseable, assembly, has_supplier, expected in [
            (True, False, False, "purchase"),
            (True, False, True, "purchase"),
            (False, True, False, "build"),
            (False, True, True, "build"),
            (True, True, True, "purchase"),
            (True, True, False, "build"),
            (False, False, True, None),
        ]:
            with self.subTest(purchaseable=purchaseable, assembly=assembly, has_supplier=has_supplier):
                self.assertEqual(replenishment_action(purchaseable, assembly, has_supplier), expected)
