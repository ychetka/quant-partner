#!/usr/bin/env python3
# Copyright (c) 2026 Alexandr Varenic / ychetka.
# SPDX-License-Identifier: MIT
import http.client
import importlib.util
import io
import json
import socket
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "partners"))

from backends.copilot_direct import CopilotDirectBackend  # noqa: E402
from backends.gemini import GeminiBackend  # noqa: E402
from backends.openai_compatible import OpenAICompatibleBackend  # noqa: E402
from core.errors import PartnerError  # noqa: E402
from core.http import _SafeRedirectHandler, post_json  # noqa: E402

FAKE_SERVER = ROOT / "tools" / "fake_openai_server.py"


def _load_fake_server_module():
    spec = importlib.util.spec_from_file_location("fake_openai_server", FAKE_SERVER)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {FAKE_SERVER}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FAKE = _load_fake_server_module()


class BackendHttpTest(unittest.TestCase):
    def test_cross_origin_redirect_is_rejected(self):
        req = urllib.request.Request("https://api.githubcopilot.com/models")
        with self.assertRaises(PartnerError) as ctx:
            _SafeRedirectHandler().redirect_request(
                req,
                io.BytesIO(b""),
                302,
                "Found",
                http.client.HTTPMessage(),
                "https://example.com/models",
            )
        self.assertEqual(ctx.exception.code, "partner_unreachable")

    def test_relative_cross_origin_redirect_is_rejected(self):
        req = urllib.request.Request("https://api.githubcopilot.com/models")
        with self.assertRaises(PartnerError):
            _SafeRedirectHandler().redirect_request(
                req,
                io.BytesIO(b""),
                302,
                "Found",
                http.client.HTTPMessage(),
                "//example.com/models",
            )

    def test_https_to_http_redirect_is_rejected(self):
        req = urllib.request.Request("https://api.githubcopilot.com/models")
        with self.assertRaises(PartnerError):
            _SafeRedirectHandler().redirect_request(
                req,
                io.BytesIO(b""),
                302,
                "Found",
                http.client.HTTPMessage(),
                "http://api.githubcopilot.com/models",
            )

    def test_invalid_auth_header_error_does_not_leak_secret(self):
        with self.assertRaises(PartnerError) as ctx:
            post_json(
                "https://example.com", {}, headers={"Authorization": "Bearer secret\n"}, timeout=1
            )
        self.assertEqual(ctx.exception.code, "invalid_config")
        self.assertNotIn("secret", ctx.exception.to_text())

    def test_malformed_response_json_maps_to_backend_error(self):
        # Regression pin for the except ordering in core.http.request_json:
        # JSONDecodeError is a ValueError subclass, so a malformed response
        # body must classify as backend_error, never invalid_config.
        with (
            patch("core.http._OPENER.open", return_value=io.BytesIO(b"<html>not json</html>")),
            self.assertRaises(PartnerError) as ctx,
        ):
            post_json("https://example.com", {})
        self.assertEqual(ctx.exception.code, "backend_error")

    def test_copilot_model_cache_checks_session_first(self):
        backend = CopilotDirectBackend({"github_oauth_token": "oauth"}, {}, 10)
        backend._models_cache = [{"id": "cached"}]
        with patch.object(
            backend, "_session", return_value=("https://api.githubcopilot.com", "session")
        ) as session:
            self.assertEqual(backend._model_entries(), [{"id": "cached"}])
        session.assert_called_once_with()

    def test_copilot_list_models_serves_catalog_cache(self):
        backend = CopilotDirectBackend({"github_oauth_token": "oauth"}, {}, 10)
        backend._models_cache = [{"id": "cached-model"}]
        with patch.object(
            backend, "_session", return_value=("https://api.githubcopilot.com", "session")
        ):
            self.assertEqual(backend.list_models(), ["cached-model"])

    def test_copilot_list_models_refresh_clears_catalog_cache(self):
        backend = CopilotDirectBackend({"github_oauth_token": "oauth"}, {}, 10)
        backend._models_cache = [{"id": "stale-model"}]
        fetched = []

        def fake_get(url, **kwargs):
            fetched.append(url)
            return {"data": [{"id": "fresh-model"}]}

        with (
            patch.object(
                backend, "_session", return_value=("https://api.githubcopilot.com", "session")
            ),
            patch("backends.copilot_direct.get_json", side_effect=fake_get),
        ):
            self.assertEqual(backend.list_models(refresh=True), ["fresh-model"])
            self.assertEqual(fetched, ["https://api.githubcopilot.com/models"])
            # The fresh catalog is cached again for non-refresh calls.
            self.assertEqual(backend.list_models(), ["fresh-model"])
            self.assertEqual(len(fetched), 1)

    def test_gemini_model_listing_follows_pagination(self):
        backend = GeminiBackend({"gemini_api_key": "secret"}, {"ipv4_only": False}, 10)
        pages = [
            {"models": [{"name": "models/b"}], "nextPageToken": "next"},
            {"models": [{"name": "models/a"}]},
        ]
        calls = []

        def fake_get(url, **kwargs):
            calls.append(url)
            return pages.pop(0)

        with patch("backends.gemini.get_json", side_effect=fake_get):
            self.assertEqual(backend.list_models(), ["a", "b"])
        self.assertEqual(len(calls), 2)
        self.assertIn("pageToken=next", calls[1])

    def test_gemini_complete_defaults_thinking_level_high(self):
        backend = GeminiBackend({"gemini_api_key": "secret"}, {"ipv4_only": False}, 10)
        payloads = []

        def fake_post(url, payload, **kwargs):
            payloads.append(payload)
            return {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}

        with patch("backends.gemini.post_json", side_effect=fake_post):
            backend.complete(
                [{"role": "user", "content": "ping"}],
                system_prompt="sys",
                model="gemini-3.5-flash",
                generation={},
            )
        self.assertEqual(payloads[0]["generationConfig"]["thinkingConfig"]["thinkingLevel"], "high")

    def test_gemini_complete_passes_explicit_thinking_level(self):
        backend = GeminiBackend({"gemini_api_key": "secret"}, {"ipv4_only": False}, 10)
        payloads = []

        def fake_post(url, payload, **kwargs):
            payloads.append(payload)
            return {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}

        with patch("backends.gemini.post_json", side_effect=fake_post):
            backend.complete(
                [{"role": "user", "content": "ping"}],
                system_prompt="sys",
                model="gemini-3.5-flash",
                generation={"thinking_level": "low"},
            )
        self.assertEqual(payloads[0]["generationConfig"]["thinkingConfig"]["thinkingLevel"], "low")

    def test_gemini_complete_continues_on_max_tokens(self):
        backend = GeminiBackend({"gemini_api_key": "secret"}, {"ipv4_only": False}, 10)
        payloads = []
        responses = iter(
            [
                {
                    "candidates": [
                        {
                            "content": {"parts": [{"text": "first-half "}]},
                            "finishReason": "MAX_TOKENS",
                        }
                    ],
                    "modelVersion": "models/gemini-3.5-flash",
                    "usageMetadata": {
                        "promptTokenCount": 10,
                        "candidatesTokenCount": 20,
                        "totalTokenCount": 30,
                    },
                },
                {
                    "candidates": [
                        {"content": {"parts": [{"text": "second-half"}]}, "finishReason": "STOP"}
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 40,
                        "candidatesTokenCount": 15,
                        "totalTokenCount": 55,
                    },
                },
            ]
        )

        def fake_post(url, payload, **kwargs):
            snapshot = dict(payload)
            snapshot["contents"] = list(payload["contents"])
            payloads.append(snapshot)
            return next(responses)

        with patch("backends.gemini.post_json", side_effect=fake_post):
            result = backend.complete_ex(
                [{"role": "user", "content": "ping"}],
                system_prompt="sys",
                model="gemini-3.5-flash",
                generation={},
            )
        self.assertEqual(result.text, "first-half second-half")
        self.assertEqual(result.model_used, "gemini-3.5-flash")
        self.assertEqual(len(payloads), 2)
        contents = payloads[1]["contents"]
        self.assertEqual(contents[-2], {"role": "model", "parts": [{"text": "first-half "}]})
        self.assertEqual(contents[-1]["role"], "user")
        self.assertIn("Continue exactly where you left off", contents[-1]["parts"][0]["text"])
        self.assertEqual(
            result.usage,
            {"prompt_tokens": 50, "candidates_tokens": 35, "total_tokens": 85},
        )

    def test_gemini_complete_respects_max_continuations_cap(self):
        backend = GeminiBackend({"gemini_api_key": "secret"}, {"ipv4_only": False}, 10)
        calls = []

        def fake_post(url, payload, **kwargs):
            calls.append(url)
            return {
                "candidates": [
                    {"content": {"parts": [{"text": "chunk"}]}, "finishReason": "MAX_TOKENS"}
                ]
            }

        with patch("backends.gemini.post_json", side_effect=fake_post):
            result = backend.complete_ex(
                [{"role": "user", "content": "ping"}],
                system_prompt="sys",
                model="gemini-3.5-flash",
                generation={"max_continuations": 1},
            )
        self.assertEqual(result.text, "chunkchunk")
        self.assertEqual(len(calls), 2)

    def test_gemini_complete_continues_on_finish_reason_max_tokens_spelling(self):
        backend = GeminiBackend({"gemini_api_key": "secret"}, {"ipv4_only": False}, 10)
        calls = []
        responses = iter(
            [
                {
                    "candidates": [
                        {
                            "content": {"parts": [{"text": "half"}]},
                            "finishReason": "FINISH_REASON_MAX_TOKENS",
                        }
                    ]
                },
                {
                    "candidates": [
                        {"content": {"parts": [{"text": "-done"}]}, "finishReason": "STOP"}
                    ]
                },
            ]
        )

        def fake_post(url, payload, **kwargs):
            calls.append(url)
            return next(responses)

        with patch("backends.gemini.post_json", side_effect=fake_post):
            result = backend.complete_ex(
                [{"role": "user", "content": "ping"}],
                system_prompt="sys",
                model="gemini-3.5-flash",
                generation={},
            )
        self.assertEqual(result.text, "half-done")
        self.assertEqual(len(calls), 2)

    def test_gemini_complete_empty_chunk_max_tokens_stops_loop(self):
        backend = GeminiBackend({"gemini_api_key": "secret"}, {"ipv4_only": False}, 10)
        calls = []
        responses = iter(
            [
                {
                    "candidates": [
                        {
                            "content": {"parts": [{"text": "first"}]},
                            "finishReason": "MAX_TOKENS",
                        }
                    ]
                },
                {"candidates": [{"content": {"parts": []}, "finishReason": "MAX_TOKENS"}]},
            ]
        )

        def fake_post(url, payload, **kwargs):
            calls.append(url)
            return next(responses)

        with patch("backends.gemini.post_json", side_effect=fake_post):
            result = backend.complete_ex(
                [{"role": "user", "content": "ping"}],
                system_prompt="sys",
                model="gemini-3.5-flash",
                generation={},
            )
        self.assertEqual(result.text, "first")
        self.assertEqual(len(calls), 2)

    def test_gemini_complete_counts_thoughts_tokens_toward_ceiling(self):
        backend = GeminiBackend({"gemini_api_key": "secret"}, {"ipv4_only": False}, 10)
        calls = []

        def fake_post(url, payload, **kwargs):
            calls.append(url)
            return {
                "candidates": [
                    {"content": {"parts": [{"text": "chunk"}]}, "finishReason": "MAX_TOKENS"}
                ],
                "usageMetadata": {"candidatesTokenCount": 6, "thoughtsTokenCount": 5},
            }

        with patch("backends.gemini.post_json", side_effect=fake_post):
            result = backend.complete_ex(
                [{"role": "user", "content": "ping"}],
                system_prompt="sys",
                model="gemini-3.5-flash",
                generation={"max_tokens": 10},
            )
        self.assertEqual(result.text, "chunk")
        self.assertEqual(len(calls), 1)

    def test_gemini_complete_stop_makes_single_call(self):
        backend = GeminiBackend({"gemini_api_key": "secret"}, {"ipv4_only": False}, 10)
        calls = []

        def fake_post(url, payload, **kwargs):
            calls.append(url)
            return {
                "candidates": [{"content": {"parts": [{"text": "done"}]}, "finishReason": "STOP"}]
            }

        with patch("backends.gemini.post_json", side_effect=fake_post):
            result = backend.complete_ex(
                [{"role": "user", "content": "ping"}],
                system_prompt="sys",
                model="gemini-3.5-flash",
                generation={},
            )
        self.assertEqual(result.text, "done")
        self.assertEqual(len(calls), 1)

    def test_gemini_complete_empty_response_still_raises(self):
        backend = GeminiBackend({"gemini_api_key": "secret"}, {"ipv4_only": False}, 10)

        def fake_post(url, payload, **kwargs):
            return {"candidates": [{"content": {"parts": []}, "finishReason": "SAFETY"}]}

        with (
            patch("backends.gemini.post_json", side_effect=fake_post),
            self.assertRaises(PartnerError) as ctx,
        ):
            backend.complete_ex(
                [{"role": "user", "content": "ping"}],
                system_prompt="sys",
                model="gemini-3.5-flash",
                generation={},
            )
        self.assertEqual(ctx.exception.code, "backend_error")
        self.assertIn("SAFETY", ctx.exception.to_text())

    def test_gemini_complete_thread_posts_interactions_payload(self):
        backend = GeminiBackend({"gemini_api_key": "secret"}, {"ipv4_only": False}, 10)
        requests = []

        def fake_post(url, payload, **kwargs):
            requests.append((url, dict(payload)))
            return {
                "id": "int-1",
                "status": "completed",
                "model": "models/gemini-4-argon",
                "steps": [
                    {
                        "type": "model_output",
                        "content": [{"type": "text", "text": "answer"}],
                    }
                ],
            }

        with patch("backends.gemini.post_json", side_effect=fake_post):
            result = backend.complete_thread(
                "ping",
                system_prompt="sys",
                model="gemini-4-argon",
                generation={"temperature": 0.9},
            )
        url, payload = requests[0]
        self.assertTrue(url.endswith("/v1beta/interactions"))
        self.assertIs(payload["store"], True)
        self.assertEqual(payload["input"], "ping")
        self.assertEqual(payload["system_instruction"], "sys")
        # The Interactions API exposes no temperature control; the
        # configured value must never leak into generation_config.
        self.assertNotIn("temperature", payload["generation_config"])
        self.assertEqual(payload["generation_config"]["thinking_level"], "high")
        self.assertEqual(payload["generation_config"]["max_output_tokens"], 8192)
        self.assertNotIn("previous_interaction_id", payload)
        self.assertEqual(result.text, "answer")
        self.assertEqual(result.interaction_id, "int-1")
        self.assertEqual(result.model_used, "gemini-4-argon")

    def test_gemini_complete_thread_chains_previous_interaction(self):
        backend = GeminiBackend({"gemini_api_key": "secret"}, {"ipv4_only": False}, 10)
        requests = []

        def fake_post(url, payload, **kwargs):
            requests.append(dict(payload))
            return {
                "id": "int-2",
                "status": "completed",
                "steps": [{"type": "model_output", "content": [{"type": "text", "text": "next"}]}],
            }

        with patch("backends.gemini.post_json", side_effect=fake_post):
            result = backend.complete_thread(
                "follow-up",
                system_prompt="sys",
                model="gemini-4-argon",
                generation={},
                previous_interaction_id="int-1",
            )
        payload = requests[0]
        self.assertEqual(payload["previous_interaction_id"], "int-1")
        # Only the new turn travels: history stays provider-side.
        self.assertEqual(payload["input"], "follow-up")
        self.assertNotIn("contents", payload)
        self.assertEqual(result.interaction_id, "int-2")

    def test_gemini_complete_thread_continuation_token_loop(self):
        backend = GeminiBackend({"gemini_api_key": "secret"}, {"ipv4_only": False}, 10)
        payloads = []
        responses = iter(
            [
                {
                    "id": "int-9",
                    "status": "requires_continuation",
                    "continuation_token": "tok-1",
                    "steps": [
                        {
                            "type": "model_output",
                            "content": [{"type": "text", "text": "first "}],
                        }
                    ],
                    "usage": {
                        "total_input_tokens": 10,
                        "total_output_tokens": 20,
                        "total_thought_tokens": 5,
                        "total_cached_tokens": 3,
                    },
                },
                {
                    "status": "completed",
                    "steps": [
                        {
                            "type": "model_output",
                            "content": [{"type": "text", "text": "second"}],
                        }
                    ],
                    "usage": {
                        "total_input_tokens": 40,
                        "total_output_tokens": 15,
                        "total_thought_tokens": 7,
                        "total_cached_tokens": 2,
                    },
                },
            ]
        )

        def fake_post(url, payload, **kwargs):
            payloads.append(dict(payload))
            return next(responses)

        with patch("backends.gemini.post_json", side_effect=fake_post):
            result = backend.complete_thread(
                "ping",
                system_prompt="sys",
                model="gemini-4-argon",
                generation={},
            )
        self.assertEqual(result.text, "first second")
        self.assertEqual(len(payloads), 2)
        self.assertEqual(
            payloads[1],
            {"model": "gemini-4-argon", "store": True, "continuation_token": "tok-1"},
        )
        # The interaction id comes from the first response; usage is
        # normalized and summed across continuation calls.
        self.assertEqual(result.interaction_id, "int-9")
        self.assertEqual(
            result.usage,
            {
                "prompt_tokens": 50,
                "candidates_tokens": 35,
                "thoughts_tokens": 12,
                "cached_tokens": 5,
            },
        )

    def test_gemini_complete_thread_empty_text_is_backend_error(self):
        backend = GeminiBackend({"gemini_api_key": "secret"}, {"ipv4_only": False}, 10)

        def fake_post(url, payload, **kwargs):
            return {"id": "int-1", "status": "failed", "steps": []}

        with (
            patch("backends.gemini.post_json", side_effect=fake_post),
            self.assertRaises(PartnerError) as ctx,
        ):
            backend.complete_thread(
                "ping",
                system_prompt="sys",
                model="gemini-4-argon",
                generation={},
            )
        self.assertEqual(ctx.exception.code, "backend_error")
        self.assertIn("failed", ctx.exception.to_text())


class OpenAICompatibleLiveTest(unittest.TestCase):
    """Drive OpenAICompatibleBackend against the threaded fake endpoint."""

    def setUp(self):
        self.server = FAKE.build_server(0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}/v1"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _backend(self, base_url=None):
        return OpenAICompatibleBackend(
            {"api_key": "fake-test-key"},
            {"openai": {"base_url": base_url or self.base_url}},
            10,
        )

    def _complete_ex(self, backend, model="fake-model-a"):
        return backend.complete_ex(
            [{"role": "user", "content": "ping"}],
            system_prompt="sys",
            model=model,
            generation={},
        )

    def test_healthz_reports_ready(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/healthz", timeout=5) as res:
            self.assertEqual(res.status, 200)

    def test_list_models_returns_fake_ids(self):
        self.assertEqual(self._backend().list_models(), ["fake-model-a", "fake-model-b"])

    def test_complete_ex_reports_echoed_model(self):
        result = self._complete_ex(self._backend())
        self.assertTrue(result.text.startswith("fake-ok:"))
        self.assertIn("ping", result.text)
        # Without --served-model the fake echoes the requested model.
        self.assertEqual(result.model_used, "fake-model-a")

    def test_served_model_override_wins_over_request(self):
        server = FAKE.build_server(0, served_model="fake-served-model")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            backend = self._backend(f"http://127.0.0.1:{port}/v1")
            result = self._complete_ex(backend, model="fake-model-a")
            # Provenance verdict: model_used carries the response-side
            # model verbatim, which may differ from the requested one.
            self.assertEqual(result.model_used, "fake-served-model")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_unknown_path_returns_json_404(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(f"http://127.0.0.1:{self.port}/v1/nope", timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        body = json.loads(ctx.exception.read())
        self.assertIn("error", body)

    def test_unreachable_endpoint_raises_partner_unreachable(self):
        # Bound but never listen()ing: the port stays taken for the
        # whole test (no bind-then-close reclaim window) while the
        # kernel refuses connections.
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        try:
            port = sock.getsockname()[1]
            backend = self._backend(f"http://127.0.0.1:{port}/v1")
            with self.assertRaises(PartnerError) as ctx:
                self._complete_ex(backend)
            self.assertEqual(ctx.exception.code, "partner_unreachable")
            with self.assertRaises(PartnerError) as ctx:
                backend.list_models()
            self.assertEqual(ctx.exception.code, "partner_unreachable")
        finally:
            sock.close()


if __name__ == "__main__":
    unittest.main()
