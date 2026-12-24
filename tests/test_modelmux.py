"""The modelmux picker against a stand-in gateway (no network, no keys).

Run: python -m unittest discover -s tests
"""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from clipmill.engine import highlights

WORDS = ("Nobody tells you this about money. You save for ten years and it is still not enough. "
         "Here is the one rule that changed it for me. Spend less than you earn and invest the rest. "
         "That is the whole secret.").split()


def transcript() -> dict:
    words = [{"w": w, "s": i * 0.5, "e": i * 0.5 + 0.4, "p": 0.9} for i, w in enumerate(WORDS)]
    return {"language": "en", "segments": [{"s": 0.0, "e": words[-1]["e"], "text": " ".join(WORDS), "words": words}]}


class Gateway:
    """A tiny HTTP server that answers /v1/chat with whatever `reply` is set to."""

    def __init__(self):
        self.reply, self.status, self.requests = {}, 200, []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                outer.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                payload = json.dumps(outer.reply).encode()
                self.send_response(outer.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


CLIP = {"start": 0.0, "end": 16.9, "title": "The one money rule", "hook": "Nobody tells you this",
        "caption": "One rule.", "hashtags": ["money"], "score": 88, "reason": "Strong open."}


class ModelmuxPickerTest(unittest.TestCase):
    def setUp(self):
        self.gw = Gateway()
        self.addCleanup(self.gw.close)
        self.settings = {"modelmux_url": self.gw.url, "modelmux_route": "quality", "anthropic_api_key": ""}

    def pick(self, **over):
        details: dict = {}
        clips, method = highlights.pick_clips(transcript(), 1, 5, 60, {**self.settings, **over}, details=details)
        return clips, method, details

    def test_uses_the_gateway_and_records_model_and_cost(self):
        self.gw.reply = {"provider": "openai", "model": "gpt-5", "parsed": {"clips": [CLIP]}, "costUsd": 0.0123,
                         "latencyMs": 900, "attempts": [
                             {"provider": "anthropic", "model": "claude-sonnet-5-5", "outcome": "provider_error"},
                             {"provider": "openai", "model": "gpt-5", "outcome": "ok"}]}
        clips, method, details = self.pick()
        self.assertEqual(method, "modelmux")
        self.assertEqual(clips[0]["hook"], "Nobody tells you this")
        self.assertEqual(details, {"provider": "openai", "model": "gpt-5", "cost_usd": 0.0123,
                                   "latency_ms": 900, "failed_attempts": 1})
        sent = self.gw.requests[0]
        self.assertEqual(sent["route"], "quality")
        self.assertIn("clips", sent["json_schema"]["properties"])
        self.assertGreater(sent["timeout_ms"], 30_000)
        self.assertIn("Nobody tells you this about money.", sent["messages"][1]["content"])

    def test_a_provider_slash_model_route_pins_that_model(self):
        self.gw.reply = {"provider": "anthropic", "model": "claude-haiku-5-5", "parsed": {"clips": [CLIP]},
                         "costUsd": None, "attempts": []}
        _, _, details = self.pick(modelmux_route="anthropic/claude-haiku-5-5")
        self.assertEqual(self.gw.requests[0]["model"], "anthropic/claude-haiku-5-5")
        self.assertNotIn("route", self.gw.requests[0])
        self.assertIsNone(details["cost_usd"])  # the gateway had no price for the model

    def test_falls_back_to_the_offline_scorer_when_every_model_fails(self):
        self.gw.status = 502
        self.gw.reply = {"error": "all targets failed", "attempts": [
            {"provider": "anthropic", "model": "claude-sonnet-5-5", "outcome": "skipped", "error": "no API key configured"}]}
        clips, method, details = self.pick()
        self.assertEqual(method, "heuristic")
        self.assertEqual(details, {})
        self.assertTrue(clips)

    def test_falls_back_when_the_gateway_is_not_running(self):
        self.gw.close()
        clips, method, _ = self.pick()
        self.assertEqual(method, "heuristic")
        self.assertTrue(clips)

    def test_no_gateway_set_means_no_gateway_call(self):
        _, method, _ = self.pick(modelmux_url="")
        self.assertEqual(method, "heuristic")
        self.assertEqual(self.gw.requests, [])


if __name__ == "__main__":
    unittest.main()
