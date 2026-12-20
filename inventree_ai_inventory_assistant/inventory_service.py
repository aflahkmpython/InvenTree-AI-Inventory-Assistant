"""Read-only access to InvenTree's parts, stock levels, stock usage, purchasing and build data."""

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from functools import cache

from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.db.models import F, Q, Sum
from django.db.models.fields.json import KeyTextTransform, KeyTransform
from django.utils import timezone

from djmoney.contrib.exchange.exceptions import MissingRate
from djmoney.contrib.exchange.models import convert_money
from djmoney.money import Money

from audit.models import AuditLogEntry
from common.currency import currency_code_default
from company.models import SupplierPart, SupplierPriceBreak
from InvenTree.helpers import current_date
from order.models import PurchaseOrderLineItem
from order.status_codes import PurchaseOrderStatusGroups
from part.filters import annotate_on_order_quantity, annotate_scheduled_to_build_quantity
from part.models import Part
from stock.models import StockItem
from stock.status_codes import StockHistoryCode
from users.permissions import check_user_permission

from .suppliers import Offer, Price

# Stock history events which record stock being used.
# Splits, moves, merges and stock counts are excluded, as they do not represent demand.
USAGE_EVENTS = (
    StockHistoryCode.STOCK_REMOVE,
    StockHistoryCode.INSTALLED_INTO_ASSEMBLY,
    StockHistoryCode.BUILD_CONSUMED,
    StockHistoryCode.SHIPPED_AGAINST_SALES_ORDER,
    StockHistoryCode.SENT_TO_CUSTOMER,
)


def local_date(time):
    """Return the date of a stored time. InvenTree may be configured without timezone support."""
    return (timezone.localtime(time) if timezone.is_aware(time) else time).date()


def today():
    return current_date()


def can_view_inventory(user):
    """Return True if the user may view both parts and stock items."""
    return bool(user and user.is_authenticated) and all(
        check_user_permission(user, model, "view") for model in (Part, StockItem)
    )


def can_view_purchasing(user):
    """Return True if the user may view supplier prices and purchase orders."""
    return bool(user and user.is_authenticated) and all(
        check_user_permission(user, model, "view")
        for model in (SupplierPart, SupplierPriceBreak, PurchaseOrderLineItem)
    )


def purchasing_users(group_id):
    """Return the members of a group who may open a purchasing report."""
    group = Group.objects.filter(pk=group_id).first() if group_id else None
    users = group.user_set.filter(is_active=True) if group else []
    return [user for user in users if can_view_inventory(user) and can_view_purchasing(user)]


def all_stock_items():
    return StockItem.objects.all()


def stock_items_for_user(user):
    if not can_view_inventory(user):
        return StockItem.objects.none()
    return StockItem.objects.all()


def stock_by_part(items):
    """Return {part_id: quantity} for the stock items which are currently 'in stock'."""
    rows = (
        items.filter(StockItem.IN_STOCK_FILTER)
        .order_by()
        .values("part_id")
        .annotate(total=Sum("quantity"))
    )
    return {row["part_id"]: row["total"] for row in rows}


def used_quantity(event_type, removed, delta, change):
    """Return the quantity used by a single audit log entry.

    Arguments:
        event_type: The stock history code of the entry
        removed: The 'removed' delta, which is recorded when stock is removed
        delta: The 'quantity' delta, which is recorded by the other events
        change: The recorded change of the 'quantity' field, as [old, new]
    """
    if event_type == StockHistoryCode.STOCK_REMOVE:
        # Here the 'quantity' delta is the quantity remaining, not the quantity removed
        value = removed
    elif delta is not None:
        value = delta
    else:
        # The audit log omits a delta which is also recorded as a field change,
        # as is the case when the used stock was split from a larger item
        value = change[-1] if isinstance(change, list) and change else None

    try:
        quantity = Decimal(str(value))
    except InvalidOperation:
        return Decimal(0)

    return quantity if quantity.is_finite() and quantity > 0 else Decimal(0)


def incoming_by_part():
    """Return {part_id: quantity} for the outstanding quantity on open purchase orders.

    This is the 'on order' quantity shown by InvenTree, in the units of the part.
    """
    return dict(
        Part.objects.annotate(incoming=annotate_on_order_quantity())
        .filter(incoming__gt=0)
        .order_by()
        .values_list("pk", "incoming")
    )


def incoming_by_build():
    """Return {part_id: quantity} for the remaining quantity of open build orders.

    This is the 'scheduled to build' quantity calculated by InvenTree. Outputs which have already
    been completed are not included, as they are in stock.
    """
    return dict(
        Part.objects.annotate(building=annotate_scheduled_to_build_quantity())
        .filter(building__gt=0)
        .order_by()
        .values_list("pk", "building")
    )


def supplier_offers():
    """Return {part_id: [Offer]} for all supplier parts which can be purchased.

    Supplier parts are ignored if either the supplier part or the supplier is inactive.
    """
    active = {"part__active": True, "part__supplier__active": True}

    price_breaks = defaultdict(list)
    for part_id, quantity, amount, currency in (
        SupplierPriceBreak.objects.filter(**active, price__isnull=False)
        .order_by()
        .values_list("part_id", "quantity", "price", "price_currency")
    ):
        price_breaks[part_id].append((quantity, Price(amount, currency)))

    # The most recent purchase is last, so replaces any others
    purchases = {
        part_id: Price(amount, currency)
        for part_id, amount, currency in PurchaseOrderLineItem.objects.filter(
            **active, order__status__in=PurchaseOrderStatusGroups.COMPLETE, purchase_price__isnull=False
        )
        .order_by(F("order__complete_date").asc(nulls_first=True), "order_id", "pk")
        .values_list("part_id", "purchase_price", "purchase_price_currency")
    }

    offers = defaultdict(list)
    for row in (
        SupplierPart.objects.filter(active=True, supplier__active=True)
        .order_by("pk")
        .values(
            "pk",
            "part_id",
            "supplier_id",
            "supplier__name",
            "SKU",
            "primary",
            "pack_quantity_native",
            "multiple",
            "base_cost",
        )
    ):
        offers[row["part_id"]].append(
            Offer(
                supplier_part_id=row["pk"],
                supplier_id=row["supplier_id"],
                supplier_name=row["supplier__name"],
                sku=row["SKU"],
                is_default=row["primary"],
                pack_quantity=row["pack_quantity_native"] or Decimal(1),
                multiple=row["multiple"] or 1,
                base_cost=row["base_cost"],
                price_breaks=tuple(price_breaks.get(row["pk"], ())),
                last_purchase=purchases.get(row["pk"]),
            )
        )

    return dict(offers)


def default_currency():
    """Return the currency of InvenTree, without creating the setting if it does not exist."""
    return currency_code_default(create=False)


def find_parts(query):
    """Return the parts of which the name or IPN contains every word of the query."""
    parts = Part.objects.order_by("-active", "name", "pk")
    for word in query.split():
        parts = parts.filter(Q(name__icontains=word) | Q(IPN__icontains=word))
    return parts


def exchange_rates(target):
    """Return a function which provides the exchange rate from a currency to the target currency.

    It returns None if InvenTree has no exchange rate.
    """

    @cache
    def get_rate(currency):
        try:
            return Decimal(convert_money(Money(1, currency), target).amount)
        except MissingRate:
            return None

    return get_rate


def parts_with_suppliers():
    """Return the set of part IDs which have at least one supplier part."""
    return set(SupplierPart.objects.order_by().values_list("part_id", flat=True))


def usage_by_day(since, until):
    """Return {days_ago: {part_id: quantity}} for all stock used during the provided period.

    'days_ago' is the number of whole days between the usage and the end of the period.
    """
    entries = (
        AuditLogEntry.objects.filter(
            content_type=ContentType.objects.get_for_model(StockItem),
            parent_content_type=ContentType.objects.get_for_model(Part),
            event_type__in=[int(code) for code in USAGE_EVENTS],
            timestamp__gte=since,
            timestamp__lte=until,
        )
        # Only the values which are used, rather than all of the recorded changes and data: decoding
        # those took most of the time of an analysis. The deltas are text, which needs no decoding.
        .annotate(
            removed=KeyTextTransform("removed", KeyTransform("deltas", "additional_data")),
            delta=KeyTextTransform("quantity", KeyTransform("deltas", "additional_data")),
        )
        .order_by()
        .values_list("parent_object_pk", "timestamp", "event_type", "removed", "delta", "changes__quantity")
    )

    usage = defaultdict(lambda: defaultdict(Decimal))

    for part_pk, timestamp, event_type, removed, delta, change in entries.iterator(chunk_size=10000):
        quantity = used_quantity(event_type, removed, delta, change)
        usage[(until - timestamp).days][int(part_pk)] += quantity

    return dict(usage)


def include_variants(quantities, parents):
    """Add the quantity of each part to all of its template parts.

    This matches InvenTree, where the stock of a template includes its variants.

    Arguments:
        quantities: Dict of {part_id: quantity}
        parents: Dict of {part_id: variant_of_id}, for every part which is a variant
    """
    totals = defaultdict(Decimal)

    for part_id, quantity in quantities.items():
        seen = set()

        while part_id is not None and part_id not in seen:
            seen.add(part_id)
            totals[part_id] += quantity
            part_id = parents.get(part_id)

    return totals


def variant_parents():
    return dict(
        Part.objects.filter(variant_of__isnull=False)
        .order_by()
        .values_list("pk", "variant_of_id")
    )


def analysed_parts():
    """Return the parts to analyse: all active parts which can hold stock."""
    return (
        Part.objects.filter(active=True, virtual=False)
        .order_by("pk")
        .values(
            "pk",
            "name",
            "IPN",
            "units",
            "minimum_stock",
            "creation_date",
            "purchaseable",
            "assembly",
        )
    )
