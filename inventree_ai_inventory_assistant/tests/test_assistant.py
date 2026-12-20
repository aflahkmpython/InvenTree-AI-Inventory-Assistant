"""Tests for the assistant. The provider is replaced, so nothing is sent to a real one."""

import json
from datetime import timedelta
from importlib import import_module
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import transaction

from common.models import InvenTreeSetting
from InvenTree.helpers import current_date
from part.models import Part
from plugin.models import PluginSetting

from .. import models
from .base import PurchasingTestCase

PACKAGE = "inventree_ai_inventory_assistant"
BASE = "/plugin/ai-inventory-assistant/api/v1/"
CHAT = BASE + "assistant/chat/"
RUNS = BASE + "analysis-runs/"
SETTINGS = "/api/plugins/ai-inventory-assistant/settings/"


def module(name):
    """Return a module as used by the plugin, which test_registry replaces."""
    return import_module(f"{PACKAGE}.{name}")


class AssistantTestCase(PurchasingTestCase):
    """The replies of the provider are listed by each test."""

    def setUp(self):
        super().setUp()
        self.plugin.set_setting("ASSISTANT_ENABLED", True)
        self.user.is_staff = False
        self.user.save()

        providers = module("providers")
        test = self
        self.replies = []
        self.conversations = []
        self.token_limits = []

        class FakeProvider(providers.Provider):
            name = "ollama"
            label = "Fake"
            external = False
            is_configured = True

            def add_tool_outputs(self, conversation, outputs):
                conversation.messages.append(outputs)

            def complete(self, conversation, max_tokens, deadline):
                if not any(conversation is other for other in test.conversations):
                    test.conversations.append(conversation)
                test.token_limits.append(max_tokens)
                reply = test.replies.pop(0)
                if isinstance(reply, Exception):
                    raise reply
                return reply

        patcher = mock.patch.dict(f"{PACKAGE}.assistant.PROVIDERS", {"ollama": FakeProvider})
        patcher.start()
        self.addCleanup(patcher.stop)
        # Nothing may be sent by accident
        network = mock.patch("requests.sessions.Session.request", side_effect=AssertionError("network"))
        network.start()
        self.addCleanup(network.stop)

    def start_run(self):
        return self.post(RUNS, {}).data["id"]

    def says(self, text, tokens=10):
        self.replies.append(module("providers").Reply(text, [], 100, tokens))

    def calls(self, *calls, tokens=10):
        providers = module("providers")
        self.replies.append(
            providers.Reply(
                "", [providers.ToolCall(f"c{i}", *call) for i, call in enumerate(calls)], 100, tokens
            )
        )

    def ask(self, question="What should I order?", code=200):
        return self.post(CHAT, {"messages": [{"role": "user", "content": question}]}, expected_code=code).data

    def use(self, tool, code=200, **arguments):
        """Have the model call a tool, and return the source of the answer."""
        self.calls((tool, arguments))
        self.says("Done.")
        (source,) = self.ask()["sources"]
        return source

    def outputs(self):
        """Return what the model received from the tools."""
        return [o for c in self.conversations for m in c.messages if isinstance(m, list) for o in m]


class ChatTest(AssistantTestCase):
    def test_answer_from_tool(self):
        self.supply("Acme", {1: "0.5"})
        run = self.start_run()
        self.calls(("get_parts_to_order", {"days_ahead": 7}))
        self.says("Order 48 of Resistor from Acme for 24 USD.")
        data = self.ask()

        self.assertEqual(data["answer"], "Order 48 of Resistor from Acme for 24 USD.")
        self.assertFalse(data["withheld"])
        self.assertEqual(data["provider"], "Fake")
        (source,) = data["sources"]
        self.assertEqual((source["tool"], source["label"]), ("get_parts_to_order", "Parts to order"))
        self.assertEqual(source["arguments"], {"days_ahead": 7})
        self.assertEqual(source["data"]["run"]["id"], run)
        (part,) = source["data"]["parts"]
        self.assertEqual((part["part_name"], part["recommended_quantity"]), ("Resistor", "48"))
        self.assertEqual((part["suggested_supplier"], part["total_price"]), ("Acme", "24"))

        # The model received the same data
        (output,) = self.outputs()
        self.assertEqual(json.loads(output.content), source["data"])

    def test_parts_which_are_left_out(self):
        self.add_part("Capacitor", IPN="C-1")
        self.start_run()
        for answer, named in (("Resistor and C-1", 2), ("Only the resistor", 1), ("Resistors", 0)):
            self.calls(("get_parts_to_order", {}))
            self.says(answer)
            (source,) = self.ask()["sources"]
            self.assertEqual((source["data"]["total"], source["parts_named"]), (2, named))

    def test_part_is_named_as_in_the_question(self):
        self.start_run()
        self.calls(("get_part_forecast", {"part": "resis"}))
        self.says("There are 2 of the resis.")
        self.assertEqual(self.ask()["sources"][0]["parts_named"], 1)

    def test_several_tools(self):
        self.start_run()
        self.calls(("get_latest_run", {}), ("search_parts", {"query": "resis"}))
        self.calls(("get_part_forecast", {"part": "Resistor"}))
        self.says("Done.")
        self.assertEqual(
            [source["tool"] for source in self.ask()["sources"]],
            ["get_latest_run", "search_parts", "get_part_forecast"],
        )

    def test_history(self):
        messages = [
            {"role": "user", "content": "First question"},
            {"role": "assistant", "content": "First answer"},
            {"role": "user", "content": "Second question"},
        ]
        self.says("Second answer")
        self.assertEqual(self.post(CHAT, {"messages": messages}, expected_code=200).data["sources"], [])
        self.assertEqual(self.conversations[0].messages[:3], messages)

    def test_no_user_details_are_sent(self):
        self.says("Hello")
        self.ask("Hi")
        conversation = self.conversations[0]
        sent = json.dumps([conversation.system, conversation.tools, conversation.messages])
        self.assertNotIn(self.user.username, sent)
        self.assertNotIn(self.user.email, sent)

    def test_invalid_requests(self):
        user = {"role": "user", "content": "Hi"}
        for messages in (
            None,
            [],
            [{"role": "user", "content": ""}],
            [{"role": "system", "content": "Hi"}],
            [{"role": "assistant", "content": "Hi"}, user],
            [user, {"role": "assistant", "content": "Hi"}],
            [{"role": "user", "content": "x" * 8001}],
            [user] * 21,
        ):
            self.post(CHAT, {"messages": messages}, expected_code=400)
        self.assertEqual(models.AssistantUsage.objects.count(), 0)


class GroundingTest(AssistantTestCase):
    def test_invented_number_is_corrected(self):
        self.start_run()
        self.calls(("get_parts_to_order", {}))
        self.says("Order 5000 of Resistor.")
        self.says("Order 48 of Resistor.")
        data = self.ask()
        self.assertEqual(data["answer"], "Order 48 of Resistor.")
        self.assertIn("5000", self.conversations[0].messages[-1]["content"])

    def test_invented_number_is_withheld(self):
        self.start_run()
        self.calls(("get_parts_to_order", {}))
        self.says("Order 5000 of Resistor.")
        self.says("Order 5001 of Resistor.")
        data = self.ask()
        self.assertTrue(data["withheld"])
        self.assertNotIn("500", data["answer"])
        # The actual data is still shown
        self.assertEqual(data["sources"][0]["data"]["total"], 1)

    def test_number_of_another_part_is_withheld(self):
        capacitor = self.add_part("Capacitor")
        run = self.start_run()
        models.InventoryAnalysisResult.objects.filter(run=run, part_id=capacitor.pk).update(
            recommended_order_quantity=77
        )
        for answer, withheld in (("Resistor: 48\nCapacitor: 77", False), ("Resistor: 77\nCapacitor: 48", True)):
            self.calls(("get_parts_to_order", {}))
            self.says(answer)
            if withheld:
                self.says(answer)
            self.assertEqual(self.ask()["withheld"], withheld)

    def test_invented_number_without_tools(self):
        self.says("You have 250 resistors.")
        self.says("You have 250 resistors.")
        self.assertTrue(self.ask()["withheld"])


class MissingDataTest(AssistantTestCase):
    def check_missing(self, text, tool, **arguments):
        source = self.use(tool, **arguments)
        self.assertIsNone(source["data"])
        self.assertIn(text, source["error"])
        self.assertEqual(source["arguments"], arguments)
        output = self.outputs()[-1]
        self.assertTrue(output.is_error)
        self.assertIn(text, json.loads(output.content)["error"])

    def test_no_runs(self):
        for tool in (
            "get_latest_run",
            "get_parts_to_order",
            "get_parts_to_build",
            "get_stockout_forecast",
            "get_low_stock_parts",
            "get_purchasing_report",
        ):
            self.check_missing("no analysis has been completed", tool)
        self.check_missing("has not been analysed", "get_part_forecast", part="Resistor")
        self.assertFalse(self.use("search_parts", query="Resistor")["data"]["parts"][0]["in_latest_run"])

    def test_forecasting_off(self):
        self.plugin.set_setting("FORECASTING_ENABLED", False)
        self.start_run()
        for tool in ("get_parts_to_order", "get_parts_to_build", "get_stockout_forecast"):
            self.check_missing("forecasting was not enabled", tool)
        self.check_missing("Forecasting was not enabled", "get_purchasing_report")
        data = self.use("get_part_forecast", part="Resistor")["data"]
        self.assertIn("there is no forecast", data["note"])
        self.assertEqual(self.use("get_low_stock_parts")["data"]["total"], 1)

    def test_no_usage(self):
        self.start_run()
        data = self.use("get_part_forecast", part="Resistor")["data"]
        self.assertIn("not known when", data["note"])
        self.assertIsNone(data["parts"][0]["days_until_stockout"])
        data = self.use("get_stockout_forecast")["data"]
        self.assertEqual((data["total"], data["parts_without_usage"]), (0, 1))

    def test_unknown_part(self):
        self.check_missing("no part was found", "get_part_forecast", part="Flux capacitor")
        self.check_missing("no part was found", "get_part_forecast", part="999999")

    def test_unknown_supplier(self):
        self.supply("Acme", {1: 1})
        self.start_run()
        self.check_missing("Suppliers in the report: Acme", "get_purchasing_report", supplier="Bolt")


class ToolTest(AssistantTestCase):
    def test_purchasing_report(self):
        capacitor = self.add_part("Capacitor")
        self.add_part("Inductor")
        self.supply("Acme", {1: 2})
        self.supply("Bolt", {1: 1}, part=capacitor)
        self.start_run()

        data = self.use("get_purchasing_report")["data"]
        self.assertEqual(
            [(group["supplier"], group["total_price"]) for group in data["suppliers"]],
            [("Acme", "96"), ("Bolt", "48"), ("No supplier", None)],
        )
        self.assertEqual(
            data["all_suppliers"],
            {"number_of_suppliers": 3, "total_price": "144", "parts_without_price_not_in_total": 1},
        )
        data = self.use("get_purchasing_report", supplier="acme")["data"]
        self.assertEqual([part["part_name"] for part in data["parts"]], ["Resistor"])
        # The total of all suppliers would be misleading
        self.assertNotIn("all_suppliers", data)

    def test_stockout_forecast(self):
        later, sooner = self.add_part("Later"), self.add_part("Sooner")
        run = self.start_run()
        for part, days in ((later, 9), (sooner, 3)):
            models.InventoryAnalysisResult.objects.filter(run=run, part_id=part.pk).update(
                days_until_stockout=days
            )
        data = self.use("get_stockout_forecast")["data"]
        self.assertEqual([part["part_name"] for part in data["parts"]], ["Sooner", "Later"])
        self.assertEqual(
            data["parts"][0]["expected_stockout_date"], (current_date() + timedelta(days=3)).isoformat()
        )
        self.assertEqual(self.use("get_stockout_forecast", within_days=5)["data"]["total"], 1)
        # An empty list must not suggest that nothing will run out
        data = self.use("get_stockout_forecast", within_days=1)["data"]
        self.assertEqual(data["total"], 0)
        self.assertIn("The first to run out is Sooner, in 3 days", data["note"])

    def test_days_ahead(self):
        run = self.start_run()
        models.InventoryAnalysisResult.objects.filter(run=run).update(
            needs_ordering=False, order_by_date=current_date() + timedelta(days=5)
        )
        self.assertEqual(self.use("get_parts_to_order", days_ahead=4)["data"]["total"], 0)
        self.assertEqual(self.use("get_parts_to_order")["data"]["total"], 1)
        self.assertEqual(self.use("get_parts_to_build")["data"]["total"], 0)

    def test_rows_are_limited(self):
        Part.objects.bulk_create(
            Part(name=f"Screw {i}", description="", level=0, lft=0, rght=0, tree_id=0) for i in range(25)
        )
        data = self.use("search_parts", query="screw")["data"]
        self.assertEqual((data["total"], data["shown"], len(data["parts"])), (25, 20, 20))
        self.assertIn("first 20 of 25", data["note"])

    def test_find_part(self):
        other = self.add_part("Resistor 10k", IPN="R-10")
        self.start_run()
        # An exact name is preferred to the parts which contain it
        for text, part in (("resistor", self.part), ("R-10", other), (str(other.pk), other), ("10k res", other)):
            data = self.use("get_part_forecast", part=text)["data"]
            self.assertEqual(data["parts"][0]["part_id"], part.pk, text)
        self.assertIn("Several parts match", self.use("get_part_forecast", part="resis")["error"])

    def test_invalid_calls(self):
        for tool, arguments, error in (
            ("get_parts_to_order", {"days_ahead": -1}, "whole number"),
            ("get_parts_to_order", {"days_ahead": True}, "whole number"),
            ("get_parts_to_order", {"days_ahead": "1e999999"}, "whole number"),
            ("get_parts_to_order", {"supplier": "x"}, "Unknown arguments"),
            ("get_part_forecast", {}, "Missing arguments"),
            ("get_parts_to_order", None, "JSON object"),
        ):
            self.calls((tool, arguments))
            self.says("Sorry.")
            (source,) = self.ask()["sources"]
            self.assertIn(error, source["error"])

        self.calls(("delete_part", {"part": "Resistor"}))
        self.says("Sorry.")
        self.assertEqual(self.ask()["sources"], [])
        self.assertIn("There is no tool", self.outputs()[-1].content)


class PermissionsTest(AssistantTestCase):
    roles = ["part.view", "stock.view"]

    def test_no_supplier_data(self):
        self.supply("Acme", {1: "7.77"})
        self.start_run()
        for tool, arguments in (
            ("get_latest_run", {}),
            ("get_parts_to_order", {}),
            ("get_stockout_forecast", {}),
            ("get_part_forecast", {"part": "Resistor"}),
            ("search_parts", {"query": "Resistor"}),
            ("get_purchasing_report", {}),
        ):
            self.calls((tool, arguments))
        self.says("Done.")
        # More than can be done for a single answer
        with mock.patch(f"{PACKAGE}.assistant.MAX_ROUNDS", 7):
            self.ask()

        received = " ".join(output.content for output in self.outputs())
        self.assertIn("Resistor", received)
        for secret in ("Acme", "7.77", "supplier", "price"):
            self.assertNotIn(secret, received)

        conversation = self.conversations[0]
        self.assertNotIn("get_purchasing_report", [tool["name"] for tool in conversation.tools])
        self.assertIn("permission to view purchase orders is required", conversation.system)

    def test_inventory_permission_is_required(self):
        self.assignRole("stock.view")
        self.client.logout()
        self.post(CHAT, {"messages": [{"role": "user", "content": "Hi"}]}, expected_code=401)
        user = get_user_model().objects.create_user("other", "other@example.org", "password")
        self.client.force_login(user)
        self.ask(code=403)
        self.get(BASE + "assistant/", expected_code=403)
        self.assertEqual(self.conversations, [])

    def test_runs_of_other_users(self):
        run = self.start_run()
        other = get_user_model().objects.create_user("other", "other@example.org", "password")
        models.InventoryAnalysisRun.objects.filter(pk=run).update(created_by=other)
        self.assertIn("no analysis", self.use("get_latest_run")["error"])
        self.assertIn("not been analysed", self.use("get_part_forecast", part="Resistor")["error"])
        self.assertFalse(self.use("search_parts", query="Resistor")["data"]["parts"][0]["in_latest_run"])


class ReadOnlyTest(AssistantTestCase):
    def test_tools_do_not_write(self):
        """No tool runs a query which writes, even if a setting does not exist yet."""
        self.supply("Acme", {1: 1})
        self.start_run()
        InvenTreeSetting.objects.all().delete()
        tools_module = module("assistant_tools")
        tools = tools_module.Tools(self.user, show_suppliers=True)
        arguments = {"get_part_forecast": {"part": "Resistor"}, "search_parts": {"query": "Resistor"}}
        for tool in tools_module.TOOLS:
            # An error would be raised by the attempt
            _, data = tools.call(tool["name"], arguments.get(tool["name"], {}))
            self.assertTrue(data, tool["name"])
        self.assertEqual(InvenTreeSetting.objects.count(), 0)

    def test_writing_is_blocked(self):
        tools = module("assistant_tools")
        for write in (
            lambda: Part.objects.filter(pk=self.part.pk).update(name="Changed"),
            lambda: Part.objects.filter(pk=self.part.pk)._raw_delete("default"),
            lambda: models.AssistantUsage.objects.create(user_id=self.user.pk, date=current_date()),
        ):
            with self.assertRaises(tools.WriteAttempted), transaction.atomic(), tools.read_only():
                write()
        self.part.refresh_from_db()
        self.assertEqual(self.part.name, "Resistor")
        self.assertEqual(models.AssistantUsage.objects.count(), 0)
        # Only while a tool is running
        Part.objects.filter(pk=self.part.pk).update(name="Changed")

    def test_failure_of_a_tool_is_not_disclosed(self):
        def fail(tools):
            Part.objects.filter(pk=self.part.pk).update(name="Changed")

        with mock.patch.object(module("assistant_tools").Tools, "get_latest_run", fail):
            source = self.use("get_latest_run")
        self.assertEqual(source["error"], "The data could not be read")
        self.part.refresh_from_db()
        self.assertEqual(self.part.name, "Resistor")

    def test_only_usage_is_recorded(self):
        self.start_run()
        before = {
            model: model.objects.count()
            for model in (Part, models.InventoryAnalysisRun, models.InventoryAnalysisResult)
        }
        self.use("get_parts_to_order")
        for model, number in before.items():
            self.assertEqual(model.objects.count(), number, model)
        fields = {field.name for field in models.AssistantUsage._meta.get_fields()}
        self.assertEqual(fields, {"id", "user", "date", "messages", "input_tokens", "output_tokens"})


class LimitsTest(AssistantTestCase):
    def usage(self):
        return models.AssistantUsage.objects.get(user=self.user)

    def test_daily_limit(self):
        self.plugin.set_setting("ASSISTANT_DAILY_MESSAGES", 2)
        for remaining in (1, 0):
            self.says("Hello")
            self.assertEqual(self.ask()["messages_remaining"], remaining)
        self.assertIn("limit of 2 questions per day", str(self.ask(code=429)["detail"]))
        self.assertEqual(len(self.conversations), 2)
        self.assertEqual((self.usage().messages, self.usage().output_tokens), (2, 20))

        # The limit applies to each user and day
        models.AssistantUsage.objects.update(date=current_date() - timedelta(days=1))
        self.says("Hello")
        self.assertEqual(self.ask()["messages_remaining"], 1)

    def test_token_limit(self):
        self.plugin.set_setting("ASSISTANT_MAX_TOKENS", 500)
        self.calls(("search_parts", {"query": "Resistor"}), tokens=400)
        self.calls(("search_parts", {"query": "Resistor"}), tokens=100)
        self.assertIn("maximum number of tokens", str(self.ask(code=502)["detail"]))
        # The limit is for the whole answer
        self.assertEqual(self.token_limits, [500, 100])
        self.assertEqual((self.usage().messages, self.usage().output_tokens), (1, 500))

    def test_endless_tool_calls(self):
        for _ in range(10):
            self.calls(("search_parts", {"query": "Resistor"}))
        self.assertIn("too many steps", str(self.ask(code=502)["detail"]))
        self.assertEqual(len(self.token_limits), 6)

    def test_too_many_calls_at_once(self):
        self.calls(*[("search_parts", {"query": "Resistor"})] * 8)
        self.says("Done.")
        self.assertEqual(len(self.ask()["sources"]), 5)
        self.assertEqual(len(self.outputs()), 8)

    def test_failures(self):
        providers = module("providers")
        self.replies = [providers.ProviderError("Fake could not be reached")]
        self.assertIn("could not be reached", str(self.ask(code=502)["detail"]))
        # Nothing was used, so it does not count
        self.assertEqual(self.usage().messages, 0)

        self.replies = [providers.ProviderTimeout("Fake did not answer in time")]
        self.assertIn("in time", str(self.ask(code=504)["detail"]))
        self.assertEqual(self.usage().messages, 1)

        self.says("  ")
        self.assertIn("empty answer", str(self.ask(code=502)["detail"]))


class SettingsTest(AssistantTestCase):
    superuser = True

    def setUp(self):
        super().setUp()
        self.user.is_staff = True
        self.user.save()

    def status(self):
        return self.get(BASE + "assistant/").data

    def test_off_by_default(self):
        PluginSetting.objects.filter(key="ASSISTANT_ENABLED").delete()
        self.assertEqual(self.status(), {"enabled": False})
        self.assertIn("turned off", str(self.ask(code=409)["detail"]))
        self.assertEqual(self.conversations, [])
        self.assertEqual(models.AssistantUsage.objects.count(), 0)

    def test_status(self):
        status = self.status()
        self.assertEqual((status["enabled"], status["ready"], status["external"]), (True, True, False))
        self.assertEqual(status["messages_remaining"], 50)

    def test_api_key_is_required(self):
        for provider, label in (("openai", "OpenAI"), ("anthropic", "Anthropic")):
            self.plugin.set_setting("ASSISTANT_PROVIDER", provider)
            status = self.status()
            self.assertEqual((status["ready"], status["external"]), (False, None))
            self.assertIn(f"The {label} API key", status["problem"])
            self.assertIn(f"The {label} API key", str(self.ask(code=409)["detail"]))
        self.assertEqual(models.AssistantUsage.objects.count(), 0)

    def test_keys_are_not_disclosed(self):
        for provider in ("openai", "anthropic"):
            key = f"ASSISTANT_{provider.upper()}_API_KEY"
            self.plugin.set_setting(key, "sk-secret")
            self.plugin.set_setting("ASSISTANT_PROVIDER", provider)
            self.assertEqual(self.get(f"{SETTINGS}{key}/").data["value"], "***")
            for url in (SETTINGS, BASE + "assistant/", BASE + "config/", BASE + "status/"):
                self.assertNotIn("sk-secret", self.get(url).content.decode())
            self.assertTrue(self.status()["external"])

    def test_privacy_notice(self):
        url = SETTINGS + "ASSISTANT_ENABLED/"
        setting = self.get(url).data
        for text in (setting["description"], setting["confirm_text"]):
            self.assertIn("sent to the chosen provider", text)
        # Must be confirmed
        self.patch(url, {"value": True}, expected_code=400)
        self.patch(url, {"value": True, "manual_confirm": True}, expected_code=200)

    def test_ollama_address(self):
        url = SETTINGS + "ASSISTANT_OLLAMA_URL/"
        self.patch(url, {"value": "http://host.docker.internal:11434"}, expected_code=200)
        for value in ("ftp://example.org", "file:///etc/passwd", "http://user:password@example.org"):
            self.patch(url, {"value": value}, expected_code=400)
