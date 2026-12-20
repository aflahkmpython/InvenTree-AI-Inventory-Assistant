"""Tests for the additions to the web interface, and for the parts of the API which only it uses."""

from django.contrib.auth import get_user_model

from common.settings import set_global_setting
from InvenTree.helpers import current_date
from part.models import Part

from .. import models
from .base import PluginTestCase, PurchasingTestCase

FEATURES = "/api/plugins/ui/features/"
BASE = "/plugin/ai-inventory-assistant/api/v1/"
RUNS = BASE + "analysis-runs/"


class FeatureTestCase(PluginTestCase):
    roles = []

    def setUp(self):
        super().setUp()
        set_global_setting("ENABLE_PLUGINS_INTERFACE", True)

    def features(self, feature_type, **params):
        features = self.get(f"{FEATURES}{feature_type}/", params).data
        return [feature for feature in features if feature["plugin_name"] == self.plugin.SLUG]

    def part_panels(self):
        return self.features("panel", target_model="part", target_id=1)

    def check_nothing_shown(self):
        self.assertEqual(self.part_panels(), [])
        for feature_type in ("dashboard", "route", "navigation"):
            self.assertEqual(self.features(feature_type), [], feature_type)


class FeaturesTest(FeatureTestCase):
    """Purchase orders need not be visible: the API withholds supplier data."""

    roles = ["part.view", "stock.view"]

    def test_dashboard_item(self):
        (item,) = self.features("dashboard")
        self.assertEqual(item["title"], "Inventory Assistant")
        self.assertTrue(item["source"].endswith(":renderDashboardItem"), item["source"])

    def test_page(self):
        (page,) = self.features("route")
        self.assertEqual(page["title"], "AI Inventory Assistant")
        self.assertTrue(page["source"].endswith(":renderPage"), page["source"])
        # The tab in the header opens the page
        (tab,) = self.features("navigation")
        self.assertEqual(tab["options"]["url"], f"/plugin/{self.plugin.SLUG}/{page['options']['path']}")

    def test_panel(self):
        (panel,) = self.part_panels()
        self.assertEqual(panel["title"], "Stock Forecast")
        self.assertTrue(panel["source"].endswith(":renderPanel"), panel["source"])

        # Only shown for a single part
        self.assertEqual(self.features("panel", target_model="part"), [])
        self.assertEqual(self.features("panel", target_model="stockitem", target_id=1), [])
        self.assertEqual(self.features("panel", target_model="partcategory", target_id=1), [])

    def test_interface_disabled(self):
        set_global_setting("ENABLE_PLUGINS_INTERFACE", False)
        self.check_nothing_shown()

    def test_superuser(self):
        self.client.force_login(
            get_user_model().objects.create_superuser("admin2", "admin2@example.org", "password")
        )
        self.assertEqual(len(self.part_panels()), 1)
        for feature_type in ("dashboard", "route", "navigation"):
            self.assertEqual(len(self.features(feature_type)), 1, feature_type)


class NoRolesTest(FeatureTestCase):
    def test_nothing_shown(self):
        self.check_nothing_shown()


class PartOnlyTest(FeatureTestCase):
    roles = ["part.view", "purchase_order.view"]

    def test_nothing_shown(self):
        self.check_nothing_shown()


class StockOnlyTest(FeatureTestCase):
    roles = ["stock.view", "purchase_order.view"]

    def test_nothing_shown(self):
        self.check_nothing_shown()


class InterfaceAPITest(PurchasingTestCase):
    def setUp(self):
        super().setUp()
        self.supply("Acme", {1: 2})
        self.url = f"{BASE}parts/{self.part.pk}/latest-result/"

    def run_analysis(self):
        run = self.post(RUNS, {}).data
        self.assertEqual(run["status"], "completed", run)
        return run

    def names(self, run, **params):
        return [row["part_name"] for row in self.get(f"{RUNS}{run['id']}/results/", params).data["results"]]

    def test_latest_result(self):
        self.assertEqual(self.get(self.url).data, {"run": None, "result": None})

        self.run_analysis()
        latest = self.run_analysis()
        # Runs which did not complete have no usable results
        models.InventoryAnalysisRun.objects.create(
            created_by=self.user, status=models.InventoryAnalysisRun.Status.FAILED
        )
        data = self.get(self.url).data
        self.assertEqual(data["run"]["id"], latest["id"])
        self.assertEqual(data["result"]["part_id"], self.part.pk)
        self.assertEqual(data["result"]["suggested_supplier_name"], "Acme")

        # Another part
        self.assertIsNone(self.get(f"{BASE}parts/{self.part.pk + 1000}/latest-result/").data["result"])

    def test_latest_result_permissions(self):
        self.assertIs(self.get(BASE + "status/").data["can_view_suppliers"], True)
        run = self.run_analysis()

        self.clearRoles()
        self.assignRole("part.view")
        self.get(self.url, expected_code=403)

        self.assignRole("stock.view")
        data = self.get(self.url).data
        self.assertEqual(data["run"]["id"], run["id"])
        self.assertTrue(data["result"]["needs_ordering"])
        for field in ("suggested_supplier_id", "suggested_supplier_name", "unit_price", "total_price"):
            self.assertIsNone(data["result"][field], field)
        self.assertIs(self.get(BASE + "status/").data["can_view_suppliers"], False)

        # Runs of other users are only visible to staff, as in the list of runs
        models.InventoryAnalysisRun.objects.update(
            created_by=get_user_model().objects.create_user("other", "other@example.org", "password")
        )
        self.assertEqual(self.get(self.url).data["run"]["id"], run["id"])
        get_user_model().objects.filter(pk=self.user.pk).update(is_staff=False)
        self.assertEqual(self.get(self.url).data, {"run": None, "result": None})

        self.client.logout()
        self.get(self.url, expected_code=401)

    def test_run_filter(self):
        run = self.run_analysis()
        models.InventoryAnalysisRun.objects.create(
            created_by=self.user, status=models.InventoryAnalysisRun.Status.FAILED
        )
        self.assertEqual(self.get(RUNS).data["count"], 2)
        rows = self.get(RUNS, {"status": "completed", "limit": 1}).data["results"]
        self.assertEqual([row["id"] for row in rows], [run["id"]])
        self.get(RUNS, {"status": "unknown"}, expected_code=400)

    def test_table(self):
        self.add_part("Capacitor", IPN="C-100N")
        Part.objects.create(name="Assembly", description="Test part", assembly=True, minimum_stock=5)
        Part.objects.create(name="Unused", description="Test part")
        run = self.run_analysis()

        # Pages, as requested by the tables of InvenTree
        everything = self.names(run)
        self.assertEqual(len(everything), 4)
        self.assertEqual(self.names(run, limit=3, offset=0), everything[:3])
        self.assertEqual(self.names(run, limit=3, offset=3), everything[3:])
        self.assertEqual(self.get(f"{RUNS}{run['id']}/results/", {"limit": 1}).data["count"], 4)
        # The other style of pages still works
        self.assertEqual(self.names(run, page=2, page_size=3), everything[3:])

        # Order
        names = ["Assembly", "Capacitor", "Resistor", "Unused"]
        self.assertEqual(self.names(run, ordering="part_name"), names)
        self.assertEqual(self.names(run, ordering="-part_name"), names[::-1])
        # Others are ignored, and those of supplier data would disclose it
        for ordering in ("total_price", "suggested_supplier_name", "run__created_by", "unknown"):
            self.assertEqual(self.names(run, ordering=ordering), everything)

        # Search
        self.assertEqual(self.names(run, search="resis"), ["Resistor"])
        self.assertEqual(self.names(run, search="c-100"), ["Capacitor"])
        self.assertEqual(self.names(run, search="nothing"), [])

        # Filters
        self.assertEqual(self.names(run, needs_building="true"), ["Assembly"])
        self.assertNotIn("Assembly", self.names(run, needs_building="false"))
        self.assertNotIn("Assembly", self.names(run, needs_ordering="true"))

    def test_order_with_missing_values(self):
        """Parts without a value come last, in both directions."""
        self.add_part("Capacitor")
        run = self.run_analysis()
        models.InventoryAnalysisResult.objects.filter(run_id=run["id"]).update(order_by_date=None)
        models.InventoryAnalysisResult.objects.filter(run_id=run["id"], part_name="Resistor").update(
            order_by_date=current_date()
        )
        for ordering in ("order_by_date", "-order_by_date"):
            self.assertEqual(self.names(run, ordering=ordering), ["Resistor", "Capacitor"])
