"""Tests for the forecasting arithmetic. These do not require InvenTree."""

from decimal import Decimal
from unittest import TestCase

from inventree_ai_inventory_assistant.forecasting import (
    MAXIMUM_STOCKOUT_DAYS,
    forecast_usage,
    observation_days,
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
        return forecast_usage(Decimal(in_stock), Decimal(consumed), observed, horizon)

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
