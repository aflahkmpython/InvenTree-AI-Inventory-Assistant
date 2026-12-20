from datetime import timedelta

from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.pagination import LimitOffsetPagination, PageNumberPagination
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from . import models
from .analysis import create_run, start_run
from .assistant import AssistantUnavailable, LimitReached, answer, assistant_status
from .permissions import (
    AuthenticatedInventoryPermission,
    InventoryAnalysisPermission,
    SupplierPermission,
    analysis_runs_for_user,
)
from .providers import ProviderError, ProviderTimeout
from .queries import ReportUnavailable, latest_part_result, purchasing_report
from .renderers import ReportCSVRenderer
from .serializers import (
    ChatRequestSerializer,
    PurchasingReportSerializer,
    ResultFilterSerializer,
    ResultSerializer,
    RunFilterSerializer,
    RunRequestSerializer,
    RunSerializer,
)


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT


class StatusView(APIView):
    permission_classes = [AuthenticatedInventoryPermission]
    plugin = None

    def get(self, request):
        return Response(
            {
                "slug": self.plugin.SLUG,
                "version": self.plugin.VERSION,
                "state": "operational",
                # Whether supplier data is provided to this user
                "can_view_suppliers": SupplierPermission().has_permission(request, self),
            }
        )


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


class OffsetPagination(LimitOffsetPagination):
    default_limit = 50
    # The largest page which can be selected in the tables of the web interface
    max_limit = 500


class AnalysisPagination(PageNumberPagination):
    """Accepts 'page' and 'page_size', or 'limit' and 'offset' as used by the InvenTree web interface."""

    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 100

    def paginate_queryset(self, queryset, request, view=None):
        self.by_offset = OffsetPagination() if "limit" in request.query_params else None
        if self.by_offset:
            return self.by_offset.paginate_queryset(queryset, request, view)
        return super().paginate_queryset(queryset, request, view)

    def get_paginated_response(self, data):
        if self.by_offset:
            return self.by_offset.get_paginated_response(data)
        return super().get_paginated_response(data)


# After this time another run may be started, as the background worker may have stopped. As in the web interface.
STALLED_AFTER = timedelta(minutes=5)


class AnalysisRunsView(ListAPIView):
    """List analysis runs (GET), or start a new one (POST).

    Each user may have a single run in progress, so that the background worker cannot be flooded.
    """

    pagination_class = AnalysisPagination
    permission_classes = [InventoryAnalysisPermission]
    serializer_class = RunSerializer
    plugin = None

    def get_queryset(self):
        filters = RunFilterSerializer(data=self.request.query_params.dict())
        filters.is_valid(raise_exception=True)
        return analysis_runs_for_user(self.request.user).filter(**filters.validated_data)

    def post(self, request):
        serializer = RunRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        Run = models.InventoryAnalysisRun
        in_progress = Run.objects.filter(
            created_by=request.user,
            status__in=[Run.Status.PENDING, Run.Status.RUNNING],
            created_at__gt=timezone.now() - STALLED_AFTER,
        )
        if in_progress.exists():
            raise Conflict("An analysis which you started is still in progress")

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
    # Supplier fields are not included, as the order would disclose them
    ordering_fields = (
        "part_name",
        "in_stock",
        "minimum_stock",
        "average_daily_usage",
        "days_until_stockout",
        "recommended_order_quantity",
        "order_by_date",
    )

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

        results = run.results.filter(**selected)
        if search := self.request.query_params.get("search", "").strip():
            results = results.filter(Q(part_name__icontains=search) | Q(part_ipn__icontains=search))

        return results.order_by(
            *self.get_ordering(),
            F("needs_ordering").desc(nulls_last=True),
            F("needs_building").desc(nulls_last=True),
            F("days_until_stockout").asc(nulls_last=True),
            "-low_stock",
            "part_name",
            "pk",
        )


    def get_ordering(self):
        """Return the requested order, if any. As in InvenTree, other values are ignored."""
        ordering = self.request.query_params.get("ordering", "")
        field = ordering.removeprefix("-")
        if field not in self.ordering_fields:
            return []
        if ordering.startswith("-"):
            return [F(field).desc(nulls_last=True)]
        return [F(field).asc(nulls_last=True)]


class PartResultView(APIView):
    """The most recent result for a part, with its run. Both are null if it has not been analysed."""

    permission_classes = [InventoryAnalysisPermission]

    def get(self, request, pk):
        result = latest_part_result(request.user, pk)
        if result is None:
            return Response({"run": None, "result": None})

        context = {"show_suppliers": SupplierPermission().has_permission(request, self)}
        return Response(
            {"run": RunSerializer(result.run).data, "result": ResultSerializer(result, context=context).data}
        )


class PurchasingReportView(APIView):
    """The parts of a run which need ordering, grouped by supplier. Available as JSON or CSV."""

    permission_classes = [InventoryAnalysisPermission, SupplierPermission]
    renderer_classes = [JSONRenderer, ReportCSVRenderer]

    def get(self, request, pk):
        run = get_object_or_404(analysis_runs_for_user(request.user), pk=pk)
        try:
            report = purchasing_report(run)
        except ReportUnavailable as error:
            raise Conflict(str(error)) from None

        if request.accepted_renderer.format != ReportCSVRenderer.format:
            return Response(PurchasingReportSerializer(report).data)

        filename = f"purchasing-report-run-{run.pk}-{report['run_date']}.csv"
        return Response(report, headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    def finalize_response(self, request, response, *args, **kwargs):
        if getattr(response, "exception", False):
            # Errors are always JSON, as they are not a report
            request.accepted_renderer = JSONRenderer()
            request.accepted_media_type = JSONRenderer.media_type
        return super().finalize_response(request, response, *args, **kwargs)


class AssistantView(APIView):
    """Whether the assistant can be used, and where the data of its answers is sent."""

    permission_classes = [InventoryAnalysisPermission]
    plugin = None

    def get(self, request):
        return Response(assistant_status(self.plugin, request.user))


class DailyLimitReached(APIException):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS


class ProviderFailed(APIException):
    status_code = status.HTTP_502_BAD_GATEWAY


class ProviderTimedOut(APIException):
    status_code = status.HTTP_504_GATEWAY_TIMEOUT


class AssistantChatView(APIView):
    """Answer a question from the data of the plugin. Nothing in InvenTree is changed."""

    permission_classes = [InventoryAnalysisPermission]
    plugin = None

    def post(self, request):
        serializer = ChatRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            return Response(
                answer(
                    self.plugin,
                    request.user,
                    serializer.validated_data["messages"],
                    show_suppliers=SupplierPermission().has_permission(request, self),
                )
            )
        except AssistantUnavailable as error:
            raise Conflict(str(error)) from None
        except LimitReached as error:
            raise DailyLimitReached(str(error)) from None
        except ProviderTimeout as error:
            raise ProviderTimedOut(str(error)) from None
        except ProviderError as error:
            raise ProviderFailed(str(error)) from None
