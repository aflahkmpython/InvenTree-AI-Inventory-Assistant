"""Clients for the language model providers of the assistant.

Each provider translates between its own API and the few types below. The APIs are called with
requests, which InvenTree already includes, rather than with a further dependency per provider.

Nothing which a provider returns with an error is logged or shown, as it may repeat part of the
API key or of the question. This module is deliberately free of InvenTree and Django imports.
"""

import json
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import requests

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2026-10-21"
OPENAI_URL = "https://api.openai.com/v1/responses"

# The default of Ollama is smaller, and it silently discards whatever does not fit
OLLAMA_CONTEXT = 8192

CONNECT_TIMEOUT = 10
MAX_RESPONSE_BYTES = 5_000_000


class ProviderError(Exception):
    """A message which can be shown to the user."""

    # Whether the provider may have charged for the request
    may_be_charged = False


class ProviderTimeout(ProviderError):
    may_be_charged = True


class AnswerIncomplete(ProviderError):
    """The provider replied, but not with a usable answer."""

    may_be_charged = True
    usage = (0, 0)


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    # None if the model did not provide a valid JSON object
    arguments: Optional[dict]


@dataclass(frozen=True)
class ToolOutput:
    call: ToolCall
    content: str
    is_error: bool = False


@dataclass(frozen=True)
class Reply:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Conversation:
    """The messages so far, in the format of the provider."""

    system: str
    tools: list[dict]
    messages: list[Any] = field(default_factory=list)


def as_object(value) -> Optional[dict]:
    """Return tool arguments as a dict, or None if they are not an object."""
    if isinstance(value, str):
        try:
            value = json.loads(value or "{}")
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def count(value) -> int:
    return value if isinstance(value, int) and value > 0 else 0


class Provider:
    name = ""
    label = ""
    default_model = ""
    # Whether inventory data is sent to another company
    external = True

    def __init__(self, model: str = "", api_key: str = "", url: str = ""):
        self.model = model or self.default_model
        self.url = url
        self._api_key = api_key

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    def headers(self) -> dict:
        return {}

    def start(self, system: str, tools: list[dict], messages: list[dict]) -> Conversation:
        """Begin with the earlier messages, each a dict with the 'role' and 'content'."""
        return Conversation(system, tools, [dict(message) for message in messages])

    def add_user_message(self, conversation: Conversation, text: str):
        conversation.messages.append({"role": "user", "content": text})

    def add_tool_outputs(self, conversation: Conversation, outputs: list[ToolOutput]):
        raise NotImplementedError

    def body(self, conversation: Conversation, max_tokens: int) -> dict:
        """Return the request for the next reply."""
        raise NotImplementedError

    def usage(self, data: dict) -> tuple[int, int]:
        """Return the number of input and output tokens."""
        raise NotImplementedError

    def read(self, conversation: Conversation, data: dict) -> tuple[str, list[ToolCall]]:
        """Return the text and the tool calls of a response, and add it to the conversation."""
        raise NotImplementedError

    def complete(self, conversation: Conversation, max_tokens: int, deadline: float) -> Reply:
        """Request the next reply, and add it to the conversation.

        Arguments:
            conversation: The messages so far
            max_tokens: The most tokens to generate
            deadline: The time.monotonic() at which to give up
        """
        data = self.post(self.body(conversation, max_tokens), deadline)
        usage = (0, 0)
        try:
            usage = self.usage(data)
            return Reply(*self.read(conversation, data), *usage)
        except AnswerIncomplete as error:
            error.usage = usage
            raise
        except (AttributeError, KeyError, TypeError):
            raise self.unexpected() from None

    def unexpected(self) -> AnswerIncomplete:
        return AnswerIncomplete(f"{self.label} returned an unexpected response")

    def post(self, body: dict, deadline: float) -> dict:
        """Send a request, and return the JSON object of the response."""

        def authenticate(request):
            # Headers set here are not replaced by those of a .netrc file
            request.headers.update(self.headers())
            return request

        timed_out = ProviderTimeout(f"{self.label} did not answer in time")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise timed_out

        try:
            with requests.post(
                self.url,
                json=body,
                auth=authenticate,
                timeout=(min(CONNECT_TIMEOUT, remaining), remaining),
                # A redirect could send the data to another server
                allow_redirects=False,
                stream=True,
            ) as response:
                if response.status_code != 200:
                    raise self.error_for(response.status_code)

                # The timeout of requests only applies to the time between two chunks
                content = bytearray()
                for chunk in response.iter_content(65536):
                    content += chunk
                    if time.monotonic() > deadline:
                        raise timed_out
                    if len(content) > MAX_RESPONSE_BYTES:
                        raise AnswerIncomplete(f"The response of {self.label} is too large")
            data = json.loads(content)
        except requests.ConnectTimeout:
            raise ProviderError(f"{self.label} could not be reached") from None
        except requests.Timeout:
            raise timed_out from None
        except requests.RequestException as error:
            # A timeout while the response is read is reported as a connection error
            if "timed out" in str(error).lower():
                raise timed_out from None
            raise ProviderError(f"{self.label} could not be reached") from None
        except ValueError:
            data = None

        if not isinstance(data, dict):
            raise self.unexpected()
        return data

    def error_for(self, status: int) -> ProviderError:
        if status in (401, 403):
            reason = "did not accept the API key"
        elif status == 402:
            reason = "reports a billing problem"
        elif status == 404:
            reason = f'does not have the model "{self.model}"'
        elif status == 413:
            reason = "reports that the conversation is too long. Start a new one"
        elif status == 429:
            reason = "is limiting requests, or the account has no credit. Try again later"
        elif status >= 500:
            reason = f"is not available at the moment (HTTP {status}). Try again later"
        else:
            reason = f'did not accept the request (HTTP {status}). Check the model "{self.model}"'
        return ProviderError(f"{self.label} {reason}")

    def out_of_tokens(self) -> AnswerIncomplete:
        return AnswerIncomplete(
            "The answer needed more than the maximum number of tokens. Ask for less at once, "
            "or ask an administrator to raise the limit"
        )

    def refused(self) -> AnswerIncomplete:
        return AnswerIncomplete(f"{self.label} declined to answer this question")


class AnthropicProvider(Provider):
    name = "anthropic"
    label = "Anthropic"
    default_model = "claude-opus-5-5"

    def __init__(self, model="", api_key="", url=ANTHROPIC_URL):
        super().__init__(model, api_key, url)

    def headers(self):
        return {"x-api-key": self._api_key, "anthropic-version": ANTHROPIC_VERSION}

    def add_tool_outputs(self, conversation, outputs):
        # All in one message, as required by the API
        conversation.messages.append(
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": output.call.id,
                        "content": output.content,
                        "is_error": output.is_error,
                    }
                    for output in outputs
                ],
            }
        )

    def body(self, conversation, max_tokens):
        return {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": conversation.system,
            "tools": [
                {
                    "name": tool["name"],
                    "description": tool["description"],
                    "input_schema": tool["parameters"],
                }
                for tool in conversation.tools
            ],
            "messages": conversation.messages,
            # The tools and earlier messages are sent again with every request
            "cache_control": {"type": "ephemeral"},
        }

    def usage(self, data):
        usage = data["usage"]
        keys = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
        return sum(count(usage.get(key)) for key in keys), count(usage.get("output_tokens"))

    def read(self, conversation, data):
        if data["stop_reason"] == "refusal":
            raise self.refused()
        if data["stop_reason"] == "max_tokens":
            raise self.out_of_tokens()

        blocks = data["content"]
        # Complete, as blocks with the reasoning of the model must be returned unchanged
        conversation.messages.append({"role": "assistant", "content": blocks})
        return (
            "\n".join(block["text"] for block in blocks if block["type"] == "text"),
            [
                ToolCall(block["id"], block["name"], as_object(block["input"]))
                for block in blocks
                if block["type"] == "tool_use"
            ],
        )


class OpenAIProvider(Provider):
    """Uses the Responses API, as recent models do not support tools with chat completions."""

    name = "openai"
    label = "OpenAI"
    default_model = "gpt-6.2-sol"

    def __init__(self, model="", api_key="", url=OPENAI_URL):
        super().__init__(model, api_key, url)

    def headers(self):
        return {"Authorization": f"Bearer {self._api_key}"}

    def add_tool_outputs(self, conversation, outputs):
        conversation.messages.extend(
            {"type": "function_call_output", "call_id": output.call.id, "output": output.content}
            for output in outputs
        )

    def body(self, conversation, max_tokens):
        return {
            "model": self.model,
            "max_output_tokens": max_tokens,
            "instructions": conversation.system,
            "tools": [{"type": "function", "strict": False, **tool} for tool in conversation.tools],
            "input": conversation.messages,
            # The conversation is not to be kept by OpenAI
            "store": False,
        }

    def usage(self, data):
        usage = data.get("usage") or {}
        return count(usage.get("input_tokens")), count(usage.get("output_tokens"))

    def read(self, conversation, data):
        if data["status"] == "incomplete":
            reason = (data.get("incomplete_details") or {}).get("reason")
            raise self.out_of_tokens() if reason == "max_output_tokens" else self.refused()
        if data["status"] != "completed":
            raise AnswerIncomplete(f"{self.label} could not complete the answer")

        items = data["output"]
        # Complete, as the reasoning of the model is needed with the outputs of its tool calls
        conversation.messages.extend(items)

        contents = [content for item in items if item["type"] == "message" for content in item["content"]]
        if any(content["type"] == "refusal" for content in contents):
            raise self.refused()
        return (
            "\n".join(content["text"] for content in contents if content["type"] == "output_text"),
            [
                ToolCall(item["call_id"], item["name"], as_object(item["arguments"]))
                for item in items
                if item["type"] == "function_call"
            ],
        )


class OllamaProvider(Provider):
    name = "ollama"
    label = "Ollama"
    default_model = "llama3.2:3b"
    external = False

    def __init__(self, model="", api_key="", url=""):
        super().__init__(model, url=f"{url.rstrip('/')}/api/chat" if url else "")

    @property
    def is_configured(self):
        return bool(self.url)

    def error_for(self, status):
        if status == 404:
            return ProviderError(
                f'Ollama does not have the model "{self.model}". '
                f'It can be installed with "ollama pull {self.model}"'
            )
        return super().error_for(status)

    def start(self, system, tools, messages):
        conversation = super().start(system, tools, messages)
        conversation.messages.insert(0, {"role": "system", "content": system})
        return conversation

    def add_tool_outputs(self, conversation, outputs):
        conversation.messages.extend(
            {"role": "tool", "tool_name": output.call.name, "content": output.content}
            for output in outputs
        )

    def body(self, conversation, max_tokens):
        return {
            "model": self.model,
            "stream": False,
            # Small models are too slow if they reason first. Ignored by other models
            "think": False,
            "tools": [{"type": "function", "function": tool} for tool in conversation.tools],
            "messages": conversation.messages,
            "options": {"num_ctx": OLLAMA_CONTEXT, "num_predict": max_tokens, "temperature": 0},
        }

    def usage(self, data):
        return count(data.get("prompt_eval_count")), count(data.get("eval_count"))

    def read(self, conversation, data):
        if sum(self.usage(data)) >= OLLAMA_CONTEXT:
            raise AnswerIncomplete("The conversation is too long for the model. Start a new one")
        if data.get("done_reason") == "length":
            raise self.out_of_tokens()

        message = data["message"]
        conversation.messages.append(message)
        return (
            # Some models start the text with their reasoning
            (message.get("content") or "").rpartition("</think>")[2],
            [
                ToolCall("", call["function"]["name"], as_object(call["function"]["arguments"]))
                for call in message.get("tool_calls") or []
            ],
        )


PROVIDERS = {provider.name: provider for provider in (OpenAIProvider, AnthropicProvider, OllamaProvider)}
