"""Tests for the requests to each provider. Nothing is sent."""

import json
import time
from unittest import TestCase, mock

import requests

from .. import providers
from ..grounding import Evidence

TOOL = {"name": "find", "description": "Find parts", "parameters": {"type": "object", "properties": {}}}
QUESTION = [{"role": "user", "content": "Hi"}]
KEY = "sk-secret"


def anthropic(reason, *content):
    usage = {"input_tokens": 5, "cache_read_input_tokens": 2, "output_tokens": 3}
    return {"stop_reason": reason, "content": list(content), "usage": usage}


def openai(*output, **kwargs):
    return {"status": "completed", "output": list(output), "usage": {"input_tokens": 7, "output_tokens": 3}, **kwargs}


def ollama(message, reason="stop", tokens=3):
    return {"message": message, "done_reason": reason, "prompt_eval_count": 7, "eval_count": tokens}


# For each provider: a response with two tool calls, and one with text
RESPONSES = {
    "anthropic": (
        anthropic(
            "tool_use",
            {"type": "thinking", "thinking": "", "signature": "abc"},
            {"type": "tool_use", "id": "1", "name": "find", "input": {"query": "a"}},
            {"type": "tool_use", "id": "2", "name": "find", "input": {}},
        ),
        anthropic("end_turn", {"type": "text", "text": "Hello"}),
    ),
    "openai": (
        openai(
            {"type": "reasoning", "id": "r", "encrypted_content": "abc"},
            {"type": "function_call", "call_id": "1", "name": "find", "arguments": '{"query": "a"}'},
            {"type": "function_call", "call_id": "2", "name": "find", "arguments": "{"},
        ),
        openai({"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Hello"}]}),
    ),
    "ollama": (
        ollama(
            {
                "role": "assistant",
                "content": "",
                "thinking": "abc",
                "tool_calls": [
                    {"function": {"name": "find", "arguments": {"query": "a"}}},
                    {"function": {"name": "find", "arguments": {}}},
                ],
            }
        ),
        ollama({"role": "assistant", "content": "So...</think>Hello"}),
    ),
}


class ProviderTest(TestCase):
    def provider(self, name, **kwargs):
        options = {"url": "http://localhost:11434/"} if name == "ollama" else {"api_key": KEY}
        return providers.PROVIDERS[name](**options, **kwargs)

    def complete(self, provider, *responses, conversation=None, seconds=5):
        """Return the reply to the last of the responses, after sending the output of each tool call."""
        conversation = conversation or provider.start("System", [TOOL], QUESTION)
        self.requests = []

        def post(url, json, auth, **kwargs):
            request = mock.Mock(headers={})
            auth(request)
            # A copy, as the conversation continues
            self.requests.append((url, __import__("json").loads(dumps(json)), request.headers, kwargs))
            response = responses[len(self.requests) - 1]
            if isinstance(response, Exception):
                raise response
            status, data = response if isinstance(response, tuple) else (200, response)
            result = mock.MagicMock(status_code=status)
            result.__enter__.return_value = result
            result.iter_content.return_value = [data if isinstance(data, bytes) else dumps(data).encode()]
            return result

        dumps = json.dumps
        with mock.patch("requests.post", post):
            for index in range(len(responses)):
                reply = provider.complete(conversation, 100, time.monotonic() + seconds)
                if index + 1 < len(responses):
                    provider.add_tool_outputs(
                        conversation,
                        [providers.ToolOutput(call, f"result {i}", i == 1) for i, call in enumerate(reply.tool_calls)],
                    )
        return reply

    def test_conversation(self):
        for name, responses in RESPONSES.items():
            with self.subTest(name):
                provider = self.provider(name)
                reply = self.complete(provider, *responses)
                self.assertEqual(reply, providers.Reply("Hello", [], 7, 3))

                for url, body, headers, options in self.requests:
                    self.assertEqual(body["model"], provider.default_model)
                    self.assertFalse(options["allow_redirects"])
                    self.assertLessEqual(max(options["timeout"]), 5)
                    self.assertNotIn(KEY, url + json.dumps(body))
                    self.assertEqual(KEY in str(headers), name != "ollama")
                self.assertIn("System", json.dumps(self.requests[0][1]))

    def test_tool_calls(self):
        for name, (response, _) in RESPONSES.items():
            with self.subTest(name):
                first, second = self.complete(self.provider(name), response).tool_calls
                self.assertEqual((first.name, first.arguments), ("find", {"query": "a"}))
                # Invalid JSON is not replaced by an empty object
                self.assertEqual(second.arguments, None if name == "openai" else {})

    def test_anthropic(self):
        self.complete(self.provider("anthropic"), *RESPONSES["anthropic"])
        url, body, headers, _ = self.requests[1]
        self.assertEqual(url, "https://api.anthropic.com/v1/messages")
        self.assertEqual((headers["x-api-key"], headers["anthropic-version"]), (KEY, "2026-10-21"))
        self.assertEqual((body["system"], body["max_tokens"]), ("System", 100))
        self.assertEqual(body["tools"][0]["input_schema"], TOOL["parameters"])
        # These are not accepted by current models
        self.assertFalse({"temperature", "top_p", "top_k", "tool_choice", "thinking"} & set(body))
        question, reply, results = body["messages"]
        self.assertEqual(reply["content"], RESPONSES["anthropic"][0]["content"])
        self.assertEqual(results["role"], "user")
        self.assertEqual(
            [(r["type"], r["tool_use_id"], r["is_error"]) for r in results["content"]],
            [("tool_result", "1", False), ("tool_result", "2", True)],
        )

    def test_openai(self):
        self.complete(self.provider("openai"), *RESPONSES["openai"])
        url, body, headers, _ = self.requests[1]
        self.assertEqual(url, "https://api.openai.com/v1/responses")
        self.assertEqual(headers["Authorization"], f"Bearer {KEY}")
        self.assertEqual((body["instructions"], body["max_output_tokens"]), ("System", 100))
        self.assertFalse(body["store"])
        self.assertEqual((body["tools"][0]["type"], body["tools"][0]["name"]), ("function", "find"))
        self.assertEqual(body["input"][1:4], RESPONSES["openai"][0]["output"])
        self.assertEqual(
            body["input"][4], {"type": "function_call_output", "call_id": "1", "output": "result 0"}
        )

    def test_ollama(self):
        self.complete(self.provider("ollama", model="llama"), *RESPONSES["ollama"])
        url, body, _, _ = self.requests[1]
        self.assertEqual((url, body["model"]), ("http://localhost:11434/api/chat", "llama"))
        self.assertEqual(body["options"]["num_predict"], 100)
        self.assertEqual(body["tools"], [{"type": "function", "function": TOOL}])
        self.assertEqual(body["messages"][0], {"role": "system", "content": "System"})
        self.assertEqual(body["messages"][3], {"role": "tool", "tool_name": "find", "content": "result 0"})

    def fails(self, name, response, text, error=providers.ProviderError, **kwargs):
        with self.assertRaises(error) as caught:
            self.complete(self.provider(name), response, **kwargs)
        self.assertIn(text, str(caught.exception))
        self.assertNotIn("secret", str(caught.exception))
        # The details would be logged with a traceback
        self.assertTrue(caught.exception.__suppress_context__ or caught.exception.__context__ is None)
        return caught.exception

    def test_errors(self):
        for name in RESPONSES:
            for status, text in (
                (302, "did not accept"),
                (400, "did not accept"),
                (401, "API key"),
                (404, "does not have the model"),
                (429, "limiting requests"),
                (529, "not available"),
            ):
                error = self.fails(name, (status, b'{"error": "Incorrect key sk-secret"}'), text)
                self.assertFalse(error.may_be_charged)
            for error, text, kind in (
                (requests.ConnectTimeout("secret"), "could not be reached", providers.ProviderError),
                (requests.ConnectionError("secret"), "could not be reached", providers.ProviderError),
                (requests.ReadTimeout("secret"), "in time", providers.ProviderTimeout),
                (requests.ConnectionError("Read timed out."), "in time", providers.ProviderTimeout),
            ):
                self.fails(name, error, text, kind)
            for response in (b"<html>", b"[]", b"{}", b'{"usage": 1, "message": 1, "output": 1}'):
                self.fails(name, response, "unexpected response", providers.AnswerIncomplete)
            self.fails(name, RESPONSES[name][1], "in time", providers.ProviderTimeout, seconds=-1)

    def test_incomplete_answers(self):
        refusal = {"type": "message", "content": [{"type": "refusal", "refusal": "No"}]}
        for name, response, text in (
            ("anthropic", anthropic("max_tokens"), "maximum number of tokens"),
            ("anthropic", anthropic("refusal"), "declined"),
            ("openai", openai(status="incomplete", incomplete_details={"reason": "max_output_tokens"}), "maximum"),
            ("openai", openai(status="incomplete", incomplete_details={"reason": "content_filter"}), "declined"),
            ("openai", openai(status="failed"), "could not complete"),
            ("openai", openai(refusal), "declined"),
            ("ollama", ollama({}, "length"), "maximum number of tokens"),
            # Ollama discards the start of the conversation without an error
            ("ollama", ollama({}, tokens=9000), "too long"),
        ):
            error = self.fails(name, response, text, providers.AnswerIncomplete)
            self.assertTrue(error.may_be_charged)
            self.assertGreater(error.usage[1], 0)

    def test_default_models(self):
        """Small models, as every question is charged to the owner of the API key."""
        for name, model in (
            ("anthropic", "claude-haiku-5-5"),
            ("openai", "gpt-6-luna"),
            ("ollama", "llama3.2:3b"),
        ):
            self.complete(self.provider(name), RESPONSES[name][1])
            self.assertEqual(self.requests[0][1]["model"], model)
            # Another model can be chosen in the settings
            self.complete(self.provider(name, model="other"), RESPONSES[name][1])
            self.assertEqual(self.requests[0][1]["model"], "other")

    def test_configuration(self):
        self.assertFalse(providers.AnthropicProvider().is_configured)
        self.assertFalse(providers.OpenAIProvider().is_configured)
        self.assertFalse(providers.OllamaProvider().is_configured)


class GroundingTest(TestCase):
    def check(self, answer, evidence, expected=()):
        self.assertEqual(Evidence([evidence]).unsupported_numbers(answer), list(expected), answer)

    def test_supported(self):
        self.check("No numbers", "")
        self.check("Order 48 for $1,234.50.", '{"quantity": "48", "price": "1234.5"}')
        self.check("1. Resistor\n2) Capacitor\n**3.** Screw", "")
        self.check("By December 27, 2026, or 2026-12-27", "2026-12-27")
        self.check("About 12.3, or 12", "12.345")
        self.check("The stock falls to -45", "-45")
        self.check("Resistor 10k 0603 (R-10K)", "Resistor 10k 0603, R-10K")

    def test_unsupported(self):
        self.check("Order 49", "48", ["49"])
        self.check("In total 3 parts", "1 2", ["3"])
        self.check("Order 1,480", "1 480", ["1,480"])
        self.check("About 13, or 12.4", "12.345", ["13", "12.4"])
        self.check("None: 0 in stock", "0.4", ["0"])
        self.check("About 50", "48", ["50"])
        # A list does not hide numbers in the text
        self.check("1. Order 7", "", ["7"])

    def test_numbers_of_another_part(self):
        evidence = Evidence(
            ["run 1 of 2026-12-20"],
            [(["Resistor 10k", "R-1"], "Resistor 10k R-1 48"), (["Screw"], "Screw 90"), (["Screw M3"], "Screw M3 7")],
        )
        for answer, expected in (
            ("Order 48 of Resistor 10k and 90 of Screw", []),
            ("- resistor 10K: 48\n- Screw: 90", []),
            ("- Resistor 10k: 90", ["90"]),
            ("- R-1: 90\n- Screw: 48", ["90", "48"]),
            ("On 2026-12-20, order 48 of R-1", []),
            # Not the name of a part
            ("Screwdriver: 48", []),
            # Either of the parts could be meant
            ("Screw M3: 90", []),
        ):
            self.assertEqual(evidence.unsupported_numbers(answer), expected, answer)
