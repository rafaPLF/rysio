from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import aiohttp

FEATURE_KEY = "translation"
PREMIUM_FEATURE = "translation.messages"
MAX_INPUT_LENGTH = 1500
MISSING_API_KEY_MESSAGE = "The bot has no DeepL API key configured. Ask the bot owner to check DEEPL_API_KEY."

# These are DeepL target codes. English and Portuguese require a regional variant.
LANGUAGES = {
    "BG": "Bulgarian",
    "ZH-HANS": "Chinese (Simplified)",
    "CS": "Czech",
    "DA": "Danish",
    "NL": "Dutch",
    "EN-US": "English",
    "FI": "Finnish",
    "FR": "French",
    "DE": "German",
    "EL": "Greek",
    "HU": "Hungarian",
    "ID": "Indonesian",
    "IT": "Italian",
    "JA": "Japanese",
    "KO": "Korean",
    "NB": "Norwegian",
    "PL": "Polish",
    "PT-BR": "Portuguese (Brazil)",
    "RO": "Romanian",
    "RU": "Russian",
    "ES": "Spanish",
    "SV": "Swedish",
    "TR": "Turkish",
    "UK": "Ukrainian",
}


def locale_target(locale: str) -> str:
    language = locale.upper().split("-")[0]
    target = {"EN": "EN-US", "ZH": "ZH-HANS", "PT": "PT-BR", "NO": "NB"}.get(language, language)
    return target if target in LANGUAGES else "EN-US"


def source_label(code: str) -> str:
    names = {"EN": "English", "NO": "Norwegian", "PT": "Portuguese", "ZH": "Chinese"}
    return names.get(code) or LANGUAGES.get(code, "Detected language")


@dataclass(frozen=True)
class Translation:
    text: str
    source: str


class TranslationError(Exception):
    """A provider failure that can be shown without revealing text or credentials."""


class TranslationProvider(Protocol):
    @property
    def available(self) -> bool: ...

    async def translate(self, text: str, target: str) -> Translation: ...


class DeepLProvider:
    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        host = "api-free.deepl.com" if api_key.endswith(":fx") else "api.deepl.com"
        self._url = f"https://{host}/v2/translate"

    @property
    def available(self) -> bool:
        return bool(self._api_key)

    async def translate(self, text: str, target: str) -> Translation:
        if not self.available:
            raise TranslationError(MISSING_API_KEY_MESSAGE)
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
                async with session.post(
                    self._url,
                    headers={"Authorization": f"DeepL-Auth-Key {self._api_key}"},
                    json={"text": [text], "target_lang": target},
                    allow_redirects=False,
                ) as response:
                    if response.status in {401, 403}:
                        raise TranslationError(f"DeepL rejected the API key (HTTP {response.status}). Ask the bot owner to check it.")
                    if response.status == 456:
                        raise TranslationError("The DeepL translation limit has been reached (HTTP 456).")
                    if response.status == 429:
                        raise TranslationError("DeepL is receiving too many requests (HTTP 429). Try again shortly.")
                    if response.status != 200:
                        raise TranslationError(f"DeepL could not complete the translation (HTTP {response.status}).")
                    result = (await response.json())["translations"][0]
                    translated = result["text"]
                    source = result["detected_source_language"]
                    if not isinstance(translated, str) or not translated.strip() or not isinstance(source, str):
                        raise ValueError("Invalid translation response")
                    return Translation(translated, source)
        except TimeoutError:
            raise TranslationError("DeepL did not respond in time. Try again shortly.") from None
        except aiohttp.ClientConnectionError:
            raise TranslationError("Rysio could not connect to DeepL from the bot server.") from None
        except (aiohttp.ClientError, ValueError, TypeError, KeyError, IndexError):
            raise TranslationError("DeepL sent an unreadable translation response.") from None
