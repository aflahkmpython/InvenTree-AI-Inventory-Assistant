from django.core.cache import cache

from djmoney.money import Money

from common.settings import set_global_setting
from company.models import Company, SupplierPart, SupplierPriceBreak
from InvenTree.unit_test import InvenTreeAPITestCase
from part.models import Part
from plugin.models import PluginConfig
from plugin.registry import registry
from stock.models import StockItem

SLUG = "ai-inventory-assistant"
# Patched by name, as test_registry replaces the modules of the plugin
ANALYSIS = "inventree_ai_inventory_assistant.analysis"


class PluginTestCase(InvenTreeAPITestCase):
    """Test case for which the plugin is active."""

    def setUp(self):
        super().setUp()
        # Exchange rates are cached, so would otherwise be kept from earlier tests
        cache.clear()
        registry.get_plugin_config(SLUG)  # Created if it does not exist
        # Saving the model would instead reload all plugins, for every test
        PluginConfig.objects.filter(key=SLUG).update(active=True)
        registry._update_urls()
        self.plugin = registry.get_plugin(SLUG)


class PurchasingTestCase(PluginTestCase):
    """Test case with a part which needs ordering."""

    roles = ["part.view", "stock.view", "purchase_order.view"]

    def setUp(self):
        super().setUp()
        self.plugin.set_setting("FORECASTING_ENABLED", True)
        set_global_setting("INVENTREE_DEFAULT_CURRENCY", "USD")
        # 48 are required
        self.part = self.add_part("Resistor")

    def add_part(self, name, **kwargs):
        part = Part.objects.create(name=name, description="Test part", minimum_stock=50, **kwargs)
        StockItem.objects.create(part=part, quantity=2)
        return part

    def supply(self, name, breaks=None, currency="USD", part=None, **kwargs):
        supplier, _ = Company.objects.get_or_create(name=name, is_supplier=True)
        supplier_part = SupplierPart.objects.create(
            part=part or self.part, supplier=supplier, SKU=f"{name}-1", **kwargs
        )
        for quantity, price in (breaks or {}).items():
            SupplierPriceBreak.objects.create(
                part=supplier_part, quantity=quantity, price=Money(price, currency)
            )
        return supplier_part
