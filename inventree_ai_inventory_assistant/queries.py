"""Queries for the results of analysis runs, shared by the API and the assistant."""

from django.db.models import F

from . import models
from .inventory_service import default_currency, exchange_rates, local_date
from .permissions import analysis_runs_for_user
from .reports import build_report


class ReportUnavailable(Exception):
    """There is no report, as an empty one would suggest that nothing needs ordering."""


def completed_runs(user):
    """Return the completed runs which the user may view, latest first."""
    return analysis_runs_for_user(user).filter(status=models.InventoryAnalysisRun.Status.COMPLETED)


def latest_part_result(user, part_id):
    """Return the most recent result for a part, or None if it has not been analysed."""
    return (
        models.InventoryAnalysisResult.objects.filter(part_id=part_id, run__in=completed_runs(user).order_by())
        .select_related("run")
        .order_by("-run__created_at", "-run_id")
        .first()
    )


def purchasing_report(run):
    """Return the parts of a run which need ordering, grouped by supplier."""
    if run.status != run.Status.COMPLETED:
        raise ReportUnavailable(f"The analysis is not complete (status: {run.status})")
    if not run.configuration.get("forecasting_enabled"):
        raise ReportUnavailable("Forecasting was not enabled for this analysis")

    results = run.results.filter(recommended_action="purchase", needs_ordering=True).order_by(
        F("order_by_date").asc(nulls_last=True), "part_name", "pk"
    )
    currency = default_currency()
    return {
        "run_id": run.pk,
        "run_date": local_date(run.completed_at),
        **build_report(results, currency, exchange_rates(currency)),
    }
