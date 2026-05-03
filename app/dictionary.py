from __future__ import annotations

import json
import os
import socket
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


DEFAULT_DICTIONARY_BASE_URL = "https://freedictionaryapi.com/api/v1"
CHINESE_LANGUAGE_CODES = {"zh", "zho", "cmn", "yue", "zh-cn", "zh-tw", "zh-hans", "zh-hant"}


class DictionaryLookupError(Exception):
    pass


class DictionaryLookupService:
    def __init__(self, base_url: str | None = None, timeout: float = 6.0) -> None:
        self._base_url = (base_url or os.environ.get("DICTIONARY_API_BASE_URL") or DEFAULT_DICTIONARY_BASE_URL).rstrip("/")
        self._timeout = timeout

    def lookup(self, word: str) -> dict[str, Any]:
        normalized_word = self._normalize_word(word)
        if not normalized_word:
            raise ValueError("Word is required.")

        url = f"{self._base_url}/entries/en/{quote(normalized_word)}?translations=true"
        request = Request(url, headers={"User-Agent": "graded-reading-app/1.0"})

        try:
            with urlopen(request, timeout=self._timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            if error.code == 404:
                return self._not_found(normalized_word)
            raise DictionaryLookupError("Dictionary service returned an error.") from error
        except (TimeoutError, URLError, socket.timeout) as error:
            raise DictionaryLookupError("Dictionary service is unavailable.") from error
        except json.JSONDecodeError as error:
            raise DictionaryLookupError("Dictionary service returned invalid data.") from error

        return self.normalize_payload(payload, fallback_word=normalized_word)

    def normalize_payload(self, payload: dict[str, Any], fallback_word: str = "") -> dict[str, Any]:
        entries = payload.get("entries") or []
        if not entries:
            return self._not_found(str(payload.get("word") or fallback_word))

        meanings = []
        chinese_translations = []
        phonetics = []

        for entry in entries[:6]:
            phonetics.extend(self._normalize_pronunciations(entry.get("pronunciations") or []))
            senses = self._normalize_senses(entry.get("senses") or [])
            if not senses:
                continue

            meanings.append(
                {
                    "partOfSpeech": entry.get("partOfSpeech") or "unknown",
                    "definitions": senses[:3],
                    "synonyms": self._unique_strings(entry.get("synonyms") or [])[:8],
                    "antonyms": self._unique_strings(entry.get("antonyms") or [])[:8],
                }
            )
            chinese_translations.extend(translation for sense in senses for translation in sense["translations"])

        source = payload.get("source") or {}
        license_info = source.get("license") or {}
        unique_phonetics = self._unique_pronunciations(phonetics)

        return {
            "found": True,
            "word": payload.get("word") or fallback_word,
            "phonetic": unique_phonetics[0]["text"] if unique_phonetics else "",
            "phonetics": unique_phonetics[:4],
            "translations": self._unique_strings(chinese_translations)[:8],
            "meanings": meanings[:4],
            "source": {
                "name": "FreeDictionaryAPI.com",
                "url": source.get("url") or "https://freedictionaryapi.com/",
                "license": {
                    "name": license_info.get("name") or "CC BY-SA",
                    "url": license_info.get("url") or "https://creativecommons.org/licenses/by-sa/4.0/",
                },
                "attribution": "Data from FreeDictionaryAPI.com and Wiktionary.",
            },
        }

    def _normalize_word(self, word: str) -> str:
        return " ".join(str(word or "").strip().lower().split())[:80]

    def _not_found(self, word: str) -> dict[str, Any]:
        return {
            "found": False,
            "word": word,
            "message": "No dictionary entry found.",
        }

    def _normalize_pronunciations(self, pronunciations: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized = []
        for pronunciation in pronunciations:
            text = str(pronunciation.get("text") or "").strip()
            if not text:
                continue
            normalized.append(
                {
                    "type": pronunciation.get("type") or "",
                    "text": text,
                    "tags": self._unique_strings(pronunciation.get("tags") or [])[:4],
                }
            )
        return normalized

    def _normalize_senses(self, senses: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized = []
        for sense in senses:
            definition = str(sense.get("definition") or "").strip()
            if not definition:
                continue

            normalized.append(
                {
                    "definition": definition,
                    "examples": self._unique_strings(sense.get("examples") or [])[:2],
                    "synonyms": self._unique_strings(sense.get("synonyms") or [])[:6],
                    "antonyms": self._unique_strings(sense.get("antonyms") or [])[:6],
                    "translations": self._normalize_chinese_translations(sense.get("translations") or []),
                }
            )
        return normalized

    def _normalize_chinese_translations(self, translations: list[dict[str, Any]]) -> list[str]:
        normalized = []
        for translation in translations:
            language = translation.get("language") or {}
            language_code = str(language.get("code") or "").lower()
            language_name = str(language.get("name") or "").lower()
            translated_word = str(translation.get("word") or "").strip()
            if translated_word and (language_code in CHINESE_LANGUAGE_CODES or "chinese" in language_name):
                normalized.append(translated_word)
        return self._unique_strings(normalized)

    def _unique_strings(self, values: list[Any]) -> list[str]:
        unique = []
        seen = set()
        for value in values:
            text = str(value or "").strip()
            key = text.lower()
            if text and key not in seen:
                seen.add(key)
                unique.append(text)
        return unique

    def _unique_pronunciations(self, values: list[dict[str, Any]]) -> list[dict[str, Any]]:
        unique = []
        seen = set()
        for value in values:
            key = (value.get("type") or "", value.get("text") or "")
            if value.get("text") and key not in seen:
                seen.add(key)
                unique.append(value)
        return unique
