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
    NVIDIA = "nvidia"
    GOOGLE_FREE = "google_free"
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    DEEPSEEK = "deepseek"
    OPENROUTER = "openrouter"
    MISTRAL = "mistral"
    TOGETHER = "together"


MODE_POPUP = TranslationMode.POPUP.value
MODE_REPLACE = TranslationMode.REPLACE.value
VALID_MODES = (MODE_POPUP, MODE_REPLACE)

PROVIDER_GEMINI = Provider.GEMINI.value
PROVIDER_GROQ = Provider.GROQ.value
PROVIDER_NVIDIA = Provider.NVIDIA.value
PROVIDER_GOOGLE_FREE = Provider.GOOGLE_FREE.value
PROVIDER_OPENAI = Provider.OPENAI.value
PROVIDER_ANTHROPIC = Provider.ANTHROPIC.value
PROVIDER_DEEPSEEK = Provider.DEEPSEEK.value
PROVIDER_OPENROUTER = Provider.OPENROUTER.value
PROVIDER_MISTRAL = Provider.MISTRAL.value
PROVIDER_TOGETHER = Provider.TOGETHER.value

PROVIDERS_NEED_API_KEY = (
    PROVIDER_GEMINI,
    PROVIDER_GROQ,
    PROVIDER_NVIDIA,
    PROVIDER_OPENAI,
    PROVIDER_ANTHROPIC,
    PROVIDER_DEEPSEEK,
    PROVIDER_OPENROUTER,
    PROVIDER_MISTRAL,
    PROVIDER_TOGETHER,
)
DEFAULT_PROVIDER = PROVIDER_GEMINI
ALL_PROVIDERS = tuple(p.value for p in Provider)

DEFAULT_GEMINI_MODEL = "gemini-flash-lite-latest"
NVIDIA_DEFAULT_MODEL = "nvidia/nemotron-3.5-bolt-e4b"
WINDOWS_AUTOSTART_ARG = "--windows-autostart"
NVIDIA_CHAT_COMPLETIONS_URL = "https://integrate.api.nvidia.com/v1/chat/completions"

POPUP_WINDOW_MIN_WIDTH = 900
POPUP_WINDOW_MIN_HEIGHT = 468

APP_VERSION = "2.0.19"
APP_PROTOCOL = 1
LAUNCHER_PROTOCOL = 1
CONFIG_SCHEMA = 1
GITHUB_REPO = "lamvu211/Direct-Trans"
GITHUB_RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
