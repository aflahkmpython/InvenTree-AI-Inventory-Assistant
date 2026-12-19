"""Tests for the plugin API, and for the execution of analysis runs."""

from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from common.models import NotificationMessage
from InvenTree.helpers import current_date
from part.models import Part
from stock.models import StockItem

from .. import analysis, models
from .base import PluginTestCase

BASE = "/plugin/ai-inventory-assistant/api/v1/"
RUNS = BASE + "analysis-runs/"


class PluginAPITest(PluginTestCase):
    roles = ["part.view", "stock.view"]

    def setUp(self):
        super().setUp()
        self.plugin.set_setting("FORECASTING_ENABLED", True)

        # Uses 1 per day, with 10 remaining
        self.busy = self.add_part("Busy", stock=100, used=90, minimum_stock=5)
        # Not used, and below the default minimum
        self.idle = self.add_part("Idle", stock=8)
        self.plenty = self.add_part("Plenty", stock=500, used=9)
        self.add_part("Inactive", stock=1, active=False)

    def add_part(self, name, stock, used=0, **kwargs):
        part = Part.objects.create(name=name, description="Test part", **kwargs)
        Part.objects.filter(pk=part.pk).update(creation_date=current_date() - timedelta(days=400))
        item = StockItem.objects.create(part=part, quantity=stock)
        if used:
            item.take_stock(used, self.user)
        return part

    def results(self, run, **filters):
        rows = self.get(f"{RUNS}{run['id']}/results/", filters).data["results"]
        return {row["part_name"]: row for row in rows}

    def other_user(self, **kwargs):
        return get_user_model().objects.create_user("other", "other@example.org", "password", **kwargs)

    def test_status(self):
        data = self.get(BASE + "status/").data
        self.assertEqual(data["version"], self.plugin.VERSION)
        self.client.logout()
        self.get(BASE + "status/", expected_code=401)

    def test_config(self):
        data = self.get(BASE + "config/").data
        self.assertEqual(data["default_forecasting_horizon"], 30)
        self.assertEqual(data["usage_history_days"], 90)
        self.assertIs(data["forecasting_enabled"], True)

    def test_run(self):
        run = self.post(RUNS, {}).data
        self.assertEqual(run["status"], "completed", run)
        self.assertEqual(
            run["summary"],
            {"parts_analysed": 3, "low_stock": 1, "stockout_risk": 1, "usage_recorded": True},
        )

        results = self.results(run)
        # Soonest stockout first, and parts without usage last
        self.assertEqual(list(results), ["Busy", "Plenty", "Idle"])

        busy = results["Busy"]
        self.assertEqual(float(busy["in_stock"]), 10)
        self.assertEqual(float(busy["minimum_stock"]), 5)
        self.assertEqual(float(busy["consumed"]), 90)
        self.assertEqual(float(busy["average_daily_usage"]), 1)
        self.assertEqual(float(busy["projected_stock"]), -20)
        self.assertEqual(busy["days_until_stockout"], 10)
        self.assertTrue(busy["stockout_risk"])
        self.assertFalse(busy["low_stock"])

        self.assertEqual(float(results["Idle"]["minimum_stock"]), 10)
        self.assertIsNone(results["Idle"]["days_until_stockout"])

        self.assertEqual(list(self.results(run, low_stock="true")), ["Idle"])
        self.assertEqual(list(self.results(run, stockout_risk="true")), ["Busy"])
        self.assertEqual(list(self.results(run, stockout_risk="false")), ["Plenty", "Idle"])
        self.get(f"{RUNS}{run['id']}/results/", {"low_stock": "maybe"}, expected_code=400)

        self.assertEqual(self.get(f"{RUNS}{run['id']}/").data["id"], run["id"])
        self.assertEqual(self.get(RUNS).data["count"], 1)

    def test_overrides(self):
        run = self.post(RUNS, {"horizon_days": 5, "minimum_stock_threshold": 0}).data
        self.assertEqual(run["configuration"]["horizon_days"], 5)
        self.assertEqual(run["summary"]["low_stock"], 0)
        self.assertEqual(run["summary"]["stockout_risk"], 0)

        for data in ({"horizon_days": 0}, {"history_days": 10**9}, {"minimum_stock_threshold": -1}):
            self.post(RUNS, data, expected_code=400)

    def test_forecasting_disabled(self):
        self.plugin.set_setting("FORECASTING_ENABLED", False)
        run = self.post(RUNS, {}).data
        self.assertEqual(run["summary"]["low_stock"], 1)
        self.assertIsNone(run["summary"]["stockout_risk"])
        self.assertIsNone(self.results(run)["Busy"]["consumed"])
        self.assertIsNone(self.results(run)["Busy"]["stockout_risk"])

    def test_settings_validation(self):
        for key, value in [
            ("DEFAULT_FORECASTING_HORIZON", 0),
            ("USAGE_HISTORY_DAYS", 5000),
            ("MINIMUM_STOCK_THRESHOLD", -1),
        ]:
            with self.subTest(key=key), self.assertRaises(ValidationError):
                self.plugin.set_setting(key, value)

    def test_permissions(self):
        run = self.post(RUNS, {}).data
        detail = f"{RUNS}{run['id']}/"

        # Another user, who has the same roles
        other = self.other_user()
        other.groups.add(self.group)
        self.client.force_login(other)
        self.assertEqual(self.get(RUNS).data["count"], 0)
        self.get(detail, expected_code=404)
        self.get(detail + "results/", expected_code=404)

        # Staff can see the runs of all users
        other.is_staff = True
        other.save()
        self.assertEqual(self.get(RUNS).data["count"], 1)
        self.get(detail + "results/")

        # Being staff does not provide access to stock information
        other.groups.clear()
        for url in (RUNS, detail, detail + "results/"):
            self.get(url, expected_code=403)
        self.post(RUNS, {}, expected_code=403)

    def test_notification(self):
        self.post(RUNS, {})
        message = NotificationMessage.objects.get(category="ai_inventory.stockout")
        self.assertEqual(message.user, self.user)
        self.assertIn("30 days: 1", message.message)
        self.get("/api/notifications/")

        self.plugin.set_setting("STOCKOUT_ALERT_ENABLED", False)
        self.post(RUNS, {})
        self.assertEqual(NotificationMessage.objects.filter(category="ai_inventory.stockout").count(), 1)

    def test_failure(self):
        with mock.patch.object(analysis, "analyse", side_effect=ValueError("secret")):
            run = self.post(RUNS, {}).data
        self.assertEqual(run["status"], "failed")
        self.assertNotIn("secret", run["error_message"])
        self.assertIsNotNone(run["completed_at"])

    def test_notification_failure(self):
        with mock.patch.object(analysis, "notify_user", side_effect=ValueError):
            self.assertEqual(self.post(RUNS, {}).data["status"], "completed")

    def test_permission_revoked_before_execution(self):
        run = analysis.create_run(self.plugin, self.other_user())
        analysis.execute_run(run.pk)
        run.refresh_from_db()
        self.assertEqual(run.status, "failed")
        self.assertIn("permission", run.error_message)

    def test_repeated_delivery(self):
        run = analysis.create_run(self.plugin, self.user)
        analysis.execute_run(run.pk)
        analysis.execute_run(run.pk)
        run.refresh_from_db()
        self.assertEqual(run.status, "completed")
        self.assertEqual(run.results.count(), 3)

        # A worker stopped part way through the run
        models.InventoryAnalysisRun.objects.filter(pk=run.pk).update(status="running")
        analysis.execute_run(run.pk)
        run.refresh_from_db()
        self.assertEqual(run.status, "failed")

    def test_worker(self):
        """The task is queued, rather than executed, if a worker is running."""
        with (
            mock.patch("InvenTree.status.is_worker_running", return_value=True),
            mock.patch("django_q.tasks.AsyncTask") as task,
        ):
            run = self.post(RUNS, {}).data
        self.assertEqual(run["status"], "pending")
        self.assertEqual(task.call_args.args, (analysis.TASK_NAME, run["id"]))

    def test_options(self):
        data = self.options(RUNS, expected_code=200).data
        self.assertIn("name", data)
