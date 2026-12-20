"""The tools with which the assistant queries the data of this plugin.

Tools only read data, as the user who asked. Supplier data requires permission to view purchase
orders, as in the API: otherwise it is left out, and the tool for the purchasing report is not offered.
"""

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.db import connections, transaction
from django.db.models import F, Q

from . import models
from .inventory_service import find_parts, local_date, today
from .permissions import analysis_runs_for_user
from .queries import ReportUnavailable, completed_runs, latest_part_result, purchasing_report

# More rows would be costly, and do not fit in the context of small models
MAX_ROWS = 20
MAX_CANDIDATES = 10

SUPPLIER_FIELDS = {
    "suggested_supplier": "suggested_supplier_name",
    "supplier_part_sku": "suggested_supplier_part_sku",
    "unit_price": "unit_price",
    "total_price": "total_price",
    "currency": "currency",
}


class ToolError(Exception):
    """A message for the model, which may try again."""


class WriteAttempted(Exception):
    """A tool attempted to change the database."""


@contextmanager
def read_only():
    """Block every database query which does not only read."""

    def check(execute, sql, params, many, context):
        if not str(sql).lstrip(" \n\t(").upper().startswith("SELECT"):
            raise WriteAttempted("The assistant may not change the database")
        return execute(sql, params, many, context)

    with ExitStack() as stack:
        for connection in connections.all():
            stack.enter_context(connection.execute_wrapper(check))
        yield


def plain(value):
    """Return a value which can be stored as JSON, without trailing zeros."""
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, date):
        return value.isoformat()
    return value


def limit_rows(rows, key="parts"):
    """Return the first rows and the number of all rows, so that the model need not count them."""
    total = len(rows) if isinstance(rows, list) else rows.count()
    shown = list(rows[:MAX_ROWS])
    data = {"total": total, "shown": len(shown), key: shown}
    if total > len(shown):
        data["note"] = f"Only the first {len(shown)} of {total} are shown"
    return data


@dataclass
class Tools:
    """The tools which are available to a user."""

    user: object
    show_suppliers: bool

    # Helpers

    def run(self):
        run = completed_runs(self.user).first()
        if run is None:
            raise ToolError("There is no data: no analysis has been completed yet")
        return run

    def forecast_run(self):
        run = self.run()
        if not run.configuration.get("forecasting_enabled"):
            raise ToolError(
                "There is no data: forecasting was not enabled for the latest analysis, "
                "so it has no forecasts or recommendations"
            )
        return run

    def describe_run(self, run):
        return {"id": run.pk, "date": plain(local_date(run.completed_at))}

    def row(self, result, run, fields):
        row = {
            "part_id": result.part_id,
            "part_name": result.part_name,
            "ipn": result.part_ipn or None,
            "units": result.units or None,
            "in_stock": result.in_stock,
            "minimum_stock": result.minimum_stock,
        }
        if "forecast" in fields:
            row["days_until_stockout"] = result.days_until_stockout
            row["expected_stockout_date"] = stockout_date(result, run)
        if "order" in fields:
            row["recommended_action"] = result.recommended_action
            row["recommended_quantity"] = result.recommended_order_quantity
            row["order_by_date"] = result.order_by_date
        if "supplier" in fields and self.show_suppliers:
            row.update({name: getattr(result, field) for name, field in SUPPLIER_FIELDS.items()})
        return {key: plain(value) for key, value in row.items() if value is not None}

    def rows(self, results, run, *fields):
        data = limit_rows(results)
        data["parts"] = [self.row(result, run, fields) for result in data["parts"]]
        return {"run": self.describe_run(run), **data}

    def find_part(self, text):
        """Return the ID and name of a part, from its name, IPN or ID."""
        text = text.strip()
        exact = list(find_parts("").filter(Q(name__iexact=text) | Q(IPN__iexact=text))[:MAX_CANDIDATES])
        matches = exact or (list(find_parts(text)[: MAX_CANDIDATES + 1]) if text else [])
        if not matches and text.isascii() and text.isdigit() and len(text) < 19:
            matches = list(find_parts("").filter(pk=int(text)))
        if not matches:
            raise ToolError(f'There is no data: no part was found for "{text}"')
        if len(matches) > 1:
            names = ", ".join(f"{part.name} (ID {part.pk})" for part in matches[:MAX_CANDIDATES])
            raise ToolError(f'Several parts match "{text}", so ask which one is meant: {names}')
        return matches[0]

    # Tools

    def get_latest_run(self):
        runs = analysis_runs_for_user(self.user)
        run = self.run()
        latest = runs.first()
        settings = run.configuration
        data = {
            "run": {
                **self.describe_run(run),
                "days_since_run": (today() - local_date(run.completed_at)).days,
                "scheduled": run.is_scheduled,
                "forecasting_enabled": bool(settings.get("forecasting_enabled")),
                "horizon_days": settings.get("horizon_days"),
                "history_days": settings.get("history_days"),
            },
            # Null if forecasting was not enabled
            "number_of_parts": run.summary,
        }
        if latest.pk != run.pk:
            data["newer_run"] = {"id": latest.pk, "status": latest.status}
        return data

    def get_parts_to_order(self, days_ahead=7):
        return self.parts_due("purchase", "needs_ordering", days_ahead, "order", "forecast", "supplier")

    def get_parts_to_build(self, days_ahead=7):
        return self.parts_due("build", "needs_building", days_ahead, "order", "forecast")

    def parts_due(self, action, flag, days_ahead, *fields):
        run = self.forecast_run()
        until = today() + timedelta(days=days_ahead)
        results = run.results.filter(
            Q(**{flag: True}) | Q(order_by_date__lte=until), recommended_action=action
        ).order_by(F("order_by_date").asc(nulls_last=True), "part_name", "pk")
        # Not the last date, which models confuse with the date of a part
        return {"days_ahead": days_ahead, **self.rows(results, run, *fields)}

    def get_stockout_forecast(self, within_days=None):
        run = self.forecast_run()
        results = run.results.filter(days_until_stockout__isnull=False)
        data = {"parts_without_usage": run.results.filter(days_until_stockout=None).count()}
        results = results.order_by("days_until_stockout", "part_name", "pk")
        if within_days is not None:
            data["within_days_of_run"] = within_days
            first = results.first()
            results = results.filter(days_until_stockout__lte=within_days)
            if first and not results.exists():
                # Models may limit the days although they were not asked to
                data["note"] = (
                    f"No part runs out within {within_days} days. The first to run out is {first.part_name}, "
                    f"in {first.days_until_stockout} days, on {stockout_date(first, run)}"
                )
        return {**data, **self.rows(results, run, "forecast", "order")}

    def get_low_stock_parts(self):
        run = self.run()
        results = run.results.filter(low_stock=True).order_by("part_name", "pk")
        return self.rows(results, run)

    def get_part_forecast(self, part):
        part = self.find_part(part)
        result = latest_part_result(self.user, part.pk)
        if result is None:
            raise ToolError(f"There is no data: {part.name} (ID {part.pk}) has not been analysed")

        run = result.run
        names = (
            "part_id part_name units in_stock minimum_stock low_stock incoming_quantity "
            "incoming_build_quantity average_daily_usage forecast_demand projected_stock "
            "days_until_stockout stockout_risk recommended_action lead_time_days"
        ).split()
        row = {name: plain(getattr(result, name)) for name in names}
        row["ipn"] = result.part_ipn or None
        row["recommended_quantity"] = plain(result.recommended_order_quantity)
        row["order_by_date"] = plain(result.order_by_date)
        row["expected_stockout_date"] = plain(stockout_date(result, run))
        if self.show_suppliers:
            row.update({name: plain(getattr(result, field)) for name, field in SUPPLIER_FIELDS.items()})

        data = {
            "run": self.describe_run(run),
            "horizon_days": run.configuration.get("horizon_days"),
            "parts": [row],
        }
        if not run.configuration.get("forecasting_enabled"):
            data["note"] = "Forecasting was not enabled for this analysis, so there is no forecast"
        elif result.days_until_stockout is None:
            data["note"] = "No usage was recorded, so it is not known when this part will run out"
        return data

    def search_parts(self, query):
        if not query.strip():
            raise ToolError("Enter a part of a name or IPN")
        data = limit_rows(find_parts(query))
        run = completed_runs(self.user).first()
        results = (
            {result.part_id: result for result in run.results.filter(part_id__in=[p.pk for p in data["parts"]])}
            if run
            else {}
        )
        data["parts"] = [
            {
                "part_id": part.pk,
                "part_name": part.name,
                **({"ipn": part.IPN} if part.IPN else {}),
                "active": part.active,
                "in_latest_run": part.pk in results,
                **(
                    {"in_stock": plain(results[part.pk].in_stock)} if part.pk in results else {}
                ),
            }
            for part in data["parts"]
        ]
        return {"run": self.describe_run(run) if run else None, **data}

    def get_purchasing_report(self, supplier=""):
        run = self.run()
        try:
            report = purchasing_report(run)
        except ReportUnavailable as error:
            raise ToolError(f"There is no data: {error}") from None

        groups = report["suppliers"]
        if supplier.strip():
            names = [group["supplier_name"] for group in groups]
            groups = [g for g in groups if supplier.strip().lower() in g["supplier_name"].lower()]
            if not groups:
                raise ToolError(
                    f'There is no data for a supplier "{supplier}". '
                    f"Suppliers in the report: {', '.join(names) or 'none'}"
                )

        lines = [
            {"supplier": group["supplier_name"], **{key: plain(line[key]) for key in REPORT_FIELDS if line[key]}}
            for group in groups
            for line in group["lines"]
        ]
        data = {
            "run": self.describe_run(run),
            "currency_of_totals": report["currency"],
            "suppliers": [
                {
                    "supplier": group["supplier_name"],
                    "number_of_parts": len(group["lines"]),
                    **total(group["subtotal"]),
                }
                for group in groups[:MAX_ROWS]
            ],
            **limit_rows(lines),
        }
        if not supplier.strip():
            data["all_suppliers"] = {"number_of_suppliers": len(groups), **total(report["grand_total"])}
        return data

    def definitions(self):
        return [tool for tool in TOOLS if self.show_suppliers or tool["name"] not in SUPPLIER_TOOLS]

    def call(self, name, arguments):
        """Return the result of a tool, without changing anything."""
        definition = next((tool for tool in self.definitions() if tool["name"] == name), None)
        if definition is None:
            raise ToolError(f'There is no tool "{name}"')
        arguments = check_arguments(definition["parameters"], arguments)
        with transaction.atomic(), read_only():
            return arguments, getattr(self, name)(**arguments)


REPORT_FIELDS = (
    "part_id",
    "part_name",
    "part_ipn",
    "supplier_part_sku",
    "quantity",
    "units",
    "unit_price",
    "line_total",
    "currency",
    "order_by_date",
)


def total(amount):
    data = {"total_price": plain(amount["total"])}
    if amount["lines_not_in_total"]:
        data["parts_without_price_not_in_total"] = amount["lines_not_in_total"]
    if amount["currency_conversion_failed"]:
        data["note"] = "There was no exchange rate for some prices"
    return data


def stockout_date(result, run):
    if result.days_until_stockout is None:
        return None
    try:
        return local_date(run.completed_at) + timedelta(days=result.days_until_stockout)
    except OverflowError:
        return None


def check_arguments(schema, arguments):
    """Return valid arguments. Models do not always follow the schema."""
    if arguments is None:
        raise ToolError("The arguments must be a JSON object")
    properties = schema["properties"]
    if unknown := sorted(set(arguments) - set(properties)):
        raise ToolError(f"Unknown arguments: {', '.join(unknown)}. Available: {', '.join(properties) or 'none'}")

    checked = {}
    for name, value in arguments.items():
        if value is None or value == "":
            continue
        rules = properties[name]
        if rules["type"] == "integer":
            low, high = rules["minimum"], rules["maximum"]
            try:
                number = Decimal(str(value))
                valid = not isinstance(value, bool) and low <= number <= high and number % 1 == 0
            except ArithmeticError:
                valid = False
            if not valid:
                raise ToolError(f"{name} must be a whole number from {low} to {high}")
            value = int(number)
        else:
            value = str(value)[:200]
        checked[name] = value

    if missing := [name for name in schema["required"] if name not in checked]:
        raise ToolError(f"Missing arguments: {', '.join(missing)}")
    return checked


def define(name, label, description, required=(), **properties):
    return {
        "name": name,
        "label": label,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": list(required),
            "additionalProperties": False,
        },
    }


def days(description):
    return {"type": "integer", "minimum": 0, "maximum": 3650, "description": description}


def text(description):
    return {"type": "string", "description": description}


SUPPLIER_TOOLS = {"get_purchasing_report"}

TOOLS = [
    define(
        "get_latest_run",
        "Latest analysis",
        "The date, settings and summary of the latest analysis: how many parts were analysed, are low "
        "on stock, are at risk of running out, need ordering and need building.",
    ),
    define(
        "get_parts_to_order",
        "Parts to order",
        "The parts which should be purchased within a number of days, most urgent first, with the "
        "recommended quantity and the date by which to order. Use this for questions such as "
        "'What should I order this week?'.",
        days_ahead=days("Include parts which must be ordered within this many days. Default 7"),
    ),
    define(
        "get_parts_to_build",
        "Parts to build",
        "The parts which should be manufactured within a number of days, most urgent first, with the "
        "recommended quantity and the date by which to start.",
        days_ahead=days("Include parts which must be built within this many days. Default 7"),
    ),
    define(
        "get_stockout_forecast",
        "Stockout forecast",
        "All parts which are forecast to run out, soonest first. Use this for questions such as "
        "'Which parts will run out first?'. For a question about a single part, use get_part_forecast.",
        within_days=days("Only if the question mentions a period: include parts which run out within this many days"),
    ),
    define(
        "get_low_stock_parts",
        "Low stock",
        "The parts of which the stock is below the minimum stock.",
    ),
    define(
        "get_part_forecast",
        "Part forecast",
        "Everything known about one part: stock, usage, when it runs out, and the recommendation. Use "
        "this for questions such as 'When will the battery run out?'.",
        required=["part"],
        part=text("The name, IPN or ID of the part"),
    ),
    define(
        "search_parts",
        "Part search",
        "Find parts by their name or IPN (internal part number).",
        required=["query"],
        query=text("Words which the name or IPN contains"),
    ),
    define(
        "get_purchasing_report",
        "Purchasing report",
        "The parts which need ordering now, grouped by supplier, with prices, the total for each "
        "supplier and the total for all suppliers.",
        supplier=text("Only include suppliers of which the name contains this. Default: all"),
    ),
]
LABELS = {tool["name"]: tool["label"] for tool in TOOLS}
