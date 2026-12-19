"""Read-only integration with InvenTree's internal stock model."""

from stock.models import StockItem


def stock_items_for_user(user):
    if not user.is_authenticated or not user.has_perm("stock.view_stockitem"):
        return StockItem.objects.none()
    return StockItem.objects.all()
