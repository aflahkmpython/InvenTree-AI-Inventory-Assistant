"""Tests for loading the plugin. Reloading replaces the plugin's modules, so they are not imported here."""

from django.core.management import call_command

from plugin.registry import registry

from .base import PluginTestCase

RUNS = "/plugin/ai-inventory-assistant/api/v1/analysis-runs/"


class PluginRegistryTest(PluginTestCase):
    superuser = True

    def test_reload(self):
        for _ in range(2):
            self.assertTrue(
                registry.reload_plugins(full_reload=True, force_reload=True, collect=True, clear_errors=True)
            )
            self.assertIn("ai-inventory-assistant", registry.plugins)
            self.assertNotIn("inventory", str(registry.errors).lower())

            run = self.post(RUNS, {}).data
            self.assertEqual(run["status"], "completed", run)
            self.get(f"{RUNS}{run['id']}/results/")

    def test_admin(self):
        from django.contrib import admin

        names = {model.__name__ for model in admin.site._registry}
        self.assertLessEqual({"InventoryAnalysisRun", "InventoryAnalysisResult"}, names)

    def test_migrations_are_complete(self):
        call_command("makemigrations", "inventree_ai_inventory_assistant", check=True, dry_run=True, verbosity=0)
