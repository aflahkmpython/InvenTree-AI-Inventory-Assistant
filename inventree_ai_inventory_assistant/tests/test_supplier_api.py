"""Tests for supplier suggestions in the results of analysis runs."""

from decimal import Decimal

from djmoney.contrib.exchange.models import ExchangeBackend, Rate
from djmoney.money import Money

from common.settings import set_global_setting
from company.models import Company, SupplierPart, SupplierPriceBreak
from order.models import PurchaseOrder, PurchaseOrderLineItem
from order.status_codes import PurchaseOrderStatus
from part.models import Part
from stock.models import StockItem

from .base import PluginTestCase

RUNS = "/plugin/ai-inventory-assistant/api/v1/analysis-runs/"
SUPPLIER_FIELDS = (
    "suggested_supplier_id",
    "suggested_supplier_name",
    "suggested_supplier_part_sku",
    "price_source",
    "unit_price",
    "total_price",
    "currency",
    "currency_conversion_failed",
)


class SupplierSuggestionTest(PluginTestCase):
    roles = ["part.view", "stock.view", "purchase_order.view"]

    def setUp(self):
        super().setUp()
        self.plugin.set_setting("FORECASTING_ENABLED", True)
        set_global_setting("INVENTREE_DEFAULT_CURRENCY", "USD")
        # 48 are required
        self.part = self.add_part("Resistor")

    def add_part(self, name, **kwargs):
        part = Part.objects.create(name=name, description="Test part", minimum_stock=50, **kwargs)
        StockItem.objects.create(part=part, quantity=2)
        return part

    def supply(self, name, breaks=None, currency="USD", part=None, **kwargs):
        supplier, _ = Company.objects.get_or_create(name=name, is_supplier=True)
        supplier_part = SupplierPart.objects.create(
            part=part or self.part, supplier=supplier, SKU=f"{name}-1", **kwargs
        )
        for quantity, price in (breaks or {}).items():
            SupplierPriceBreak.objects.create(
                part=supplier_part, quantity=quantity, price=Money(price, currency)
            )
        return supplier_part

    def purchase(self, supplier_part, price, status=PurchaseOrderStatus.COMPLETE):
        order = PurchaseOrder.objects.create(
            supplier=supplier_part.supplier, reference=f"PO-{9000 + PurchaseOrder.objects.count()}"
        )
        PurchaseOrderLineItem.objects.create(
            order=order, part=supplier_part, quantity=1, received=1, purchase_price=Money(price, "USD")
        )
        PurchaseOrder.objects.filter(pk=order.pk).update(status=status.value)

    def results(self, **filters):
        run = self.post(RUNS, {}).data
        self.assertEqual(run["status"], "completed", run)
        rows = self.get(f"{RUNS}{run['id']}/results/", filters).data["results"]
        return {row["part_name"]: row for row in rows}

    def check(self, name, quantity, source, unit=None, total=None, currency=None, failed=None):
        row = self.results()["Resistor"]
        self.assertEqual(row["recommended_action"], "purchase")
        self.assertEqual(float(row["recommended_order_quantity"]), quantity)
        self.assertEqual(row["suggested_supplier_name"], name)
        self.assertEqual(row["suggested_supplier_part_sku"], name and f"{name}-1")
        supplier = Company.objects.filter(name=name).first()
        self.assertEqual(row["suggested_supplier_id"], supplier and supplier.pk)
        self.assertEqual(row["price_source"], source)
        for field, expected in (("unit_price", unit), ("total_price", total)):
            self.assertEqual(row[field] and float(row[field]), expected)
        self.assertEqual(row["currency"], currency)
        self.assertIs(row["currency_conversion_failed"], failed)

    def test_price_breaks(self):
        self.supply("Acme", {1: 3, 100: 1})
        self.supply("Bolt", {1: 4, 40: 2})
        self.check("Bolt", 48, "price_break", 2, 96, "USD", False)

    def test_pack_size_changes_cheapest(self):
        # Cheaper for each unit, but 100 must be bought
        self.supply("Acme", {1: 100}, pack_quantity="100")
        self.supply("Bolt", {1: 15}, pack_quantity="10")
        self.check("Bolt", 50, "price_break", 1.5, 75, "USD", False)

    def test_last_purchase(self):
        self.purchase(self.supply("Acme", pack_quantity="10"), 30)
        bolt = self.supply("Bolt")
        self.purchase(bolt, 2)
        self.purchase(bolt, 1, PurchaseOrderStatus.CANCELLED)
        self.check("Bolt", 48, "last_purchase", 2, 96, "USD", False)

    def test_default_supplier(self):
        self.supply("Acme")
        self.supply("Bolt", primary=True, pack_quantity="10")
        self.check("Bolt", 50, "default_supplier")

    def test_no_suppliers(self):
        self.check(None, 48, None)

    def test_inactive_supplier_part(self):
        self.supply("Acme", {1: 1}, active=False)
        self.check(None, 48, None)
        self.supply("Bolt", {1: 5})
        self.check("Bolt", 48, "price_break", 5, 240, "USD", False)

    def test_mixed_currencies(self):
        backend = ExchangeBackend.objects.create(name="InvenTreeExchange", base_currency="USD")
        Rate.objects.create(currency="EUR", value=Decimal("0.5"), backend=backend)
        self.supply("Acme", {1: 3}, "EUR")
        bolt = self.supply("Bolt", {1: 7})
        # 3 EUR is 6 USD
        self.check("Acme", 48, "price_break", 6, 288, "USD", False)
        SupplierPriceBreak.objects.filter(part=bolt).update(price=5)
        self.check("Bolt", 48, "price_break", 5, 240, "USD", False)

    def test_currency_conversion_not_possible(self):
        self.supply("Acme", {1: 3}, "GBP")
        self.check("Acme", 48, "price_break", 3, 144, "GBP", True)
        self.supply("Bolt", {1: 5})
        self.check("Bolt", 48, "price_break", 5, 240, "USD", True)

    def test_only_purchases(self):
        self.supply("Acme", {1: 1})
        Part.objects.filter(pk=self.part.pk).update(assembly=True, purchaseable=False)
        row = self.results()["Resistor"]
        self.assertEqual(row["recommended_action"], "build")
        self.assertEqual({row[field] for field in SUPPLIER_FIELDS}, {None})

        Part.objects.filter(pk=self.part.pk).update(assembly=False, purchaseable=True)
        StockItem.objects.filter(part=self.part).update(quantity=500)
        row = self.results()["Resistor"]
        self.assertIsNone(row["recommended_action"])
        self.assertEqual({row[field] for field in SUPPLIER_FIELDS}, {None})

    def test_supplier_filter(self):
        acme = self.supply("Acme", {1: 1}).supplier
        bolt = self.supply("Bolt", {1: 1}, part=self.add_part("Capacitor")).supplier
        self.add_part("Inductor")
        self.assertEqual(len(self.results()), 3)
        self.assertEqual(list(self.results(supplier=acme.pk)), ["Resistor"])
        self.assertEqual(list(self.results(supplier=bolt.pk, needs_ordering="true")), ["Capacitor"])
        self.assertEqual(self.results(supplier=10**30), {})

        run = self.post(RUNS, {}).data
        self.get(f"{RUNS}{run['id']}/results/", {"supplier": "acme"}, expected_code=400)

    def test_no_orders_are_created(self):
        self.supply("Acme", {1: 1})
        self.results()
        self.assertFalse(PurchaseOrder.objects.exists())


class SupplierPermissionTest(SupplierSuggestionTest):
    """The same suggestions, for a user who may not view purchase orders."""

    roles = ["part.view", "stock.view"]

    def check(self, name, quantity, *args):
        row = self.results()["Resistor"]
        self.assertEqual(float(row["recommended_order_quantity"]), quantity)
        self.assertEqual({row[field] for field in SUPPLIER_FIELDS}, {None})

    def test_supplier_filter(self):
        supplier = self.supply("Acme", {1: 1}).supplier
        run = self.post(RUNS, {}).data
        self.get(f"{RUNS}{run['id']}/results/")
        self.get(f"{RUNS}{run['id']}/results/", {"supplier": supplier.pk}, expected_code=403)
