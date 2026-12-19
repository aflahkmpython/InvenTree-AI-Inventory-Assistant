from django.db.models import Q
from InvenTree.permissions import IsAuthenticatedOrReadScope, OASTokenMixin, map_scope
from rest_framework.permissions import BasePermission

from . import models
from .inventory_service import can_view_inventory, can_view_purchasing

# Any authenticated user. OAuth2 tokens also require the general read scope.
AuthenticatedInventoryPermission = IsAuthenticatedOrReadScope


class InventoryAnalysisPermission(OASTokenMixin, BasePermission):
    """Requires permission to view parts and stock, as analysis results disclose both.

    Starting a run does not modify any inventory data, so needs no further permission.
    """

    def has_permission(self, request, view):
        return can_view_inventory(request.user)

    def get_required_alternate_scopes(self, request, view):
        return map_scope(roles=["part", "stock"], override_all_actions="view")


class SupplierPermission(OASTokenMixin, BasePermission):
    """Requires permission to view purchase orders, as InvenTree does for supplier prices."""

    def has_permission(self, request, view):
        return can_view_purchasing(request.user)

    def get_required_alternate_scopes(self, request, view):
        return map_scope(roles=["purchase_order"], override_all_actions="view")


def analysis_runs_for_user(user):
    """Return the user's own runs and all scheduled runs, or every run for staff."""
    runs = models.InventoryAnalysisRun.objects.order_by("-created_at", "-pk")

    if user.is_staff or user.is_superuser:
        return runs
    return runs.filter(Q(created_by=user) | Q(created_by=None))
