"""Tests for reading stock levels and usage, against real InvenTree stock operations."""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from audit.models import AuditLogEntry
from build.models import Build, BuildItem
from company.models import Company
from InvenTree.unit_test import InvenTreeTestCase
from part.models import BomItem, Part
from stock.models import StockItem, StockLocation

from .. import inventory_service as service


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
        usage = service.usage_by_part(timezone.now() - timedelta(days=days))
        return usage.get((part or self.part).pk, 0)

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

    def test_used_quantity(self):
        consumed, removed = 57, 12
        for event, changes, data, expected in [
            # Newly split stock: the quantity is recorded as a field change only
            (consumed, {"quantity": [None, "7.5"]}, {"deltas": {}}, Decimal("7.5")),
            (consumed, None, {"deltas": {"quantity": 3}}, 3),
            # 'quantity' is the quantity which remains
            (removed, {"quantity": ["10", "4"]}, {"deltas": {"removed": 6.0}}, 6),
            (removed, {"quantity": ["10", "4"]}, None, 0),
            (removed, None, {"deltas": {"removed": "invalid"}}, 0),
            (removed, None, {"deltas": {"removed": "NaN"}}, 0),
        ]:
            with self.subTest(event=event, changes=changes, data=data):
                self.assertEqual(service.used_quantity(event, changes, data), expected)

    def test_stock_by_part(self):
        self.add_stock(self.part, 11)
        customer = Company.objects.create(name="Customer", is_customer=True)
        self.item.allocateToCustomer(customer, quantity=10, user=self.user)
        self.assertEqual(service.stock_by_part(self.user)[self.part.pk], 101)

    def test_variants_match_inventree(self):
        template = Part.objects.create(name="Template", description="Test part", is_template=True)
        middle = Part.objects.create(
            name="Middle", description="Test part", is_template=True, variant_of=template
        )
        variant = Part.objects.create(name="Variant", description="Test part", variant_of=middle)
        self.add_stock(variant, 3)
        self.add_stock(template, 4)

        totals = service.include_variants(service.stock_by_part(self.user), service.variant_parents())

        for part, expected in [(template, 7), (middle, 3), (variant, 3), (self.part, 100)]:
            self.assertEqual(totals[part.pk], expected)
            self.assertEqual(totals[part.pk], Part.objects.get(pk=part.pk).total_stock)

    def test_variant_loop(self):
        totals = service.include_variants({1: Decimal(5)}, {1: 2, 2: 1})
        self.assertEqual(totals, {1: 5, 2: 5})


class InventoryPermissionTest(InvenTreeTestCase):
    roles = ["part.view"]

    def test_stock_role_required(self):
        self.assertFalse(service.can_view_inventory(self.user))
        self.assertFalse(service.can_view_inventory(None))
        self.assertFalse(service.stock_items_for_user(self.user).exists())
        self.assignRole("stock.view")
        user = type(self.user).objects.get(pk=self.user.pk)
        self.assertTrue(service.can_view_inventory(user))
