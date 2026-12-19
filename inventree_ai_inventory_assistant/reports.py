"""Purchasing reports, which group the parts of an analysis run by suggested supplier.

This module is deliberately free of InvenTree and Django imports.
"""

from collections.abc import Callable, Iterable
from decimal import Decimal
from typing import Optional

from .forecasting import PRECISION

NO_SUPPLIER = "No supplier"

CSV_COLUMNS = (
    "supplier_id",
    "supplier_name",
    "supplier_part_sku",
    "part_id",
    "part_name",
    "part_ipn",
    "quantity",
    "units",
    "unit_price",
    "line_total",
    "currency",
    "price_source",
    "order_by_date",
    "currency_conversion_failed",
)


def report_line(result) -> dict:
    return {
        "part_id": result.part_id,
        "part_name": result.part_name,
        "part_ipn": result.part_ipn,
        "supplier_part_sku": result.suggested_supplier_part_sku,
        "quantity": result.recommended_order_quantity,
        "units": result.units,
        "unit_price": result.unit_price,
        "line_total": result.total_price,
        "currency": result.currency,
        "price_source": result.price_source,
        "order_by_date": result.order_by_date,
        "currency_conversion_failed": result.currency_conversion_failed,
    }


def total_of(lines: list[dict], get_rate: Callable[[str], Optional[Decimal]]) -> dict:
    """Return the total price of the lines, and whether it is complete.

    Lines without a price, or with a price which cannot be converted, are counted but not included.
    """
    total = Decimal(0)
    missing = 0
    conversion_failed = False

    for line in lines:
        rate = None if line["line_total"] is None else get_rate(line["currency"])
        if rate is None:
            missing += 1
        else:
            total += line["line_total"] * rate

        unconverted = line["line_total"] is not None and rate is None
        conversion_failed |= unconverted or bool(line["currency_conversion_failed"])

    return {
        # Zero would be misleading if none of the prices are known
        "total": None if lines and missing == len(lines) else total.quantize(PRECISION),
        "lines_not_in_total": missing,
        "currency_conversion_failed": conversion_failed,
    }


def build_report(
    results: Iterable, currency: str, get_rate: Callable[[str], Optional[Decimal]]
) -> dict:
    """Group results by supplier, in order of name, with the parts which have no supplier last.

    Arguments:
        results: The results to include, in the order in which to list them
        currency: The currency of the totals
        get_rate: Returns the exchange rate to that currency, or None if there is none
    """
    groups = {}

    for result in results:
        group = groups.setdefault(
            result.suggested_supplier_id,
            {
                "supplier_id": result.suggested_supplier_id,
                "supplier_name": result.suggested_supplier_name or NO_SUPPLIER,
                "lines": [],
            },
        )
        group["lines"].append(report_line(result))

    suppliers = sorted(
        groups.values(),
        key=lambda group: (
            group["supplier_id"] is None,
            group["supplier_name"].lower(),
            group["supplier_id"],
        ),
    )

    for group in suppliers:
        group["subtotal"] = total_of(group["lines"], get_rate)

    return {
        "currency": currency,
        "suppliers": suppliers,
        "grand_total": total_of([line for group in suppliers for line in group["lines"]], get_rate),
    }


def csv_value(value) -> str:
    if value is None:
        return ""
    if isinstance(value, Decimal):
        # Without trailing zeros, or an exponent
        return format(value.normalize(), "f")
    return str(value)


def csv_rows(report: dict) -> list[list[str]]:
    """Return a header, and a row for each line of the report."""
    rows = [list(CSV_COLUMNS)]

    for group in report["suppliers"]:
        for line in group["lines"]:
            values = {**line, "supplier_id": group["supplier_id"], "supplier_name": group["supplier_name"]}
            rows.append([csv_value(values[column]) for column in CSV_COLUMNS])

    return rows
