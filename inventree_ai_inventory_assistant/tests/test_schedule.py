"""Tests for scheduled analysis runs."""

from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.module_loading import import_string

from common.models import NotificationMessage
from django_q.models import Schedule
from part.models import Part

from .. import analysis, models
from .base import PurchasingTestCase

RUNS = "/plugin/ai-inventory-assistant/api/v1/analysis-runs/"
CATEGORY = "ai_inventory.purchasing"


class ScheduledAnalysisTest(PurchasingTestCase):
    def setUp(self):
        super().setUp()
        self.plugin.set_setting("SCHEDULED_ANALYSIS_ENABLED", True)
        self.plugin.set_setting("SCHEDULE_NOTIFY_GROUP", self.group.pk)

    def run_task(self):
        """Run the task as the background worker does, and return the number of runs."""
        import_string(self.plugin.SCHEDULED_TASKS["scheduled_analysis"]["func"])()
        return models.InventoryAnalysisRun.objects.count()

    def age_runs(self, days):
        models.InventoryAnalysisRun.objects.update(created_at=timezone.now() - timedelta(days=days))

    def messages(self):
        return NotificationMessage.objects.filter(category=CATEGORY)

    def test_task_is_registered(self):
        self.plugin.register_tasks()
        task = Schedule.objects.get(name="plugin.ai-inventory-assistant.scheduled_analysis")
        self.assertEqual(task.schedule_type, Schedule.DAILY)
        self.assertTrue(callable(import_string(task.func)))

    def test_defaults(self):
        self.assertIs(self.plugin.SETTINGS["SCHEDULED_ANALYSIS_ENABLED"]["default"], False)
        self.assertEqual(self.plugin.get_setting("SCHEDULE_FREQUENCY"), "daily")
        with self.assertRaises(ValidationError):
            self.plugin.set_setting("SCHEDULE_FREQUENCY", "hourly")

    def test_disabled(self):
        self.plugin.set_setting("SCHEDULED_ANALYSIS_ENABLED", False)
        self.assertEqual(self.run_task(), 0)
        self.assertFalse(self.messages().exists())

    def test_enabled(self):
        self.assertEqual(self.run_task(), 1)
        run = models.InventoryAnalysisRun.objects.get()
        self.assertEqual((run.status, run.created_by), ("completed", None), run.error_message)
        self.assertEqual(run.results.count(), 1)

        message = self.messages().get()
        self.assertEqual(message.user, self.user)
        self.assertEqual(message.message, "Parts which need ordering: 1")

        # The link can be opened by the user who was notified
        path = f"{RUNS}{run.pk}/purchasing-report/"
        self.assertEqual(self.get(path).data["run_id"], run.pk)
        self.assertIs(self.get(RUNS).data["results"][0]["scheduled"], True)

    def test_link(self):
        with mock.patch("common.notifications.trigger_notification") as trigger:
            self.run_task()
        run = models.InventoryAnalysisRun.objects.get()
        link = trigger.call_args.kwargs["context"]["link"]
        self.assertTrue(link.startswith("http"), link)
        self.assertTrue(link.endswith(f"{RUNS}{run.pk}/purchasing-report/"), link)

    def test_daily(self):
        self.assertEqual(self.run_task(), 1)
        # At most once each day
        self.assertEqual(self.run_task(), 1)
        self.age_runs(days=1)
        self.assertEqual(self.run_task(), 2)

    def test_weekly(self):
        self.plugin.set_setting("SCHEDULE_FREQUENCY", "weekly")
        self.assertEqual(self.run_task(), 1)
        self.age_runs(days=6)
        self.assertEqual(self.run_task(), 1)
        self.age_runs(days=7)
        self.assertEqual(self.run_task(), 2)

    def test_failed_run_is_repeated(self):
        with mock.patch.object(analysis, "analyse", side_effect=ValueError):
            self.assertEqual(self.run_task(), 1)
        self.assertFalse(self.messages().exists())
        self.assertEqual(self.run_task(), 2)

    def test_runs_of_users_do_not_count(self):
        self.post(RUNS, {})
        self.assertFalse(self.messages().exists())
        self.assertEqual(self.run_task(), 2)

    def test_nothing_needs_ordering(self):
        Part.objects.update(active=False)
        self.assertEqual(self.run_task(), 1)
        self.assertFalse(self.messages().exists())

    def test_forecasting_is_off(self):
        self.plugin.set_setting("FORECASTING_ENABLED", False)
        self.assertEqual(self.run_task(), 1)
        self.assertEqual(models.InventoryAnalysisRun.objects.get().status, "completed")
        self.assertFalse(self.messages().exists())

    def test_only_members_who_can_open_the_report_are_notified(self):
        group = Group.objects.create(name="Buyers")
        users = get_user_model().objects
        # Has no roles, so could not open the report
        users.create_user("visitor", "visitor@example.org", "password").groups.add(group)
        self.plugin.set_setting("SCHEDULE_NOTIFY_GROUP", group.pk)
        self.run_task()
        self.assertFalse(self.messages().exists())

        users.create_superuser("buyer", "buyer@example.org", "password").groups.add(group)
        users.create_superuser("leaver", "leaver@example.org", "password", is_active=False).groups.add(group)
        self.age_runs(days=1)
        self.run_task()
        self.assertEqual([message.user.username for message in self.messages()], ["buyer"])

    def test_no_group(self):
        for group in ("", "999999"):
            with self.subTest(group=group):
                self.plugin.set_setting("SCHEDULE_NOTIFY_GROUP", group)
                self.run_task()
                self.age_runs(days=1)
                self.assertFalse(self.messages().exists())
        self.assertEqual(models.InventoryAnalysisRun.objects.filter(status="completed").count(), 2)
