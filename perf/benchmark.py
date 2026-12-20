"""Measure the analysis, the results API and the purchasing report on the current database.

Run from the InvenTree backend directory, after generate_dataset.py, with the plugin installed:

    python manage.py shell < /path/to/perf/benchmark.py

Each request is timed PERF_REPEAT times (default 5), and the median is reported with the number
of database queries. Analysis runs are created by a superuser and executed synchronously.
"""

import os
import statistics
import time

from django.contrib.auth import get_user_model
from django.db import connection, reset_queries
from django.test.utils import CaptureQueriesContext

from rest_framework.test import APIClient

from plugin.models import PluginConfig
from plugin.registry import registry

SLUG = "ai-inventory-assistant"
REPEAT = int(os.environ.get("PERF_REPEAT", 5))
API = f"/plugin/{SLUG}/api/v1"

config = registry.get_plugin_config(SLUG)
if not config.active:
    config.active = True
    config.save()
plugin = registry.get_plugin(SLUG)
plugin.set_setting("FORECASTING_ENABLED", True)

from inventree_ai_inventory_assistant import analysis, models  # noqa: E402

user = get_user_model().objects.filter(is_superuser=True).first()
client = APIClient()
# A session, as InvenTree checks the login in a middleware before the API does
client.force_login(user)
rows = []


def measure(label, function, repeat=REPEAT):
    times, queries = [], 0
    for _ in range(repeat):
        reset_queries()
        with CaptureQueriesContext(connection) as captured:
            started = time.perf_counter()
            outcome = function()
            times.append(time.perf_counter() - started)
        queries = len(captured)
    rows.append((label, statistics.median(times), queries))
    print(f"{label:<55} {statistics.median(times) * 1000:9.1f} ms {queries:6d} queries", flush=True)
    return outcome


def run_analysis(**overrides):
    def execute():
        run = analysis.create_run(plugin, user, overrides)
        analysis.execute_run(run.pk)
        run.refresh_from_db()
        assert run.status == "completed", run.error_message
        return run

    return execute


def get(path, **params):
    def request():
        response = client.get(f"{API}/{path}", params)
        assert response.status_code == 200, (path, response.status_code, response.content[:500])
        return response

    return request


measure("Analysis run, 365 days of history", run_analysis(history_days=365), repeat=min(REPEAT, 3))
run = measure("Analysis run, 90 days of history (default)", run_analysis(), repeat=min(REPEAT, 3))
print("Summary:", run.summary, flush=True)
results = f"analysis-runs/{run.pk}/results/"
report = f"analysis-runs/{run.pk}/purchasing-report/"

measure("Results: first page (default order)", get(results, limit=50))
measure("Results: last page", get(results, limit=50, offset=run.summary["parts_analysed"] - 50))
measure("Results: needs_ordering filter", get(results, limit=50, needs_ordering="true"))
measure("Results: sorted by days_until_stockout", get(results, limit=50, ordering="-days_until_stockout"))
measure("Results: search", get(results, limit=50, search="Part 01"))
measure("Results: page of 500", get(results, limit=500))
measure("Runs list", get("analysis-runs/", limit=1, status="completed"))
measure("Purchasing report (JSON)", get(report))
measure("Purchasing report (CSV)", get(report, format="csv"))
part_id = models.InventoryAnalysisResult.objects.filter(run=run).values_list("part_id", flat=True).first()
measure("Latest result of a part", get(f"parts/{part_id}/latest-result/"))
measure("Assistant status", get("assistant/"))

from inventree_ai_inventory_assistant.assistant_tools import Tools  # noqa: E402

tools = Tools(user, show_suppliers=True)
for name, arguments in (
    ("get_parts_to_order", {}),
    ("get_stockout_forecast", {}),
    ("get_low_stock_parts", {}),
    ("get_part_forecast", {"part": "Part 00001"}),
    ("search_parts", {"query": "Part 004"}),
    ("get_purchasing_report", {}),
):
    measure(f"Assistant tool: {name}", lambda: tools.call(name, arguments))

print("\n| Measurement | Median | Queries |\n|---|---:|---:|")
for label, seconds, queries in rows:
    print(f"| {label} | {seconds * 1000:,.0f} ms | {queries} |")
