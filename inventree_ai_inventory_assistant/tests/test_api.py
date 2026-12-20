"""Tests for the plugin API, and for the execution of analysis runs."""

from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone

from audit.models import AuditLogEntry
from common.models import NotificationMessage
from build.models import Build
from build.status_codes import BuildStatus
from company.models import Company, SupplierPart
from InvenTree.helpers import current_date
from order.models import PurchaseOrder, PurchaseOrderLineItem
from part.models import Part
from stock.models import StockItem

from .. import analysis, models
from .base import ANALYSIS, PluginTestCase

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
        self.assertEqual(data["default_lead_time"], 14)
        self.assertEqual(data["forecast_method"], "simple")

    def test_run(self):
        run = self.post(RUNS, {}).data
        self.assertEqual(run["status"], "completed", run)
        self.assertEqual(
            run["summary"],
            {
                "parts_analysed": 3,
                "low_stock": 1,
                "stockout_risk": 1,
                "needs_ordering": 2,
                "needs_building": 0,
                "usage_recorded": True,
            },
        )

        results = self.results(run)
        # Parts which need ordering first, then the soonest stockout
        self.assertEqual(list(results), ["Busy", "Idle", "Plenty"])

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
        self.assertEqual(list(self.results(run, stockout_risk="false")), ["Idle", "Plenty"])
        self.get(f"{RUNS}{run['id']}/results/", {"low_stock": "maybe"}, expected_code=400)

        self.assertEqual(self.get(f"{RUNS}{run['id']}/").data["id"], run["id"])
        self.assertEqual(self.get(RUNS).data["count"], 1)

    def order(self, part, quantity, **kwargs):
        """Place a purchase order for a number of packs."""
        supplier = Company.objects.create(name="Supplier", is_supplier=True)
        supplier_part = SupplierPart.objects.create(part=part, supplier=supplier, SKU="SKU", **kwargs)
        order = PurchaseOrder.objects.create(supplier=supplier, reference="PO-9999")
        PurchaseOrderLineItem.objects.create(order=order, part=supplier_part, quantity=quantity)

    def test_reorder(self):
        results = self.results(self.post(RUNS, {}).data)
        today = current_date()

        # 1 per day for 14 + 30 days, plus a minimum of 5, less 10 in stock
        busy = results["Busy"]
        self.assertEqual(float(busy["incoming_quantity"]), 0)
        self.assertEqual(busy["lead_time_days"], 14)
        self.assertEqual(float(busy["recommended_order_quantity"]), 39)
        self.assertEqual(busy["order_by_date"], str(today + timedelta(days=5 - 14)))
        self.assertTrue(busy["needs_ordering"])

        idle = results["Idle"]
        self.assertEqual(float(idle["recommended_order_quantity"]), 2)
        self.assertIsNone(idle["order_by_date"])
        self.assertTrue(idle["needs_ordering"])

        plenty = results["Plenty"]
        self.assertEqual(float(plenty["recommended_order_quantity"]), 0)
        self.assertGreater(plenty["order_by_date"], str(today))
        self.assertFalse(plenty["needs_ordering"])

    def test_reorder_rounded_to_packs(self):
        self.order(self.busy, quantity=1, pack_quantity="4", multiple=3)
        busy = self.results(self.post(RUNS, {}).data)["Busy"]
        self.assertEqual(float(busy["incoming_quantity"]), 4)
        # 35 are required, in multiples of 3 packs of 4
        self.assertEqual(float(busy["recommended_order_quantity"]), 36)

    def test_incoming_covers_demand(self):
        self.order(self.busy, quantity=39)
        run = self.post(RUNS, {}).data
        busy = self.results(run)["Busy"]
        self.assertEqual(float(busy["recommended_order_quantity"]), 0)
        self.assertFalse(busy["needs_ordering"])
        # The stockout forecast does not include incoming stock
        self.assertTrue(busy["stockout_risk"])
        self.assertEqual(run["summary"]["needs_ordering"], 1)

    def test_needs_ordering_filter(self):
        run = self.post(RUNS, {}).data
        self.assertEqual(list(self.results(run, needs_ordering="true")), ["Busy", "Idle"])
        self.assertEqual(list(self.results(run, needs_ordering="false")), ["Plenty"])
        self.assertEqual(list(self.results(run, needs_ordering="true", low_stock="true")), ["Idle"])
        self.get(f"{RUNS}{run['id']}/results/", {"needs_ordering": "maybe"}, expected_code=400)

    def add_supplier_part(self, part, **kwargs):
        supplier, _ = Company.objects.get_or_create(name="Supplier", is_supplier=True)
        return SupplierPart.objects.create(part=part, supplier=supplier, SKU=part.name, **kwargs)

    def check_action(self, action, ordering, building, quantity=6, supplier=False, stock=4, **flags):
        """Check the recommendation for a part with a minimum stock of 10."""
        part = self.add_part("Subject", stock=stock, minimum_stock=10, **flags)
        if supplier:
            self.add_supplier_part(part, pack_quantity="25")
        run = self.post(RUNS, {}).data
        result = self.results(run)["Subject"]
        self.assertEqual(result["recommended_action"], action)
        self.assertIs(result["needs_ordering"], ordering)
        self.assertIs(result["needs_building"], building)
        self.assertEqual(float(result["recommended_order_quantity"]), quantity)
        # 'Busy' and 'Idle' also need ordering
        self.assertEqual(run["summary"]["needs_ordering"], 2 + ordering)
        self.assertEqual(run["summary"]["needs_building"], int(building))

    def test_purchase_only(self):
        self.check_action("purchase", True, False, purchaseable=True, assembly=False)

    def test_assembly_only(self):
        self.check_action("build", False, True, purchaseable=False, assembly=True)

    def test_purchase_and_assembly_with_supplier(self):
        # Rounded up to a pack
        self.check_action("purchase", True, False, 25, supplier=True, purchaseable=True, assembly=True)

    def test_purchase_and_assembly_without_supplier(self):
        self.check_action("build", False, True, purchaseable=True, assembly=True)

    def test_neither_purchase_nor_assembly(self):
        self.check_action(None, False, False, purchaseable=False, assembly=False)

    def test_nothing_needed(self):
        for flags in ({"purchaseable": True}, {"purchaseable": False, "assembly": True}):
            with self.subTest(**flags):
                self.check_action(None, False, False, 0, stock=50, **flags)
                Part.objects.filter(name="Subject").update(active=False, name="Done")

    def test_action_before_it_is_due(self):
        # 1 per day, with 35 to use before reaching the minimum: not due for 21 days
        self.add_part("Later", stock=135, used=90, minimum_stock=10, purchaseable=False, assembly=True)
        run = self.post(RUNS, {}).data
        later = self.results(run)["Later"]
        self.assertEqual(later["recommended_action"], "build")
        self.assertFalse(later["needs_building"])
        self.assertEqual(later["order_by_date"], str(current_date() + timedelta(days=21)))
        self.assertEqual(run["summary"]["needs_building"], 0)

    def add_board(self, **kwargs):
        """Add a part which is built, with 4 in stock and a minimum of 10."""
        flags = {"purchaseable": False, "assembly": True, **kwargs}
        return self.add_part("Board", stock=4, minimum_stock=10, **flags)

    def add_build(self, part, quantity, status=BuildStatus.PRODUCTION):
        build = Build.objects.create(part=part, quantity=quantity, reference="BO-9999")
        Build.objects.filter(pk=build.pk).update(status=status.value)
        build.refresh_from_db()
        return build

    def check_board(self, building, quantity):
        """Check the incoming build quantity, and the quantity which is still to be built."""
        run = self.post(RUNS, {}).data
        board = self.results(run)["Board"]
        self.assertEqual(float(board["incoming_build_quantity"]), building)
        self.assertEqual(float(board["recommended_order_quantity"]), quantity)
        self.assertEqual(board["recommended_action"], "build" if quantity else None)
        self.assertIs(board["needs_building"], quantity > 0)
        self.assertEqual(run["summary"]["needs_building"], int(quantity > 0))
        return board

    def test_no_build_orders(self):
        self.add_board()
        self.check_board(building=0, quantity=6)

    def test_build_order_covers_shortage(self):
        board = self.add_board()
        build = self.add_build(board, 6)
        for status in (BuildStatus.PENDING, BuildStatus.PRODUCTION, BuildStatus.ON_HOLD):
            with self.subTest(status=status):
                Build.objects.filter(pk=build.pk).update(status=status.value)
                self.check_board(building=6, quantity=0)

    def test_build_order_covers_part_of_shortage(self):
        self.add_build(self.add_board(), 2)
        self.check_board(building=2, quantity=4)

    def test_partly_completed_build_order(self):
        build = self.add_build(self.add_board(), 5)
        output = build.create_build_output(3, user=self.user)[0]
        # An output which is in production is not yet in stock
        self.assertEqual(float(self.check_board(building=5, quantity=1)["in_stock"]), 4)

        build.complete_build_output(output, self.user)
        # Completed outputs are in stock, and are not counted twice
        self.assertEqual(float(self.check_board(building=2, quantity=1)["in_stock"]), 7)

    def test_closed_build_order(self):
        build = self.add_build(self.add_board(), 100)
        for status in (BuildStatus.CANCELLED, BuildStatus.COMPLETE):
            with self.subTest(status=status):
                Build.objects.filter(pk=build.pk).update(status=status.value)
                self.check_board(building=0, quantity=6)

    def test_build_order_delays_the_date(self):
        # 1 per day, with 5 to use before reaching the minimum, and 20 more being built
        part = self.add_part("Later", stock=105, used=90, minimum_stock=10, purchaseable=False, assembly=True)
        self.add_build(part, 20)
        later = self.results(self.post(RUNS, {}).data)["Later"]
        self.assertEqual(later["order_by_date"], str(current_date() + timedelta(days=25 - 14)))
        self.assertEqual(float(later["recommended_order_quantity"]), 44 + 10 - 15 - 20)
        self.assertFalse(later["needs_building"])

    def test_build_orders_do_not_affect_purchases(self):
        board = self.add_board(purchaseable=True)
        self.add_supplier_part(board)
        self.add_build(board, 100)
        result = self.results(self.post(RUNS, {}).data)["Board"]
        self.assertIsNone(result["incoming_build_quantity"])
        self.assertEqual(result["recommended_action"], "purchase")
        self.assertEqual(float(result["recommended_order_quantity"]), 6)

    def test_build_orders_without_forecasting(self):
        self.plugin.set_setting("FORECASTING_ENABLED", False)
        self.add_build(self.add_board(), 6)
        result = self.results(self.post(RUNS, {}).data)["Board"]
        self.assertEqual(float(result["incoming_build_quantity"]), 6)
        self.assertIsNone(result["needs_building"])

    def test_recommended_action_filter(self):
        self.add_part("Board", stock=1, purchaseable=False, assembly=True)
        run = self.post(RUNS, {}).data
        # Parts to order, then parts to build, then the rest
        self.assertEqual(list(self.results(run)), ["Busy", "Idle", "Board", "Plenty"])
        self.assertEqual(list(self.results(run, recommended_action="purchase")), ["Busy", "Idle"])
        self.assertEqual(list(self.results(run, recommended_action="build")), ["Board"])
        self.assertEqual(list(self.results(run, needs_ordering="true")), ["Busy", "Idle"])
        self.get(f"{RUNS}{run['id']}/results/", {"recommended_action": "steal"}, expected_code=400)
        # Nothing is ordered or built
        self.assertFalse(PurchaseOrder.objects.exists() or Build.objects.exists())

    def test_needs_ordering_is_first(self):
        # Runs out after 'Plenty' would with this lead time, but is already below its minimum
        self.add_part("Slow", stock=300, used=1, minimum_stock=1000)
        Part.objects.filter(pk=self.plenty.pk).update(minimum_stock=1)
        StockItem.objects.filter(part=self.plenty).update(quantity=10)
        rows = self.results(self.post(RUNS, {}).data)
        self.assertLess(rows["Plenty"]["days_until_stockout"], rows["Slow"]["days_until_stockout"])
        self.assertEqual(list(rows), ["Busy", "Slow", "Idle", "Plenty"])

    def test_lead_time(self):
        self.plugin.set_setting("DEFAULT_LEAD_TIME", 3)
        self.assertEqual(self.results(self.post(RUNS, {}).data)["Busy"]["lead_time_days"], 3)

        # 5 can be used before reaching the minimum, which takes 5 days
        busy = self.results(self.post(RUNS, {"lead_time_days": 4}).data)["Busy"]
        self.assertEqual(busy["order_by_date"], str(current_date() + timedelta(days=1)))
        self.assertFalse(busy["needs_ordering"])

    def test_weighted_average(self):
        # All of the usage was today, so it has the highest weight
        run = self.post(RUNS, {"forecast_method": "weighted"}).data
        busy = self.results(run)["Busy"]
        self.assertAlmostEqual(float(busy["average_daily_usage"]), 90 * 90 / 4095, places=5)
        self.assertEqual(float(busy["consumed"]), 90)

        AuditLogEntry.objects.update(timestamp=timezone.now() - timedelta(days=80, hours=1))
        self.plugin.set_setting("FORECAST_METHOD", "weighted")
        busy = self.results(self.post(RUNS, {}).data)["Busy"]
        self.assertAlmostEqual(float(busy["average_daily_usage"]), 90 * 10 / 4095, places=5)

    def test_overrides(self):
        run = self.post(RUNS, {"horizon_days": 5, "minimum_stock_threshold": 0}).data
        self.assertEqual(run["configuration"]["horizon_days"], 5)
        self.assertEqual(run["summary"]["low_stock"], 0)
        self.assertEqual(run["summary"]["stockout_risk"], 0)

        for data in (
            {"horizon_days": 0},
            {"history_days": 10**9},
            {"minimum_stock_threshold": -1},
            {"lead_time_days": -1},
            {"forecast_method": "magic"},
        ):
            self.post(RUNS, data, expected_code=400)

    def test_forecasting_disabled(self):
        self.plugin.set_setting("FORECASTING_ENABLED", False)
        run = self.post(RUNS, {}).data
        self.assertEqual(run["summary"]["low_stock"], 1)
        self.assertIsNone(run["summary"]["stockout_risk"])
        self.assertIsNone(self.results(run)["Busy"]["consumed"])
        self.assertIsNone(self.results(run)["Busy"]["stockout_risk"])
        self.assertIsNone(run["summary"]["needs_ordering"])
        self.assertIsNone(run["summary"]["needs_building"])
        self.assertIsNone(self.results(run)["Busy"]["needs_building"])
        self.assertIsNone(self.results(run)["Busy"]["recommended_action"])
        self.assertIsNone(self.results(run)["Busy"]["needs_ordering"])
        self.assertIsNone(self.results(run)["Busy"]["recommended_order_quantity"])
        self.assertEqual(self.results(run)["Busy"]["lead_time_days"], 14)

    def test_settings_validation(self):
        for key, value in [
            ("DEFAULT_FORECASTING_HORIZON", 0),
            ("USAGE_HISTORY_DAYS", 5000),
            ("MINIMUM_STOCK_THRESHOLD", -1),
            ("DEFAULT_LEAD_TIME", -1),
            ("FORECAST_METHOD", "magic"),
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
        with mock.patch(f"{ANALYSIS}.analyse", side_effect=ValueError("secret")):
            run = self.post(RUNS, {}).data
        self.assertEqual(run["status"], "failed")
        self.assertNotIn("secret", run["error_message"])
        self.assertIsNotNone(run["completed_at"])

    def test_notification_failure(self):
        with mock.patch(f"{ANALYSIS}.notify_user", side_effect=ValueError):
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

    def test_one_run_in_progress(self):
        """A user cannot start another run before the last one has finished, unless it has stalled."""
        Run = models.InventoryAnalysisRun
        with (
            mock.patch("InvenTree.status.is_worker_running", return_value=True),
            mock.patch("django_q.tasks.AsyncTask"),
        ):
            pending = self.post(RUNS, {}).data
            response = self.post(RUNS, {}, expected_code=409)
            self.assertIn("still in progress", str(response.data["detail"]))

            # Other users, and scheduled runs, are not affected
            other = self.other_user()
            other.groups.add(self.group)
            self.client.force_login(other)
            self.post(RUNS, {})
            self.client.force_login(self.user)
            Run.objects.filter(created_by=other).update(created_by=None)

            Run.objects.filter(pk=pending["id"]).update(status="running")
            self.post(RUNS, {}, expected_code=409)

            Run.objects.filter(pk=pending["id"]).update(created_at=timezone.now() - timedelta(minutes=6))
            self.assertEqual(self.post(RUNS, {}).data["status"], "pending")

        # Finished runs are not in progress
        Run.objects.filter(created_by=self.user).update(status="failed")
        self.assertEqual(self.post(RUNS, {}).data["status"], "completed")

    def test_options(self):
        data = self.options(RUNS, expected_code=200).data
        self.assertIn("name", data)
