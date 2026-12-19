from InvenTree.unit_test import InvenTreeAPITestCase
from plugin.models import PluginConfig
from plugin.registry import registry

SLUG = "ai-inventory-assistant"


class PluginTestCase(InvenTreeAPITestCase):
    """Test case for which the plugin is active."""

    def setUp(self):
        super().setUp()
        registry.get_plugin_config(SLUG)  # Created if it does not exist
        # Saving the model would instead reload all plugins, for every test
        PluginConfig.objects.filter(key=SLUG).update(active=True)
        registry._update_urls()
        self.plugin = registry.get_plugin(SLUG)
