"""Choice of the supplier to purchase a part from.

This module is deliberately free of InvenTree and Django imports, so that it can be
tested without an InvenTree installation.

Suppliers sell packs: price breaks, purchase prices and order multiples are all per pack.
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from .forecasting import PRECISION, round_up_to_multiple

PRICE_BREAK = "price_break"
LAST_PURCHASE = "last_purchase"
DEFAULT_SUPPLIER = "default_supplier"


@dataclass(frozen=True)
class Price:
    amount: Decimal
    currency: str


@dataclass(frozen=True)
class Offer:
    """A supplier part which can be purchased."""

    supplier_part_id: int
    supplier_id: int
    supplier_name: str
    sku: str
    is_default: bool = False
    pack_quantity: Decimal = Decimal(1)
    multiple: int = 1
    # Flat fee for each order, in the same currency as the price
    base_cost: Decimal = Decimal(0)
    # Pairs of (minimum number of packs, price of a pack)
    price_breaks: tuple[tuple[Decimal, Price], ...] = ()
    last_purchase: Optional[Price] = None

    def order_quantity(self, required: Decimal) -> Decimal:
        """Return the quantity to order, in the units of the part."""
        return round_up_to_multiple(required, self.pack_quantity * self.multiple)

    def packs(self, required: Decimal) -> Decimal:
        return (self.order_quantity(required) / self.pack_quantity).to_integral_value()

    def break_price(self, packs: Decimal) -> Optional[Price]:
        """Return the price for a number of packs.

        As in InvenTree, the smallest price break is used if none of them are reached.
        """
        if not self.price_breaks:
            return None

        reached = [item for item in self.price_breaks if item[0] <= packs]
        if reached:
            return max(reached, key=lambda item: item[0])[1]
        return min(self.price_breaks, key=lambda item: item[0])[1]


@dataclass(frozen=True)
class Quote:
    """The cost of purchasing the required quantity from a single supplier."""

    offer: Offer
    unit_price: Decimal
    total_price: Decimal
    currency: str

    @classmethod
    def create(cls, offer: Offer, price: Price, required: Decimal) -> "Quote":
        return cls(
            offer=offer,
            unit_price=price.amount / offer.pack_quantity,
            total_price=price.amount * offer.packs(required) + offer.base_cost,
            currency=price.currency,
        )

    def convert(self, rate: Decimal, currency: str) -> "Quote":
        return Quote(self.offer, self.unit_price * rate, self.total_price * rate, currency)

    @property
    def preference(self):
        """Sort key: the lowest cost, then the default supplier, then the oldest supplier part."""
        return (self.total_price, *self.tie_break)

    @property
    def tie_break(self):
        return (not self.offer.is_default, self.offer.supplier_part_id)


@dataclass(frozen=True)
class Suggestion:
    offer: Offer
    quantity: Decimal
    price_source: str
    # The fields below are None if there is no price
    unit_price: Optional[Decimal] = None
    total_price: Optional[Decimal] = None
    currency: Optional[str] = None
    # True if any of the prices could not be converted
    conversion_failed: Optional[bool] = None


def suggest_supplier(
    offers: list[Offer],
    required: Decimal,
    currency: str,
    get_rate: Callable[[str], Optional[Decimal]],
) -> Optional[Suggestion]:
    """Suggest which supplier to purchase the required quantity from.

    Arguments:
        offers: The supplier parts to choose from
        required: The quantity required, before rounding to packs
        currency: The currency in which to compare prices
        get_rate: Returns the exchange rate from another currency, or None if there is none
    """
    source = PRICE_BREAK
    quotes = [
        Quote.create(offer, price, required)
        for offer in offers
        if (price := offer.break_price(offer.packs(required)))
    ]

    if not quotes:
        source = LAST_PURCHASE
        quotes = [
            Quote.create(offer, offer.last_purchase, required) for offer in offers if offer.last_purchase
        ]

    if not quotes:
        default = next((offer for offer in offers if offer.is_default), None)
        return default and Suggestion(default, default.order_quantity(required), DEFAULT_SUPPLIER)

    best, conversion_failed = choose_quote(quotes, currency, get_rate)

    return Suggestion(
        offer=best.offer,
        quantity=best.offer.order_quantity(required),
        price_source=source,
        unit_price=best.unit_price.quantize(PRECISION),
        total_price=best.total_price.quantize(PRECISION),
        currency=best.currency,
        conversion_failed=conversion_failed,
    )


def choose_quote(
    quotes: list[Quote], currency: str, get_rate: Callable[[str], Optional[Decimal]]
) -> tuple[Quote, bool]:
    """Return the cheapest quote, and whether the conversion of any of them failed."""
    rates = {quote.currency: get_rate(quote.currency) for quote in quotes}
    converted = [
        quote.convert(rates[quote.currency], currency)
        for quote in quotes
        if rates[quote.currency] is not None
    ]
    failed = len(converted) < len(quotes)

    if converted:
        # Any other quotes cannot be compared with these
        return min(converted, key=lambda quote: quote.preference), failed

    if len(rates) == 1:
        # All are in the same currency, so can be compared without conversion
        return min(quotes, key=lambda quote: quote.preference), failed

    return min(quotes, key=lambda quote: quote.tie_break), failed
