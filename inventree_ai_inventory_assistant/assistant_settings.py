"""The plugin settings of the assistant."""

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, URLValidator

PRIVACY_NOTICE = (
    "Questions, and the inventory data needed to answer them (such as part names, stock, forecasts, "
    "suppliers and prices), are sent to the chosen provider. With Ollama they are only sent to "
    "your own Ollama server"
)


def validate_ollama_url(value):
    if value:
        URLValidator(schemes=["http", "https"])(value)
        if "@" in value or "?" in value or "#" in value:
            raise ValidationError("Enter only the address of the server, e.g. http://localhost:11434")


ASSISTANT_SETTINGS = {
    "ASSISTANT_ENABLED": {
        "name": "Assistant enabled",
        "description": f"Answer questions about the results of this plugin. PRIVACY: {PRIVACY_NOTICE}",
        "default": False,
        "validator": bool,
        # Only possible for boolean settings: the web interface cannot confirm others
        "confirm": True,
        "confirm_text": f"{PRIVACY_NOTICE}. Change this setting?",
    },
    "ASSISTANT_PROVIDER": {
        "name": "Assistant provider",
        "description": "OpenAI and Anthropic receive inventory data and charge for each question. "
        "Ollama runs on your own server",
        "choices": [
            ("ollama", "Ollama (own server)"),
            ("openai", "OpenAI (data is sent to OpenAI)"),
            ("anthropic", "Anthropic (data is sent to Anthropic)"),
        ],
        "default": "ollama",
    },
    "ASSISTANT_MODEL": {
        "name": "Assistant model",
        "description": "Name of the model, which must support tools. Leave empty for the default of the provider",
        "default": "",
    },
    "ASSISTANT_OPENAI_API_KEY": {
        "name": "OpenAI API key",
        "description": "Only used if the provider is OpenAI",
        "default": "",
        "protected": True,
    },
    "ASSISTANT_ANTHROPIC_API_KEY": {
        "name": "Anthropic API key",
        "description": "Only used if the provider is Anthropic",
        "default": "",
        "protected": True,
    },
    "ASSISTANT_OLLAMA_URL": {
        "name": "Ollama address",
        "description": "Address of the Ollama server, as seen from the InvenTree server",
        "default": "http://localhost:11434",
        "validator": validate_ollama_url,
    },
    "ASSISTANT_DAILY_MESSAGES": {
        "name": "Assistant daily limit",
        "description": "Maximum number of questions per user per day",
        "default": 50,
        "validator": [int, MinValueValidator(1), MaxValueValidator(10_000)],
    },
    "ASSISTANT_MAX_TOKENS": {
        "name": "Assistant maximum tokens",
        "description": "Maximum number of tokens generated per answer, including the reasoning of the model",
        "default": 4000,
        "validator": [int, MinValueValidator(500), MaxValueValidator(32_000)],
    },
    "ASSISTANT_TIMEOUT": {
        "name": "Assistant timeout",
        "description": "Maximum time to answer a question. Must be less than the timeout of the "
        "InvenTree web server, which is 90 seconds by default",
        "default": 60,
        "units": "seconds",
        "validator": [int, MinValueValidator(5), MaxValueValidator(600)],
    },
}
