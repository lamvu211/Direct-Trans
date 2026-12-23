"""
constants.py - Shared business constants for DirectTrans.
"""

from enum import Enum


class TranslationMode(str, Enum):
    POPUP = "popup"
    REPLACE = "replace"


class Provider(str, Enum):
    GEMINI = "gemini"
    GROQ = "groq"
    COHERE = "cohere"
    DEEPSEEK = "deepseek"
    GOOGLE_FREE = "google_free"


MODE_POPUP = TranslationMode.POPUP.value
MODE_REPLACE = TranslationMode.REPLACE.value
VALID_MODES = (MODE_POPUP, MODE_REPLACE)

PROVIDER_GEMINI = Provider.GEMINI.value
PROVIDER_GROQ = Provider.GROQ.value
PROVIDER_COHERE = Provider.COHERE.value
PROVIDER_DEEPSEEK = Provider.DEEPSEEK.value
PROVIDER_GOOGLE_FREE = Provider.GOOGLE_FREE.value

PROVIDERS_NEED_API_KEY = (
    PROVIDER_GEMINI,
    PROVIDER_GROQ,
    PROVIDER_COHERE,
    PROVIDER_DEEPSEEK,
)
DEFAULT_PROVIDER = PROVIDER_GEMINI
ALL_PROVIDERS = tuple(p.value for p in Provider)

DEFAULT_GEMINI_MODEL = "gemini-flash-lite-latest"
COHERE_DEFAULT_MODEL = "command-a-03-2025"
COHERE_TRANSLATE_MODEL = "command-a-translate-08-2025"
COHERE_MODEL_CHOICES = (COHERE_DEFAULT_MODEL, COHERE_TRANSLATE_MODEL)
DEEPSEEK_DEFAULT_MODEL = "deepseek-flash"
WINDOWS_AUTOSTART_ARG = "--windows-autostart"
NVIDIA_CHAT_COMPLETIONS_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
NVIDIA_DEFAULT_MODEL = "nvidia/nemotron-3.5-bolt-e4b"

RETIRED_PROVIDER_IDS = frozenset(
    {
        "nvidia",
        "openai",
        "anthropic",
        "openrouter",
        "mistral",
        "together",
    }
)

POPUP_WINDOW_MIN_WIDTH = 900
POPUP_WINDOW_MIN_HEIGHT = 468

APP_VERSION = "3.1.22"
APP_PROTOCOL = 1
LAUNCHER_PROTOCOL = 1
CONFIG_SCHEMA = 1
GITHUB_REPO = "lamvu211/Direct-Trans"
GITHUB_RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
