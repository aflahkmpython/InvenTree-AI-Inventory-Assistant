"""Tests for purchasing reports."""

import csv
import io
from decimal import Decimal

from django.contrib.auth import get_user_model

from djmoney.contrib.exchange.models import ExchangeBackend, Rate

from order.models import PurchaseOrder
from part.models import Part

from .. import models
from .base import PurchasingTestCase

RUNS = "/plugin/ai-inventory-assistant/api/v1/analysis-runs/"


class PurchasingReportTest(PurchasingTestCase):
    def start(self):
        return self.post(RUNS, {}).data["id"]

    def url(self, run):
        return f"{RUNS}{run}/purchasing-report/"

    def report(self):
        return self.get(self.url(self.start())).data

    def csv_report(self, run):
        response = self.get(self.url(run), {"format": "csv"})
        return response, list(csv.DictReader(io.StringIO(response.content.decode("utf-8"))))

    @staticmethod
    def amount(value):
        """Amounts are strings, as in the results of a run."""
        assert value is None or isinstance(value, str), value
        return None if value is None else float(value)

    def check_total(self, total, expected, missing=0, failed=False):
        self.assertEqual(self.amount(total["total"]), expected)
        self.assertEqual(total["lines_not_in_total"], missing)
        self.assertIs(total["currency_conversion_failed"], failed)

    def test_grouping_and_totals(self):
        capacitor, inductor = self.add_part("Capacitor", IPN="C-1"), self.add_part("Inductor")
        # 48 of each are required
        self.supply("bolt", {1: 2})
        self.supply("Acme", {1: "0.5"}, part=inductor)
        self.supply("Acme", {1: 10}, part=capacitor, pack_quantity="10")

        run = self.start()
        report = self.get(self.url(run)).data
        self.assertEqual((report["run_id"], report["currency"]), (run, "USD"))
        self.assertEqual([group["supplier_name"] for group in report["suppliers"]], ["Acme", "bolt"])

        acme, bolt = report["suppliers"]
        self.assertEqual([line["part_name"] for line in acme["lines"]], ["Capacitor", "Inductor"])
        line = acme["lines"][0]
        self.assertEqual((line["part_id"], line["part_ipn"]), (capacitor.pk, "C-1"))
        self.assertEqual(line["supplier_part_sku"], "Acme-1")
        self.assertEqual(
            (line["quantity"], line["unit_price"], line["line_total"]),
            ("50.000000", "1.000000", "50.000000"),
        )
        self.assertIn("order_by_date", line)
        self.check_total(acme["subtotal"], 74)
        self.check_total(bolt["subtotal"], 96)
        self.check_total(report["grand_total"], 170)
        self.assertFalse(PurchaseOrder.objects.exists())

    def test_only_parts_which_need_ordering(self):
        self.supply("Acme", {1: 2})
        self.add_part("Board", assembly=True, purchaseable=False)
        later = self.add_part("Later")
        run = self.start()
        # Recommended, but not yet due
        models.InventoryAnalysisResult.objects.filter(run=run, part_id=later.pk).update(needs_ordering=False)
        report = self.get(self.url(run)).data
        self.assertEqual(
            [line["part_name"] for group in report["suppliers"] for line in group["lines"]], ["Resistor"]
        )

    def test_no_supplier(self):
        self.add_part("Capacitor")
        self.supply("Zeta", {1: 2})
        report = self.report()
        self.assertEqual(
            [(group["supplier_id"] is None, group["supplier_name"]) for group in report["suppliers"]],
            [(False, "Zeta"), (True, "No supplier")],
        )
        line = report["suppliers"][1]["lines"][0]
        self.assertEqual(
            (line["part_name"], line["quantity"], line["line_total"]), ("Capacitor", "48.000000", None)
        )
        self.check_total(report["suppliers"][1]["subtotal"], None, missing=1)
        self.check_total(report["grand_total"], 96, missing=1)

    def test_supplier_without_price(self):
        self.supply("Acme")
        self.supply("Acme", {1: 1}, part=self.add_part("Capacitor"))
        self.check_total(self.report()["suppliers"][0]["subtotal"], 48, missing=1)

    def test_nothing_to_order(self):
        Part.objects.update(active=False)
        report = self.report()
        self.assertEqual(report["suppliers"], [])
        self.check_total(report["grand_total"], 0)

    def test_mixed_currencies(self):
        self.supply("Acme", {1: 2}, "EUR")
        self.supply("Acme", {1: 1}, part=self.add_part("Capacitor"))
        run = self.start()
        report = self.get(self.url(run)).data
        # There is no exchange rate, so the line in EUR is not included
        line = report["suppliers"][0]["lines"][1]
        self.assertEqual((line["currency"], line["line_total"]), ("EUR", "96.000000"))
        self.check_total(report["suppliers"][0]["subtotal"], 48, missing=1, failed=True)
        self.check_total(report["grand_total"], 48, missing=1, failed=True)

        # The same run can be totalled once there is an exchange rate
        backend = ExchangeBackend.objects.create(name="InvenTreeExchange", base_currency="USD")
        Rate.objects.create(currency="EUR", value=Decimal("0.5"), backend=backend)
        total = self.get(self.url(run)).data["grand_total"]
        self.assertEqual((total["total"], total["lines_not_in_total"]), ("240.000000", 0))

        # If it exists when the analysis is run, then there is nothing to flag
        self.check_total(self.report()["grand_total"], 48 + 192)

    def test_csv(self):
        self.supply("Acme, Inc.", {1: "1.5"})
        self.add_part("=1+1", IPN="µ-1")
        run = self.start()
        response, rows = self.csv_report(run)

        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        run_date = self.get(self.url(run)).data["run_date"]
        self.assertEqual(
            response["Content-Disposition"],
            f'attachment; filename="purchasing-report-run-{run}-{run_date}.csv"',
        )

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["supplier_name"], "Acme, Inc.")
        self.assertEqual(rows[0]["supplier_part_sku"], "Acme, Inc.-1")
        self.assertEqual(rows[0]["part_name"], "Resistor")
        self.assertEqual(
            (rows[0]["quantity"], rows[0]["unit_price"], rows[0]["line_total"], rows[0]["currency"]),
            ("48", "1.5", "72", "USD"),
        )
        # A name which looks like a formula is escaped
        self.assertEqual((rows[1]["part_name"], rows[1]["part_ipn"]), ("'=1+1", "µ-1"))
        self.assertEqual((rows[1]["supplier_name"], rows[1]["supplier_id"]), ("No supplier", ""))
        self.assertEqual(rows[1]["line_total"], "")

    def test_report_is_not_available(self):
        self.plugin.set_setting("FORECASTING_ENABLED", False)
        run = self.start()
        for params in ({}, {"format": "csv"}):
            response = self.get(self.url(run), params, expected_code=409)
            self.assertEqual(response["Content-Type"], "application/json")
            self.assertIn("Forecasting", response.json()["detail"])

        models.InventoryAnalysisRun.objects.filter(pk=run).update(status="running")
        self.assertIn("running", self.get(self.url(run), expected_code=409).json()["detail"])

    def test_permissions(self):
        run = self.start()
        other = get_user_model().objects.create_user("other", "other@example.org", "password")
        other.groups.add(self.group)
        self.client.force_login(other)
        self.get(self.url(run), expected_code=404)
        self.client.logout()
        self.get(self.url(run), expected_code=401)


class PurchasingReportPermissionTest(PurchasingTestCase):
    roles = ["part.view", "stock.view"]

    def test_purchase_order_role_is_required(self):
        run = self.post(RUNS, {}).data["id"]
        self.get(f"{RUNS}{run}/results/")
        for params in ({}, {"format": "csv"}):
            self.get(f"{RUNS}{run}/purchasing-report/", params, expected_code=403)


class StockPermissionTest(PurchasingTestCase):
    roles = ["part.view", "purchase_order.view"]

    def test_stock_role_is_required(self):
        self.get(f"{RUNS}1/purchasing-report/", expected_code=403)
