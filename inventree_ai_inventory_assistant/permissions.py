from rest_framework.permissions import BasePermission


class AuthenticatedInventoryPermission(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)


def analysis_runs_for_user(user):
    from .models import InventoryAnalysisRun

    if user.is_staff or user.is_superuser:
        return InventoryAnalysisRun.objects.all()
    return InventoryAnalysisRun.objects.filter(created_by=user)
