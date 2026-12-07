from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import aiohttp

FEATURE_KEY = "translation"
MAX_INPUT_LENGTH = 1500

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
            raise TranslationError("Translation is unavailable right now.")
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
                async with session.post(
                    self._url,
                    headers={"Authorization": f"DeepL-Auth-Key {self._api_key}"},
                    json={"text": [text], "target_lang": target},
                    allow_redirects=False,
                ) as response:
                    if response.status in {429, 456}:
                        raise TranslationError("The translation limit has been reached. Try again later.")
                    if response.status != 200:
                        raise TranslationError("Translation is unavailable right now.")
                    result = (await response.json())["translations"][0]
                    translated = result["text"]
                    source = result["detected_source_language"]
                    if not isinstance(translated, str) or not translated.strip() or not isinstance(source, str):
                        raise ValueError("Invalid translation response")
                    return Translation(translated, source)
        except (aiohttp.ClientError, TimeoutError, ValueError, TypeError, KeyError, IndexError):
            raise TranslationError("Translation is unavailable right now.") from None
