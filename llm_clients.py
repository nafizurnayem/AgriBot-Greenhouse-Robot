from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any


class LLMUnavailableError(RuntimeError):
    """Raised when an optional language-model service cannot return a reply."""


def _bounded_messages(messages: list[dict[str, str]], *, limit: int = 8) -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    for item in messages[-limit:]:
        role = str(item.get("role", "")).strip().lower()
        content = str(item.get("content", "")).strip()
        if role not in {"user", "assistant"} or not content:
            continue
        cleaned.append({"role": role, "content": content[:1200]})
    return cleaned


@dataclass(frozen=True)
class GeneratedText:
    text: str
    backend: str


class OllamaChatClient:
    def __init__(self) -> None:
        self.base_url = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").strip().rstrip("/")
        self.model = os.environ.get("OLLAMA_MODEL", "qwen2.5:3b").strip()
        self.timeout = float(os.environ.get("OLLAMA_TIMEOUT_SECONDS", "120"))
        self.num_predict = int(os.environ.get("OLLAMA_NUM_PREDICT", "180"))
        self.num_ctx = int(os.environ.get("OLLAMA_NUM_CTX", "2048"))

    @property
    def enabled(self) -> bool:
        return bool(self.base_url and self.model)

    def generate(self, system_prompt: str, messages: list[dict[str, str]], *,
                 max_tokens: int | None = None, timeout_seconds: float | None = None) -> GeneratedText:
        if not self.enabled:
            raise LLMUnavailableError("Ollama is not configured.")
        payload_messages = [{"role": "system", "content": system_prompt}]
        payload_messages.extend(_bounded_messages(messages))
        payload = {
            "model": self.model,
            "messages": payload_messages,
            "stream": False,
            "options": {
                "temperature": 0.15,
                "top_p": 0.85,
                "repeat_penalty": 1.18,
                "num_predict": max_tokens if max_tokens is not None else self.num_predict,
                "num_ctx": self.num_ctx,
            },
        }
        request = urllib.request.Request(
            f"{self.base_url}/api/chat",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout_seconds if timeout_seconds is not None else self.timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
            text = str(body["message"]["content"]).strip()
            if not text:
                raise ValueError("empty Ollama response")
            return GeneratedText(text=text, backend=f"ollama:{self.model}")
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise LLMUnavailableError(f"Ollama request failed: {type(exc).__name__}") from exc


class GeminiTextClient:
    def __init__(self) -> None:
        primary = os.environ.get("GEMINI_API_KEY", "").strip()
        backups = os.environ.get("GEMINI_BACKUP_API_KEYS", "")
        candidates = [primary, *backups.replace("\n", ",").split(",")]
        self.api_keys = tuple(dict.fromkeys(key.strip() for key in candidates if key.strip()))
        self.model = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash").strip()
        self.timeout = float(os.environ.get("GEMINI_TIMEOUT_SECONDS", "25"))

    @property
    def enabled(self) -> bool:
        return bool(self.api_keys and self.model)

    def generate(
        self,
        system_prompt: str,
        messages: list[dict[str, str]],
        *,
        response_mime_type: str = "text/plain",
    ) -> GeneratedText:
        if not self.enabled:
            raise LLMUnavailableError("Gemini is not configured.")

        contents: list[dict[str, Any]] = []
        for item in _bounded_messages(messages):
            role = "model" if item["role"] == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": item["content"]}]})
        if not contents:
            raise LLMUnavailableError("No valid chat message was supplied.")

        endpoint = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            + urllib.parse.quote(self.model, safe="")
            + ":generateContent"
        )
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": 320,
                "responseMimeType": response_mime_type,
            },
        }
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        failures: list[str] = []
        for api_key in self.api_keys:
            request = urllib.request.Request(
                endpoint,
                data=encoded,
                headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    body = json.loads(response.read().decode("utf-8"))
                text = str(body["candidates"][0]["content"]["parts"][0]["text"]).strip()
                if not text:
                    raise ValueError("empty Gemini response")
                return GeneratedText(text=text, backend=f"gemini:{self.model}")
            except urllib.error.HTTPError as exc:
                failures.append(f"HTTP {exc.code}")
            except (urllib.error.URLError, TimeoutError, KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
                failures.append(type(exc).__name__)
        reason = failures[-1] if failures else "unknown error"
        raise LLMUnavailableError(f"Gemini request failed: {reason}")
