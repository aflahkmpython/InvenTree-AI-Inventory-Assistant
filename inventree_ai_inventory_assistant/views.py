from django.db.models import F
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from .analysis import create_run, start_run
from .permissions import (
    AuthenticatedInventoryPermission,
    InventoryAnalysisPermission,
    SupplierPermission,
    analysis_runs_for_user,
)
from .serializers import (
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
