"""Tests for the choice of supplier. These do not require InvenTree."""

from decimal import Decimal
from unittest import TestCase

from inventree_ai_inventory_assistant.suppliers import Offer, Price, suggest_supplier

RATES = {"USD": Decimal(1), "EUR": Decimal(2)}


def offer(pk, breaks=None, last=None, currency="USD", **kwargs):
    """Return an offer, where 'breaks' is {number of packs: price of a pack}."""
    kwargs = {key: Decimal(value) if key == "pack_quantity" else value for key, value in kwargs.items()}
    return Offer(
        supplier_part_id=pk,
        supplier_id=pk * 10,
        supplier_name=f"Supplier {pk}",
        sku=f"SKU-{pk}",
        price_breaks=tuple(
            (Decimal(quantity), Price(Decimal(price), currency)) for quantity, price in (breaks or {}).items()
        ),
        last_purchase=None if last is None else Price(Decimal(last), currency),
        **kwargs,
    )


class SuggestSupplierTest(TestCase):
    def suggest(self, required, *offers):
        return suggest_supplier(list(offers), Decimal(required), "USD", RATES.get)

    def check(self, suggestion, pk, quantity, unit_price, total_price, source="price_break"):
        self.assertEqual(suggestion.offer.supplier_part_id, pk)
        self.assertEqual(suggestion.quantity, Decimal(quantity))
        self.assertEqual(suggestion.unit_price, unit_price and Decimal(unit_price))
        self.assertEqual(suggestion.total_price, total_price and Decimal(total_price))
        self.assertEqual(suggestion.price_source, source)

    def test_price_breaks(self):
        first = offer(1, {1: 10, 100: 5}, is_default=True)
        second = offer(2, {1: 8, 50: 7})
        self.check(self.suggest(10, first, second), 2, 10, 8, 80)
        self.check(self.suggest(50, first, second), 2, 50, 7, 350)
        self.check(self.suggest(100, first, second), 1, 100, 5, 500)

    def test_below_smallest_price_break(self):
        self.check(self.suggest(2, offer(1, {50: 3, 10: 4})), 1, 2, 4, 8)

    def test_pack_size_changes_cheapest(self):
        # 1.00 each in packs of 100, or 1.50 each singly
        packs = offer(1, {1: 100}, pack_quantity=100, is_default=True)
        single = offer(2, {1: "1.5"})
        self.check(self.suggest(90, packs, single), 1, 100, 1, 100)
        self.check(self.suggest(20, packs, single), 2, 20, "1.5", 30)
        # A second pack is needed
        self.check(self.suggest(110, packs, single), 2, 110, "1.5", 165)

    def test_price_break_is_a_number_of_packs(self):
        # 30 is 3 packs, which does not reach the price break at 10 packs
        self.check(self.suggest(30, offer(1, {1: 20, 10: 10}, pack_quantity=10)), 1, 30, 2, 60)

    def test_order_multiple(self):
        # 5 packs of 2, where the price break at 5 packs is only reached due to the multiple
        self.check(self.suggest(3, offer(1, {1: 4, 5: 3}, pack_quantity=2, multiple=5)), 1, 10, "1.5", 15)

    def test_base_cost(self):
        fee = offer(1, {1: 1}, base_cost=Decimal(50))
        other = offer(2, {1: 2})
        self.check(self.suggest(10, fee, other), 2, 10, 2, 20)
        # The unit price does not include the fee
        self.check(self.suggest(100, fee, other), 1, 100, 1, 150)

    def test_equal_cost(self):
        self.check(self.suggest(1, offer(1, {1: 2}), offer(2, {1: 2}, is_default=True)), 2, 1, 2, 2)
        self.check(self.suggest(1, offer(2, {1: 2}), offer(1, {1: 2})), 1, 1, 2, 2)

    def test_last_purchase(self):
        first = offer(1, last=12, pack_quantity=10, is_default=True)
        second = offer(2, last=1)
        self.check(self.suggest(15, first, second), 2, 15, 1, 15, "last_purchase")
        # Not used if any supplier has price breaks
        self.check(self.suggest(15, first, second, offer(3, {1: 9})), 3, 15, 9, 135)

    def test_default_supplier(self):
        suggestion = self.suggest(15, offer(1), offer(2, pack_quantity=10, is_default=True))
        self.check(suggestion, 2, 20, None, None, "default_supplier")
        self.assertIsNone(suggestion.currency)
        self.assertIsNone(suggestion.conversion_failed)
        self.assertIsNone(self.suggest(15, offer(1), offer(2)))

    def test_no_suppliers(self):
        self.assertIsNone(self.suggest(15))

    def test_mixed_currencies(self):
        # 3 EUR is 6 USD
        euro, dollar = offer(1, {1: 3}, currency="EUR"), offer(2, {1: 5})
        suggestion = self.suggest(10, euro, dollar)
        self.check(suggestion, 2, 10, 5, 50)
        self.assertEqual((suggestion.currency, suggestion.conversion_failed), ("USD", False))

        suggestion = self.suggest(10, euro, offer(2, {1: 7}))
        self.check(suggestion, 1, 10, 6, 60)
        self.assertEqual((suggestion.currency, suggestion.conversion_failed), ("USD", False))

    def test_some_prices_cannot_be_converted(self):
        # The other supplier may or may not be cheaper
        suggestion = self.suggest(10, offer(1, {1: 1}, currency="XXX"), offer(2, {1: 5}))
        self.check(suggestion, 2, 10, 5, 50)
        self.assertEqual((suggestion.currency, suggestion.conversion_failed), ("USD", True))

    def test_no_price_can_be_converted(self):
        # In the same currency, so can still be compared
        suggestion = self.suggest(
            10, offer(1, {1: 4}, currency="XXX", is_default=True), offer(2, {1: 3}, currency="XXX")
        )
        self.check(suggestion, 2, 10, 3, 30)
        self.assertEqual((suggestion.currency, suggestion.conversion_failed), ("XXX", True))

        # In different currencies, so the default supplier is preferred
        suggestion = self.suggest(
            10, offer(1, {1: 1}, currency="XXX"), offer(2, {1: 9}, currency="XAU", is_default=True)
        )
        self.check(suggestion, 2, 10, 9, 90)
        self.assertEqual((suggestion.currency, suggestion.conversion_failed), ("XAU", True))
