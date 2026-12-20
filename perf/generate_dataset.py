"""Generate a large inventory for performance testing. NEVER run this against a production database.

Creates parts, stock, suppliers with price breaks, completed and open purchase orders, and a year
of stock usage in the audit log. Rows are inserted directly, in bulk: going through InvenTree's
models one at a time would take hours for a year of history.

Run from the InvenTree backend directory, against an empty, migrated database:

    python manage.py shell < /path/to/perf/generate_dataset.py

The size can be changed with PERF_PARTS (default 5000) and PERF_DAYS (default 365).
"""

import os
import random
import time
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.utils import timezone

from auditlog.models import LogEntry
from djmoney.money import Money

from audit.models import AuditLogEntry
from company.models import Company, SupplierPart, SupplierPriceBreak
from order.models import PurchaseOrder, PurchaseOrderLineItem
from order.status_codes import PurchaseOrderStatus
from part.models import Part, PartCategory
from stock.models import StockItem, StockLocation
from stock.status_codes import StockHistoryCode, StockStatus

PARTS = int(os.environ.get("PERF_PARTS", 5000))
DAYS = int(os.environ.get("PERF_DAYS", 365))
SUPPLIERS = 25
# Share of parts which are used at all, and of days on which a used part is used
USED_PARTS = 0.8
USE_PROBABILITY = 0.3
BATCH = 5000

random.seed(42)
started = time.monotonic()


def log(message):
    print(f"[{time.monotonic() - started:7.1f}s] {message}", flush=True)


if Part.objects.exists():
    raise SystemExit("The database already contains parts: use an empty database")

user = get_user_model().objects.filter(is_superuser=True).first() or get_user_model().objects.create_superuser(
    "perf", "perf@example.org", "perf-password"
)

with transaction.atomic():
    category = PartCategory.objects.create(name="Performance")
    location = StockLocation.objects.create(name="Warehouse")

    # Parts are a tree: bulk_create bypasses the tree fields, so they are rebuilt afterwards
    Part.objects.bulk_create(
        [
            Part(
                name=f"Part {index:05d}",
                IPN=f"IPN-{index:05d}",
                description="Generated for performance testing",
                category=category,
                active=index % 50 != 0,
                purchaseable=index % 7 != 0,
                assembly=index % 7 == 0,
                component=True,
                minimum_stock=random.choice([0, 0, 5, 10, 25, 100]),
                units="",
                tree_id=0,
                level=0,
                lft=1,
                rght=2,
            )
            for index in range(PARTS)
        ],
        batch_size=BATCH,
    )
    Part.objects.rebuild()
    parts = list(Part.objects.order_by("pk"))
    log(f"{len(parts)} parts")

    StockItem.objects.bulk_create(
        [
            StockItem(
                part=part,
                location=location,
                quantity=Decimal(random.randint(0, 500)),
                status=StockStatus.OK.value,
            )
            for part in parts
            for _ in range(random.choice([1, 1, 2, 3]))
        ],
        batch_size=BATCH,
    )
    items = list(StockItem.objects.order_by("pk").values_list("pk", "part_id"))
    log(f"{len(items)} stock items")

    Company.objects.bulk_create(
        [Company(name=f"Supplier {index:02d}", is_supplier=True, currency="USD") for index in range(SUPPLIERS)]
    )
    suppliers = list(Company.objects.filter(is_supplier=True).order_by("pk"))

    SupplierPart.objects.bulk_create(
        [
            SupplierPart(
                part=part,
                supplier=supplier,
                SKU=f"{supplier.pk}-{part.pk}",
                primary=position == 0,
                pack_quantity="1",
                pack_quantity_native=Decimal(1),
                multiple=random.choice([1, 1, 5, 10]),
            )
            for part in parts
            if part.purchaseable
            for position, supplier in enumerate(random.sample(suppliers, random.randint(1, 3)))
        ],
        batch_size=BATCH,
    )
    supplier_parts = list(SupplierPart.objects.order_by("pk"))
    SupplierPriceBreak.objects.bulk_create(
        [
            SupplierPriceBreak(part=supplier_part, quantity=quantity, price=Money(price, "USD"))
            for supplier_part in supplier_parts
            for quantity, price in ((1, random.uniform(0.1, 50)), (100, random.uniform(0.05, 40)))
        ],
        batch_size=BATCH,
    )
    log(f"{len(supplier_parts)} supplier parts with price breaks")

    # Each supplier has completed orders (for last purchase prices) and one open order
    orders = []
    for supplier in suppliers:
        for number, status in enumerate([PurchaseOrderStatus.COMPLETE] * 4 + [PurchaseOrderStatus.PLACED]):
            orders.append(
                PurchaseOrder(
                    supplier=supplier,
                    reference=f"PO-{supplier.pk:03d}{number:02d}",
                    status=status.value,
                    complete_date=timezone.now().date() - timedelta(days=30 * number)
                    if status == PurchaseOrderStatus.COMPLETE
                    else None,
                    created_by=user,
                )
            )
    PurchaseOrder.objects.bulk_create(orders)
    orders_by_supplier = {}
    for order in PurchaseOrder.objects.all():
        orders_by_supplier.setdefault(order.supplier_id, []).append(order)

    lines = []
    for supplier_part in random.sample(supplier_parts, min(len(supplier_parts), PARTS)):
        order = random.choice(orders_by_supplier[supplier_part.supplier_id])
        lines.append(
            PurchaseOrderLineItem(
                order=order,
                part=supplier_part,
                quantity=Decimal(random.randint(10, 200)),
                received=Decimal(0),
                purchase_price=Money(random.uniform(0.1, 50), "USD"),
            )
        )
    PurchaseOrderLineItem.objects.bulk_create(lines, batch_size=BATCH)
    log(f"{len(orders)} purchase orders with {len(lines)} lines")

# Stock usage, as InvenTree records it: an audit entry against the stock item, with the part
# as its parent. A tenth of the entries are other events, which the analysis must ignore.
item_type = ContentType.objects.get_for_model(StockItem)
part_type = ContentType.objects.get_for_model(Part)
items_by_part = {}
for item_id, part_id in items:
    items_by_part.setdefault(part_id, []).append(item_id)
used_parts = random.sample(sorted(items_by_part), int(len(items_by_part) * USED_PARTS))

now = timezone.now()
usage_events = [
    StockHistoryCode.STOCK_REMOVE,
    StockHistoryCode.BUILD_CONSUMED,
    StockHistoryCode.SHIPPED_AGAINST_SALES_ORDER,
]
other_events = [StockHistoryCode.STOCK_MOVE, StockHistoryCode.STOCK_COUNT, StockHistoryCode.STOCK_ADD]


def entries():
    for part_id in used_parts:
        rate = random.uniform(0.5, 20)
        for day in range(DAYS):
            if random.random() > USE_PROBABILITY:
                continue
            item_id = random.choice(items_by_part[part_id])
            quantity = max(1, round(random.expovariate(1 / rate)))
            usage = random.random() > 0.1
            code = random.choice(usage_events if usage else other_events)
            deltas = {"removed": quantity} if code == StockHistoryCode.STOCK_REMOVE else {"quantity": quantity}
            yield AuditLogEntry(
                content_type=item_type,
                object_pk=str(item_id),
                object_id=item_id,
                object_repr=f"Stock item {item_id}",
                parent_content_type=part_type,
                parent_object_pk=str(part_id),
                action=LogEntry.Action.UPDATE,
                changes={"quantity": [quantity + 10, 10]},
                additional_data={"deltas": deltas},
                event_type=int(code),
                timestamp=now - timedelta(days=day, seconds=random.randint(0, 86399)),
                actor=user,
                actor_username=user.username,
            )


total = 0
batch = []
for entry in entries():
    batch.append(entry)
    if len(batch) == BATCH:
        AuditLogEntry.objects.bulk_create(batch)
        total += len(batch)
        batch = []
AuditLogEntry.objects.bulk_create(batch)
total += len(batch)
log(f"{total} audit log entries over {DAYS} days")

# A year of daily analysis runs, as scheduled runs would leave. The first is a real analysis,
# and the others are copies of its results, which is enough to measure queries over all runs.
RUNS = int(os.environ.get("PERF_RUNS", DAYS))
if RUNS:
    from django.db import connection

    from plugin.models import PluginConfig
    from plugin.registry import registry

    from django.core.management import call_command

    PluginConfig.objects.update_or_create(key="ai-inventory-assistant", defaults={"active": True})
    registry.reload_plugins(full_reload=True, force_reload=True, collect=True)
    # The tables of the plugin are only created once it is active
    call_command("migrate", "inventree_ai_inventory_assistant", verbosity=0)
    plugin = registry.get_plugin("ai-inventory-assistant")
    plugin.set_setting("FORECASTING_ENABLED", True)

    from inventree_ai_inventory_assistant import analysis, models

    first = analysis.create_run(plugin, None)
    analysis.execute_run(first.pk)
    first.refresh_from_db()
    assert first.status == "completed", first.error_message

    Run = models.InventoryAnalysisRun
    result_table = models.InventoryAnalysisResult._meta.db_table
    columns = [
        field.column
        for field in models.InventoryAnalysisResult._meta.concrete_fields
        if field.column not in ("id", "run_id")
    ]
    names = ", ".join(connection.ops.quote_name(column) for column in columns)
    for day in range(1, RUNS):
        when = first.completed_at - timedelta(days=day)
        copy = Run.objects.create(
            status=Run.Status.COMPLETED,
            configuration=first.configuration,
            summary=first.summary,
        )
        Run.objects.filter(pk=copy.pk).update(created_at=when, started_at=when, completed_at=when)
        with connection.cursor() as cursor:
            cursor.execute(
                f"INSERT INTO {result_table} (run_id, {names}) SELECT %s, {names} FROM {result_table} WHERE run_id = %s",
                [copy.pk, first.pk],
            )
    # The latest run is a real one
    Run.objects.filter(pk=first.pk).update(created_at=timezone.now(), completed_at=timezone.now())
    log(f"{RUNS} analysis runs with {models.InventoryAnalysisResult.objects.count()} results")
