from rest_framework.generics import ListAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.serializers import ModelSerializer
from rest_framework.views import APIView

from .models import InventoryAnalysisRun
from .permissions import AuthenticatedInventoryPermission, analysis_runs_for_user


class StatusView(APIView):
    permission_classes = [AuthenticatedInventoryPermission]
    plugin = None

    def get(self, request):
        return Response({"slug": "ai-inventory-assistant", "version": self.plugin.VERSION, "state": "operational"})


class ConfigView(APIView):
    permission_classes = [AuthenticatedInventoryPermission]
    plugin = None

    def get(self, request):
        keys = ("FORECASTING_ENABLED", "DEFAULT_FORECASTING_HORIZON", "MINIMUM_STOCK_THRESHOLD", "STOCKOUT_ALERT_ENABLED")
        return Response({key.lower(): self.plugin.get_setting(key) for key in keys})


class RunSerializer(ModelSerializer):
    class Meta:
        model = InventoryAnalysisRun
        fields = ("id", "status", "created_at", "started_at", "completed_at", "configuration", "error_message")


class RunPagination(PageNumberPagination):
    page_size = 50
    max_page_size = 100


class AnalysisRunsView(ListAPIView):
    pagination_class = RunPagination
    permission_classes = [AuthenticatedInventoryPermission]
    serializer_class = RunSerializer

    def get_queryset(self):
        return analysis_runs_for_user(self.request.user)
