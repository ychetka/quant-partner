#!/usr/bin/env python3
# Copyright (c) 2026 Alexandr Varenic / ychetka.
# SPDX-License-Identifier: MIT
"""Gemini REST backend."""

from __future__ import annotations

import socket
from typing import Any
from urllib.parse import urlencode

from core.errors import PartnerError, invalid_config
from core.http import get_json, post_json

from .base import CompletionResult

API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
_IPV4_PATCHED = False


def _force_ipv4() -> None:
    """Keep Google AI POSTs on IPv4 on hosts with broken IPv6 egress."""
    global _IPV4_PATCHED
    if _IPV4_PATCHED:
        return
    original = socket.getaddrinfo

    def ipv4_only(host: str, port: int, *args: Any, **kwargs: Any):
        return [x for x in original(host, port, *args, **kwargs) if x[0] == socket.AF_INET]

    socket.getaddrinfo = ipv4_only
    _IPV4_PATCHED = True


class GeminiBackend:
    def __init__(self, auth: dict[str, Any], options: dict[str, Any], timeout: int) -> None:
        self.api_key = str(auth.get("gemini_api_key", ""))
        self.timeout = timeout
        self.secrets = [self.api_key]
        if options.get("ipv4_only", True):
            _force_ipv4()

    def _require_key(self) -> None:
        if not self.api_key or "HERE" in self.api_key.upper():
            raise invalid_config(
                "gemini_api_key is not configured",
                "set partners[].auth.gemini_api_key in partners/config.json",
            )

    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}

    def list_models(self, refresh: bool = False) -> list[str]:
        # ``refresh`` is accepted for protocol parity; the catalog is
        # fetched on every call and nothing is cached.
        self._require_key()
        models = []
        page_token = ""
        for _ in range(100):
            query = f"?{urlencode({'pageToken': page_token})}" if page_token else ""
            out = get_json(
                f"{API_ROOT}/models{query}",
                headers=self._headers(),
                timeout=self.timeout,
                secrets=self.secrets,
            )
            models.extend(out.get("models", []))
            page_token = str(out.get("nextPageToken") or "")
            if not page_token:
                break
        return sorted(
            str(model.get("name", "")).removeprefix("models/")
            for model in models
            if model.get("name")
        )

    @staticmethod
    def _response_model(out: dict[str, Any]) -> str | None:
        """Served model from ``modelVersion`` stripped of ``models/``; absent means ``None``."""
        version = out.get("modelVersion")
        if not isinstance(version, str) or not version:
            return None
        return version.removeprefix("models/") or None

    @staticmethod
    def _response_usage(out: dict[str, Any]) -> dict[str, int] | None:
        """Token counts from ``usageMetadata``; ``None`` when nothing usable.

        Only integer ``promptTokenCount``/``candidatesTokenCount``/
        ``totalTokenCount``/``thoughtsTokenCount``/
        ``cachedContentTokenCount`` values are kept, normalized to
        ``prompt_tokens``/``candidates_tokens``/``total_tokens``/
        ``thoughts_tokens``/``cached_tokens``; missing or non-integer
        counters are omitted.
        """
        raw = out.get("usageMetadata")
        if not isinstance(raw, dict):
            return None
        usage: dict[str, int] = {}
        for provider_key, key in (
            ("promptTokenCount", "prompt_tokens"),
            ("candidatesTokenCount", "candidates_tokens"),
            ("totalTokenCount", "total_tokens"),
            ("thoughtsTokenCount", "thoughts_tokens"),
            ("cachedContentTokenCount", "cached_tokens"),
        ):
            value = raw.get(provider_key)
            if type(value) is int:
                usage[key] = value
        return usage or None

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        system_prompt: str,
        model: str,
        generation: dict[str, Any],
    ) -> str:
        return self.complete_ex(
            messages, system_prompt=system_prompt, model=model, generation=generation
        ).text

    @staticmethod
    def _interaction_text(out: dict[str, Any]) -> str:
        """Model-authored text of one interaction response.

        Only ``text`` content parts of ``model_output`` steps count;
        thought summaries and tool-call steps contribute nothing.
        """
        text = ""
        for step in out.get("steps") or []:
            if not isinstance(step, dict) or step.get("type") != "model_output":
                continue
            for part in step.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "text":
                    text += str(part.get("text", ""))
        return text

    @staticmethod
    def _interaction_usage(out: dict[str, Any]) -> dict[str, int]:
        """Token counts of one interaction response, normalized like generateContent usage."""
        raw = out.get("usage")
        if not isinstance(raw, dict):
            return {}
        usage: dict[str, int] = {}
        for provider_key, key in (
            ("total_input_tokens", "prompt_tokens"),
            ("total_output_tokens", "candidates_tokens"),
            ("total_tokens", "total_tokens"),
            ("total_thought_tokens", "thoughts_tokens"),
            ("total_cached_tokens", "cached_tokens"),
        ):
            value = raw.get(provider_key)
            if type(value) is int:
                usage[key] = value
        return usage

    def complete_thread(
        self,
        prompt: str,
        *,
        system_prompt: str,
        model: str,
        generation: dict[str, Any],
        previous_interaction_id: str | None = None,
    ) -> CompletionResult:
        """One turn of a server-side threaded conversation (Interactions API).

        The provider retains interaction state server-side (``store`` is
        passed explicitly; retention is provider-side, currently seven
        days). ``previous_interaction_id`` chains the turn onto the
        stored conversation so the wire carries only the new input.
        The response ``interaction_id`` is the handle the next turn must
        chain onto. Long decodes are resumed through the provider's
        ``continuation_token`` loop, bounded by ``max_continuations``
        exactly like the generateContent MAX_TOKENS loop. Note the
        Interactions API exposes no temperature control; ``temperature``
        in ``generation`` is ignored on this path.

        Usage counters are summed across the ``continuation_token``
        calls on the assumption that each response carries per-call
        counters; if the provider ever returns cumulative counters on
        continuation calls, the totals overcount. ``model_used`` falls
        back to the response ``model`` field when ``modelVersion`` is
        absent, and that field may simply echo the requested model, so
        the ``model_match`` flag derived from it can be weaker evidence
        on this path.
        """
        self._require_key()
        thinking_level = str(generation.get("thinking_level") or "high")
        max_tokens = int(generation.get("max_tokens", 8192))
        continuations = int(generation.get("max_continuations", 8))
        payload: dict[str, Any] = {
            "model": model,
            "input": prompt,
            "store": True,
            "generation_config": {
                "max_output_tokens": max_tokens,
                "thinking_level": thinking_level,
            },
        }
        if system_prompt:
            payload["system_instruction"] = system_prompt
        if previous_interaction_id:
            payload["previous_interaction_id"] = previous_interaction_id
        full_text = ""
        model_used = None
        interaction_id = None
        usage: dict[str, int] = {}
        status = ""
        while True:
            out = post_json(
                f"{API_ROOT}/interactions",
                payload,
                headers=self._headers(),
                timeout=self.timeout,
                secrets=self.secrets,
            )
            interaction_id = interaction_id or out.get("id") or None
            status = str(out.get("status") or "")
            full_text += self._interaction_text(out)
            model_used = (
                model_used
                or self._response_model(out)
                # The ``model`` field may just echo the requested model,
                # so it is weaker provenance than ``modelVersion``.
                or (str(out.get("model") or "").removeprefix("models/") or None)
            )
            # Per-call counters are summed; cumulative continuation
            # counters would overcount (see docstring).
            for key, value in self._interaction_usage(out).items():
                usage[key] = usage.get(key, 0) + value
            token = out.get("continuation_token")
            if status != "requires_continuation" or not token or continuations <= 0:
                break
            continuations -= 1
            payload = {"model": model, "store": True, "continuation_token": token}
        text = full_text.strip()
        if not text:
            raise PartnerError(
                "backend_error",
                f"Gemini interaction returned an empty response ({status or 'no status'})",
            )
        return CompletionResult(
            text=text,
            model_used=model_used,
            usage=usage or None,
            interaction_id=interaction_id,
        )

    def complete_ex(
        self,
        messages: list[dict[str, str]],
        *,
        system_prompt: str,
        model: str,
        generation: dict[str, Any],
    ) -> CompletionResult:
        self._require_key()
        contents = []
        for message in messages:
            role = message.get("role", "user")
            if role == "assistant":
                role = "model"
            if role not in ("user", "model"):
                continue
            contents.append({"role": role, "parts": [{"text": message.get("content", "")}]})
        if not contents:
            raise PartnerError("invalid_request", "messages are empty")
        thinking_level = str(generation.get("thinking_level") or "high")
        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": generation.get("temperature", 0.3),
                "maxOutputTokens": generation.get("max_tokens", 8192),
                "thinkingConfig": {"thinkingLevel": thinking_level},
            },
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        full_text = ""
        model_used = None
        usage: dict[str, int] = {}
        continuations = int(generation.get("max_continuations", 8))
        max_tokens = int(generation.get("max_tokens", 8192))
        candidates: list[dict[str, Any]] = []
        while True:
            out = post_json(
                f"{API_ROOT}/models/{model}:generateContent",
                payload,
                headers=self._headers(),
                timeout=self.timeout,
                secrets=self.secrets,
            )
            candidates = out.get("candidates") or []
            parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
            chunk = "".join(str(part.get("text", "")) for part in parts)
            full_text += chunk
            finish_reason = str(candidates[0].get("finishReason", "")) if candidates else ""
            model_used = model_used or self._response_model(out)
            for key, value in (self._response_usage(out) or {}).items():
                usage[key] = usage.get(key, 0) + value
            if (
                finish_reason not in ("MAX_TOKENS", "FINISH_REASON_MAX_TOKENS")
                or continuations <= 0
                or not chunk
                or usage.get("candidates_tokens", 0) + usage.get("thoughts_tokens", 0) >= max_tokens
            ):
                break
            continuations -= 1
            contents.append({"role": "model", "parts": [{"text": chunk}]})
            contents.append(
                {
                    "role": "user",
                    "parts": [
                        {
                            "text": "Continue exactly where you left off. "
                            "Output only the continuation, no preamble, no repetition."
                        }
                    ],
                }
            )
        text = full_text.strip()
        if not text:
            reason = (
                candidates[0].get("finishReason", "empty response")
                if candidates
                else "no candidates"
            )
            raise PartnerError("backend_error", f"Gemini returned an empty response ({reason})")
        return CompletionResult(text=text, model_used=model_used, usage=usage or None)
