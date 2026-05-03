from __future__ import annotations

import json
import os
import socket
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_CLAWKEY_BASE_URL = "https://api.clawkey.vip/v1"
DEFAULT_CLAWKEY_MODEL = "gpt-5.5"
DEFAULT_CLAWKEY_API = "responses"


class LLMClientError(Exception):
    pass


class ClawkeyClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self.api_key = (api_key if api_key is not None else os.environ.get("CLAWKEY_API_KEY") or "").strip()
        self.base_url = (base_url or os.environ.get("CLAWKEY_BASE_URL") or DEFAULT_CLAWKEY_BASE_URL).rstrip("/")
        self.model = (model or os.environ.get("CLAWKEY_MODEL") or DEFAULT_CLAWKEY_MODEL).strip()
        self.api = (os.environ.get("CLAWKEY_API") or DEFAULT_CLAWKEY_API).strip().lower()
        self.timeout = timeout if timeout is not None else float(os.environ.get("CLAWKEY_TIMEOUT", "12"))

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.model and self.base_url)

    def chat_json(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.35,
        max_tokens: int = 700,
    ) -> dict[str, Any]:
        content = self.chat(messages=messages, temperature=temperature, max_tokens=max_tokens)
        try:
            return json.loads(self._extract_json(content))
        except json.JSONDecodeError as error:
            raise LLMClientError("LLM response was not valid JSON.") from error

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.35,
        max_tokens: int = 700,
    ) -> str:
        if not self.is_configured:
            raise LLMClientError("CLAWKEY_API_KEY is not configured.")

        if self.api in {"responses", "openai-responses"}:
            return self._responses(messages=messages, temperature=temperature, max_tokens=max_tokens)

        return self._chat_completions(messages=messages, temperature=temperature, max_tokens=max_tokens)

    def _responses(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float,
        max_tokens: int,
    ) -> str:
        instructions = "\n\n".join(message["content"] for message in messages if message.get("role") == "system")
        input_text = "\n\n".join(
            f"{message.get('role', 'user')}: {message.get('content', '')}"
            for message in messages
            if message.get("role") != "system"
        )
        payload = {
            "model": self.model,
            "instructions": instructions,
            "input": input_text,
            "temperature": temperature,
            "max_output_tokens": max_tokens,
            "stream": False,
        }
        request = self._build_request("/responses", payload)
        response_payload = self._read_json_response(request)

        content_parts = []
        for output_item in response_payload.get("output") or []:
            if output_item.get("type") != "message":
                continue
            for content_item in output_item.get("content") or []:
                text = content_item.get("text")
                if isinstance(text, str) and text.strip():
                    content_parts.append(text.strip())

        content = "\n".join(content_parts).strip()
        if not content:
            raise LLMClientError("LLM service returned empty content.")
        return content

    def _chat_completions(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float,
        max_tokens: int,
    ) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        request = self._build_request("/chat/completions", payload)
        response_payload = self._read_json_response(request)

        try:
            content = response_payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise LLMClientError("LLM service returned an unexpected payload.") from error

        if not isinstance(content, str) or not content.strip():
            raise LLMClientError("LLM service returned empty content.")
        return content.strip()

    def _build_request(self, path: str, payload: dict[str, Any]) -> Request:
        return Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "User-Agent": "graded-reading-app/1.0",
            },
            method="POST",
        )

    def _read_json_response(self, request: Request) -> dict[str, Any]:
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw_response = response.read().decode("utf-8")
        except HTTPError as error:
            details = error.read().decode("utf-8", errors="replace")[:300]
            raise LLMClientError(f"LLM service returned HTTP {error.code}: {details}") from error
        except (TimeoutError, URLError, socket.timeout) as error:
            raise LLMClientError("LLM service is unavailable.") from error

        if raw_response.lstrip().startswith("data:"):
            raw_response = self._collect_sse_data(raw_response)

        try:
            return json.loads(raw_response)
        except json.JSONDecodeError as error:
            raise LLMClientError("LLM service returned invalid data.") from error

    def _collect_sse_data(self, raw_response: str) -> str:
        chunks = []
        for line in raw_response.splitlines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            data = line.removeprefix("data:").strip()
            if not data or data == "[DONE]":
                continue
            chunks.append(data)
        if len(chunks) == 1:
            return chunks[0]
        return json.dumps({"chunks": chunks})

    def _extract_json(self, content: str) -> str:
        text = content.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            text = "\n".join(lines).strip()

        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and start < end:
            return text[start : end + 1]
        return text
