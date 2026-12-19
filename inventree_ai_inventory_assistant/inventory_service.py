"""Read-only access to InvenTree's parts, stock levels, stock usage, purchasing and build data."""

from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.contrib.contenttypes.models import ContentType
from django.db.models import Sum

from audit.models import AuditLogEntry
from company.models import SupplierPart
from part.filters import annotate_on_order_quantity, annotate_scheduled_to_build_quantity
from part.models import Part
from stock.models import StockItem
from stock.status_codes import StockHistoryCode
from users.permissions import check_user_permission

# Stock history events which record stock being used.
# Splits, moves, merges and stock counts are excluded, as they do not represent demand.
USAGE_EVENTS = (
    StockHistoryCode.STOCK_REMOVE,
    StockHistoryCode.INSTALLED_INTO_ASSEMBLY,
    StockHistoryCode.BUILD_CONSUMED,
    StockHistoryCode.SHIPPED_AGAINST_SALES_ORDER,
    StockHistoryCode.SENT_TO_CUSTOMER,
)


def can_view_inventory(user):
    """Return True if the user may view both parts and stock items."""
    return bool(user and user.is_authenticated) and all(
        check_user_permission(user, model, "view") for model in (Part, StockItem)
    )


def stock_items_for_user(user):
    if not can_view_inventory(user):
        return StockItem.objects.none()
    return StockItem.objects.all()


def stock_by_part(user):
    """Return {part_id: quantity} for all stock which is currently 'in stock'."""
    rows = (
        stock_items_for_user(user)
        .filter(StockItem.IN_STOCK_FILTER)
        .order_by()
        .values("part_id")
        .annotate(total=Sum("quantity"))
    )
    return {row["part_id"]: row["total"] for row in rows}


def used_quantity(event_type, changes, additional_data):
    """Return the quantity used by a single audit log entry."""
    deltas = (additional_data or {}).get("deltas") or {}

    if event_type == StockHistoryCode.STOCK_REMOVE:
        # Here 'quantity' is the quantity remaining, not the quantity removed
        value = deltas.get("removed")
    else:
        value = deltas.get("quantity")

        if value is None:
            # The audit log omits a delta which is also recorded as a field change,
            # as is the case when the used stock was split from a larger item
            change = (changes or {}).get("quantity") or [None]
            value = change[-1]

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


def order_multiples():
    """Return {part_id: quantity} for parts which have a default (primary) supplier part.

    The quantity to order must be a multiple of this value, which is in the units of the part.
    The 'multiple' of a supplier part is a number of packs, as purchase orders are.
    """
    rows = (
        SupplierPart.objects.filter(primary=True)
        .order_by()
        .values_list("part_id", "pack_quantity_native", "multiple")
    )
    return {part_id: (pack or 1) * Decimal(multiple or 1) for part_id, pack, multiple in rows}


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
        .order_by()
        .values_list("parent_object_pk", "timestamp", "event_type", "changes", "additional_data")
    )

    usage = defaultdict(lambda: defaultdict(Decimal))

    for part_pk, timestamp, event_type, changes, additional_data in entries.iterator(chunk_size=2000):
        quantity = used_quantity(event_type, changes, additional_data)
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
