"""Tests for reading stock levels and usage, against real InvenTree stock operations."""

from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from djmoney.contrib.exchange.models import ExchangeBackend, Rate
from djmoney.money import Money

from audit.models import AuditLogEntry
from build.models import Build, BuildItem
from build.status_codes import BuildStatus
from company.models import Company, SupplierPart, SupplierPriceBreak
from InvenTree.unit_test import InvenTreeTestCase
from order.models import PurchaseOrder, PurchaseOrderLineItem
from order.status_codes import PurchaseOrderStatus
from part.models import BomItem, Part
from stock.models import StockItem, StockLocation

from .. import inventory_service as service
from ..suppliers import Price, Quote


class InventoryServiceTest(InvenTreeTestCase):
    superuser = True

    def setUp(self):
        super().setUp()
        self.part = Part.objects.create(name="Resistor", description="Test part", salable=True)
        self.location = StockLocation.objects.create(name="Shelf")
        self.item = self.add_stock(self.part, 100)

    def add_stock(self, part, quantity, **kwargs):
        return StockItem.objects.create(part=part, quantity=quantity, location=self.location, **kwargs)

    def usage(self, part=None, days=90):
        now = timezone.now()
        usage = service.usage_by_day(now - timedelta(days=days), now)
        return sum(quantities.get((part or self.part).pk, 0) for quantities in usage.values())

    def test_removed(self):
        self.item.take_stock(30, self.user)
        self.item.take_stock(Decimal("2.5"), self.user)
        self.assertEqual(self.usage(), Decimal("32.5"))

    def test_removed_until_deleted(self):
        item = self.add_stock(self.part, 5, delete_on_deplete=True)
        item.take_stock(5, self.user)
        self.assertFalse(StockItem.objects.filter(pk=item.pk).exists())
        self.assertEqual(self.usage(), 5)

    def test_sent_to_customer(self):
        customer = Company.objects.create(name="Customer", is_customer=True)
        # Part of an item (which is split), and then all of the remainder
        self.item.allocateToCustomer(customer, quantity=10, user=self.user)
        self.assertEqual(self.usage(), 10)
        self.item.refresh_from_db()
        self.item.allocateToCustomer(customer, user=self.user)
        self.assertEqual(self.usage(), 100)

    def test_installed(self):
        assembly = Part.objects.create(name="Board", description="Test part", assembly=True)
        self.add_stock(assembly, 1).installStockItem(self.item, 4, self.user, "")
        self.assertEqual(self.usage(), 4)

    def test_consumed_by_build(self):
        assembly = Part.objects.create(name="Board", description="Test part", assembly=True)
        self.part.component = True
        self.part.save()
        BomItem.objects.create(part=assembly, sub_part=self.part, quantity=2)
        build = Build.objects.create(part=assembly, quantity=10, reference="BO-9999")
        line = build.build_lines.get()
        whole = self.add_stock(self.part, 5)
        # Part of one item (which is split), and all of another
        BuildItem.objects.create(build_line=line, stock_item=self.item, quantity=15)
        BuildItem.objects.create(build_line=line, stock_item=whole, quantity=5)
        build.complete_allocations(build.allocated_stock, user=self.user)
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 85)
        self.assertEqual(self.usage(), 20)

    def test_not_usage(self):
        other = StockLocation.objects.create(name="Other")
        self.item.add_stock(5, self.user)
        self.item.splitStock(20, other, self.user)
        self.item.refresh_from_db()
        self.item.stocktake(50, self.user)
        self.item.move(other, "", self.user)
        self.assertEqual(self.usage(), 0)

    def test_old_usage(self):
        self.item.take_stock(30, self.user)
        AuditLogEntry.objects.update(timestamp=timezone.now() - timedelta(days=60))
        self.assertEqual(self.usage(days=90), 30)
        self.assertEqual(self.usage(days=30), 0)

    def test_usage_by_day(self):
        now = timezone.now()
        for days, quantity in [(0, 1), (0, 2), (5, 4)]:
            self.item.take_stock(quantity, self.user)
            AuditLogEntry.objects.filter(pk=AuditLogEntry.objects.latest("pk").pk).update(
                timestamp=now - timedelta(days=days, hours=1)
            )
        usage = service.usage_by_day(now - timedelta(days=90), now)
        self.assertEqual(usage, {0: {self.part.pk: 3}, 5: {self.part.pk: 4}})

    def test_used_quantity(self):
        consumed, removed = 57, 12
        for event, removed_delta, delta, change, expected in [
            # Newly split stock: the quantity is recorded as a field change only
            (consumed, None, None, [None, "7.5"], Decimal("7.5")),
            (consumed, None, 3, None, 3),
            (consumed, None, None, None, 0),
            # Not a list of [old, new]
            (consumed, None, None, "75", 0),
            (consumed, None, None, [], 0),
            # The 'quantity' delta is the quantity which remains
            (removed, 6.0, 4, ["10", "4"], 6),
            (removed, None, 4, ["10", "4"], 0),
            (removed, "invalid", None, None, 0),
            (removed, "NaN", None, None, 0),
            (removed, -2, None, None, 0),
            (removed, {"nested": 1}, None, None, 0),
        ]:
            with self.subTest(event=event, removed=removed_delta, delta=delta, change=change):
                self.assertEqual(service.used_quantity(event, removed_delta, delta, change), expected)

    def test_unexpected_audit_data(self):
        """Entries which were not recorded as expected count as no usage, but do not fail."""
        self.item.take_stock(5, self.user)
        entry = AuditLogEntry.objects.latest("pk")
        for changes, data in [
            (None, None),
            ({"quantity": "95"}, {"deltas": "removed"}),
            ({"quantity": None}, {"deltas": {"removed": None}}),
            ([1, 2], [1, 2]),
        ]:
            with self.subTest(changes=changes, data=data):
                AuditLogEntry.objects.filter(pk=entry.pk).update(changes=changes, additional_data=data)
                self.assertEqual(self.usage(), 0)

    def add_supplier_part(self, part=None, sku="SKU", **kwargs):
        supplier, _ = Company.objects.get_or_create(name="Supplier", is_supplier=True)
        return SupplierPart.objects.create(part=part or self.part, supplier=supplier, SKU=sku, **kwargs)

    def test_incoming(self):
        single = self.add_supplier_part()
        pack = self.add_supplier_part(sku="PACK", pack_quantity="10")

        for number, (status, supplier_part, quantity, received) in enumerate([
            (PurchaseOrderStatus.PENDING, single, 3, 0),
            (PurchaseOrderStatus.PLACED, pack, 5, 2),
            (PurchaseOrderStatus.ON_HOLD, single, 1, 0),
            # Received in full, or more than was ordered
            (PurchaseOrderStatus.PLACED, single, 4, 4),
            (PurchaseOrderStatus.PLACED, single, 4, 9),
            # Not open
            (PurchaseOrderStatus.COMPLETE, single, 100, 0),
            (PurchaseOrderStatus.CANCELLED, single, 100, 0),
        ]):
            order = PurchaseOrder.objects.create(supplier=single.supplier, reference=f"PO-{9000 + number}")
            PurchaseOrderLineItem.objects.create(
                order=order, part=supplier_part, quantity=quantity, received=received
            )
            # Lines cannot be added to an order which is already closed
            PurchaseOrder.objects.filter(pk=order.pk).update(status=status.value)

        self.assertEqual(service.incoming_by_part(), {self.part.pk: 34})
        self.assertEqual(self.part.on_order, 34)

    def test_incoming_builds(self):
        template = Part.objects.create(
            name="Board", description="Test part", assembly=True, is_template=True
        )
        board = Part.objects.create(
            name="Board A", description="Test part", assembly=True, variant_of=template
        )
        self.assertEqual(service.incoming_by_build(), {})

        for number, (status, quantity, completed) in enumerate([
            (BuildStatus.PENDING, 1, 0),
            (BuildStatus.PRODUCTION, 10, 4),
            (BuildStatus.ON_HOLD, 20, 0),
            # More completed than was ordered
            (BuildStatus.PRODUCTION, 5, 9),
            # Not open
            (BuildStatus.CANCELLED, 100, 0),
            (BuildStatus.COMPLETE, 100, 50),
        ]):
            build = Build.objects.create(part=board, quantity=quantity, reference=f"BO-{9000 + number}")
            Build.objects.filter(pk=build.pk).update(status=status.value, completed=completed)

        builds = service.incoming_by_build()
        self.assertEqual(builds, {board.pk: 27})

        # As for stock, a template includes its variants
        totals = service.include_variants(builds, service.variant_parents())
        self.assertEqual(totals, {board.pk: 27, template.pk: 27})
        self.assertEqual(template.quantity_being_built, 27)

    def offers(self, part=None):
        return service.supplier_offers().get((part or self.part).pk, [])

    def test_supplier_offers(self):
        self.assertEqual(service.supplier_offers(), {})
        self.assertEqual(service.parts_with_suppliers(), set())
        first = self.add_supplier_part(pack_quantity="25", multiple=4, base_cost=3)
        SupplierPriceBreak.objects.create(part=first, quantity=1, price=Money(5, "EUR"))
        second = self.add_supplier_part(sku="OTHER")

        offers = self.offers()
        self.assertEqual([offer.sku for offer in offers], ["SKU", "OTHER"])
        self.assertEqual(offers[0].supplier_id, first.supplier_id)
        self.assertEqual(offers[0].supplier_name, "Supplier")
        self.assertEqual((offers[0].pack_quantity, offers[0].multiple, offers[0].base_cost), (25, 4, 3))
        self.assertEqual(offers[0].price_breaks, ((1, Price(Decimal(5), "EUR")),))
        self.assertEqual(offers[0].order_quantity(Decimal(1)), 100)
        self.assertEqual([offer.is_default for offer in offers], [True, False])
        self.assertEqual(offers[1].price_breaks, ())
        self.assertEqual(service.parts_with_suppliers(), {self.part.pk})

        # Inactive supplier parts, and the parts of inactive suppliers, are ignored
        SupplierPart.objects.filter(pk=second.pk).update(active=False)
        self.assertEqual([offer.sku for offer in self.offers()], ["SKU"])
        Company.objects.filter(pk=first.supplier_id).update(active=False)
        self.assertEqual(self.offers(), [])

    def test_pack_quantity_units(self):
        wire = Part.objects.create(name="Wire", description="Test part", units="m")
        self.add_supplier_part(part=wire, pack_quantity="100 ft")
        self.assertAlmostEqual(self.offers(wire)[0].pack_quantity, Decimal("30.48"))

    def test_total_price_matches_inventree(self):
        part = self.add_supplier_part(pack_quantity="10", multiple=3, base_cost=7)
        for quantity, price in [(5, 9), (10, 8), (50, 6)]:
            SupplierPriceBreak.objects.create(part=part, quantity=quantity, price=Money(price, "USD"))
        for required in (1, 60, 61, 100, 480, 2000):
            with self.subTest(required=required):
                offer = self.offers()[0]
                packs = offer.packs(Decimal(required))
                quote = Quote.create(offer, offer.break_price(packs), Decimal(required))
                self.assertEqual(quote.total_price, part.get_price(int(packs), currency="USD"))

    def test_last_purchase(self):
        part = self.add_supplier_part()
        today = date(2026, 1, 31)
        for number, (status, days_ago, price) in enumerate([
            (PurchaseOrderStatus.COMPLETE, 10, 4),
            # The most recently completed, although not the most recently created
            (PurchaseOrderStatus.COMPLETE, 5, 3),
            (PurchaseOrderStatus.COMPLETE, 20, 2),
            (PurchaseOrderStatus.COMPLETE, None, 8),
            # There is no price, or the order was not completed
            (PurchaseOrderStatus.COMPLETE, 1, None),
            (PurchaseOrderStatus.PLACED, 1, 1),
            (PurchaseOrderStatus.CANCELLED, 1, 1),
        ]):
            order = PurchaseOrder.objects.create(supplier=part.supplier, reference=f"PO-{9000 + number}")
            PurchaseOrderLineItem.objects.create(
                order=order, part=part, quantity=1, purchase_price=None if price is None else Money(price, "EUR")
            )
            PurchaseOrder.objects.filter(pk=order.pk).update(
                status=status.value,
                complete_date=None if days_ago is None else today - timedelta(days=days_ago),
            )
        self.assertEqual(self.offers()[0].last_purchase, Price(Decimal(3), "EUR"))

    def test_exchange_rates(self):
        get_rate = service.exchange_rates("USD")
        self.assertEqual(get_rate("USD"), 1)
        self.assertIsNone(get_rate("EUR"))

        backend = ExchangeBackend.objects.create(name="InvenTreeExchange", base_currency="USD")
        Rate.objects.create(currency="EUR", value=Decimal("0.5"), backend=backend)
        self.assertEqual(service.exchange_rates("USD")("EUR"), 2)

    def test_stock_by_part(self):
        self.add_stock(self.part, 11)
        customer = Company.objects.create(name="Customer", is_customer=True)
        self.item.allocateToCustomer(customer, quantity=10, user=self.user)
        self.assertEqual(service.stock_by_part(service.stock_items_for_user(self.user))[self.part.pk], 101)

    def test_variants_match_inventree(self):
        template = Part.objects.create(name="Template", description="Test part", is_template=True)
        middle = Part.objects.create(
            name="Middle", description="Test part", is_template=True, variant_of=template
        )
        variant = Part.objects.create(name="Variant", description="Test part", variant_of=middle)
        self.add_stock(variant, 3)
        self.add_stock(template, 4)

        totals = service.include_variants(service.stock_by_part(service.stock_items_for_user(self.user)), service.variant_parents())

        for part, expected in [(template, 7), (middle, 3), (variant, 3), (self.part, 100)]:
            self.assertEqual(totals[part.pk], expected)
            self.assertEqual(totals[part.pk], Part.objects.get(pk=part.pk).total_stock)

    def test_variant_loop(self):
        totals = service.include_variants({1: Decimal(5)}, {1: 2, 2: 1})
        self.assertEqual(totals, {1: 5, 2: 5})


class InventoryPermissionTest(InvenTreeTestCase):
    roles = ["part.view"]

    def test_purchase_order_role_required(self):
        self.assertFalse(service.can_view_purchasing(self.user))
        self.assertFalse(service.can_view_purchasing(None))
        self.assignRole("purchase_order.view")
        user = type(self.user).objects.get(pk=self.user.pk)
        self.assertTrue(service.can_view_purchasing(user))

    def test_stock_role_required(self):
        self.assertFalse(service.can_view_inventory(self.user))
        self.assertFalse(service.can_view_inventory(None))
        self.assertFalse(service.stock_items_for_user(self.user).exists())
        self.assignRole("stock.view")
        user = type(self.user).objects.get(pk=self.user.pk)
        self.assertTrue(service.can_view_inventory(user))
