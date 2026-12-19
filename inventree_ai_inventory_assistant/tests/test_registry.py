"""Tests for loading the plugin. Reloading replaces the plugin's modules, so they are not imported here."""

from django.core.management import call_command
from django.utils.module_loading import import_string

from django_q.models import Schedule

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

            task = Schedule.objects.get(name="plugin.ai-inventory-assistant.scheduled_analysis")
            self.assertEqual(task.schedule_type, Schedule.DAILY)
            # The task does nothing, as scheduled runs are not enabled
            import_string(task.func)()
            self.assertEqual(self.get(RUNS).data["results"][0]["id"], run["id"])

    def test_admin(self):
        from django.contrib import admin

        names = {model.__name__ for model in admin.site._registry}
        self.assertLessEqual({"InventoryAnalysisRun", "InventoryAnalysisResult"}, names)

    def test_migrations_are_complete(self):
        call_command("makemigrations", "inventree_ai_inventory_assistant", check=True, dry_run=True, verbosity=0)
