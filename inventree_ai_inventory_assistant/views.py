from django.db.models import F
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .analysis import create_run, start_run
from .inventory_service import exchange_rates, local_date
from .permissions import (
    AuthenticatedInventoryPermission,
    InventoryAnalysisPermission,
    SupplierPermission,
    analysis_runs_for_user,
)
from .renderers import ReportCSVRenderer
from .reports import build_report
from .serializers import (
    PurchasingReportSerializer,
    ResultFilterSerializer,
    ResultSerializer,
    RunRequestSerializer,
    RunSerializer,
)


class StatusView(APIView):
    permission_classes = [AuthenticatedInventoryPermission]
    plugin = None

    def get(self, request):
        return Response({"slug": self.plugin.SLUG, "version": self.plugin.VERSION, "state": "operational"})


class ConfigView(APIView):
    permission_classes = [AuthenticatedInventoryPermission]
    plugin = None

    def get(self, request):
        keys = (
            "FORECASTING_ENABLED",
            "DEFAULT_FORECASTING_HORIZON",
            "USAGE_HISTORY_DAYS",
            "FORECAST_METHOD",
            "DEFAULT_LEAD_TIME",
            "MINIMUM_STOCK_THRESHOLD",
            "STOCKOUT_ALERT_ENABLED",
            "SCHEDULED_ANALYSIS_ENABLED",
            "SCHEDULE_FREQUENCY",
        )
        return Response({key.lower(): self.plugin.get_setting(key) for key in keys})


class AnalysisPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 100


class AnalysisRunsView(ListAPIView):
    """List analysis runs (GET), or start a new one (POST)."""

    pagination_class = AnalysisPagination
    permission_classes = [InventoryAnalysisPermission]
    serializer_class = RunSerializer
    plugin = None

    def get_queryset(self):
        return analysis_runs_for_user(self.request.user)

    def post(self, request):
        serializer = RunRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        run = create_run(self.plugin, request.user, serializer.validated_data)
        start_run(run)

        # The run has already finished if there is no background worker
        run.refresh_from_db()
        return Response(self.get_serializer(run).data, status=status.HTTP_201_CREATED)


class AnalysisRunView(RetrieveAPIView):
    permission_classes = [InventoryAnalysisPermission]
    serializer_class = RunSerializer

    def get_queryset(self):
        return analysis_runs_for_user(self.request.user)


class AnalysisResultsView(ListAPIView):
    """List the results of a run: parts which need ordering first, then building, then by stockout."""

    pagination_class = AnalysisPagination
    permission_classes = [InventoryAnalysisPermission]
    serializer_class = ResultSerializer

    def can_view_suppliers(self):
        return SupplierPermission().has_permission(self.request, self)

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "show_suppliers": self.can_view_suppliers()}

    def get_queryset(self):
        run = get_object_or_404(analysis_runs_for_user(self.request.user), pk=self.kwargs["pk"])

        filters = ResultFilterSerializer(data=self.request.query_params.dict())
        filters.is_valid(raise_exception=True)
        selected = {key: value for key, value in filters.validated_data.items() if value is not None}

        if "supplier" in selected:
            if not self.can_view_suppliers():
                raise PermissionDenied("Permission to view purchase orders is required")
            selected["suggested_supplier_id"] = selected.pop("supplier")

        return run.results.filter(**selected).order_by(
            F("needs_ordering").desc(nulls_last=True),
            F("needs_building").desc(nulls_last=True),
            F("days_until_stockout").asc(nulls_last=True),
            "-low_stock",
            "part_name",
            "pk",
        )


class ReportUnavailable(APIException):
    status_code = status.HTTP_409_CONFLICT


class PurchasingReportView(APIView):
    """The parts of a run which need ordering, grouped by supplier. Available as JSON or CSV."""

    permission_classes = [InventoryAnalysisPermission, SupplierPermission]
    renderer_classes = [JSONRenderer, ReportCSVRenderer]

    def get(self, request, pk):
        from common.currency import currency_code_default

        run = get_object_or_404(analysis_runs_for_user(request.user), pk=pk)

        # An empty report would suggest that nothing needs ordering
        if run.status != run.Status.COMPLETED:
            raise ReportUnavailable(f"The analysis is not complete (status: {run.status})")
        if not run.configuration.get("forecasting_enabled"):
            raise ReportUnavailable("Forecasting was not enabled for this analysis")

        results = run.results.filter(recommended_action="purchase", needs_ordering=True).order_by(
            F("order_by_date").asc(nulls_last=True), "part_name", "pk"
        )
        currency = currency_code_default()
        run_date = local_date(run.completed_at)
        report = {
            "run_id": run.pk,
            "run_date": run_date,
            **build_report(results, currency, exchange_rates(currency)),
        }

        if request.accepted_renderer.format != ReportCSVRenderer.format:
            return Response(PurchasingReportSerializer(report).data)

        filename = f"purchasing-report-run-{run.pk}-{run_date}.csv"
        return Response(report, headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    def finalize_response(self, request, response, *args, **kwargs):
        if getattr(response, "exception", False):
            # Errors are always JSON, as they are not a report
            request.accepted_renderer = JSONRenderer()
            request.accepted_media_type = JSONRenderer.media_type
        return super().finalize_response(request, response, *args, **kwargs)
