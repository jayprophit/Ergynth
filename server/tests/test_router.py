"""Multi-model router and Gemini adapter tests (no network)."""
from __future__ import annotations
import json, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import providers, router


class TestRouter(unittest.TestCase):
    AVAIL = ["openai", "anthropic", "gemini", "ollama", "llamacpp", "genesis", "groq"]

    def test_modes(self):
        self.assertEqual(router.route("offline", self.AVAIL), ["ollama", "llamacpp"])
        self.assertEqual(router.route("genesis", self.AVAIL)[0], "genesis")
        self.assertEqual(router.route("third_party", self.AVAIL)[0], "gemini")
        ff = router.route("free_first", self.AVAIL)
        self.assertEqual(ff[:2], ["ollama", "llamacpp"])
        self.assertLess(ff.index("gemini"), ff.index("openai"))
        self.assertEqual(set(router.route("auto", self.AVAIL)), set(self.AVAIL))
        self.assertEqual(len(router.route("consensus", self.AVAIL)), 2)
        with self.assertRaises(ValueError):
            router.route("nonsense", self.AVAIL)
        self.assertEqual(router.route("third_party", []), [])

    def test_run_chain_falls_back(self):
        calls = []
        def call(kind):
            calls.append(kind)
            if kind != "gemini":
                raise providers.ProviderError("down: " + kind)
            return {"text": "ok"}
        used, out = router.run_chain(["ollama", "gemini"], call)
        self.assertEqual(used, "gemini")
        self.assertEqual(out["text"], "ok")
        self.assertEqual(calls, ["ollama", "gemini"])
        with self.assertRaises(providers.ProviderError):
            router.run_chain([], lambda k: None)

    def test_catalog_and_build_provider(self):
        for k in ("openrouter", "llamacpp", "bitnet", "gemini", "xai", "deepseek", "mistral"):
            self.assertIn(k, providers.CATALOG)
        self.assertIsInstance(providers.build_provider("gemini", "gemini-2.0-flash", "KEY123"), providers.GeminiProvider)
        self.assertIsInstance(providers.build_provider("anthropic", "claude-x", "k"), providers.AnthropicProvider)
        self.assertIsInstance(providers.build_provider("openai", "gpt-x", "k"), providers.OpenAICompatProvider)
        self.assertIsInstance(providers.build_provider("ollama", "llama3"), providers.OllamaProvider)
        with self.assertRaises(providers.ProviderError):
            providers.build_provider("nope")
        with self.assertRaises(providers.ProviderError):
            providers.build_provider("genesis", "g1")

    def test_gemini_request_shape_and_parse(self):
        g = providers.GeminiProvider("https://generativelanguage.googleapis.com/v1beta", "gemini-2.0-flash", "KEY123")
        req = g.build_request([{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}], max_tokens=99)
        self.assertIn("/models/gemini-2.0-flash:generateContent?key=KEY123", req.url)
        body = json.loads(req.body)
        self.assertEqual(body["systemInstruction"]["parts"][0]["text"], "be brief")
        self.assertEqual(body["generationConfig"]["maxOutputTokens"], 99)
        out = g.parse_response(json.dumps({"candidates": [{"content": {"parts": [{"text": "yo"}]}, "finishReason": "STOP"}], "usageMetadata": {"totalTokenCount": 12}}))
        self.assertEqual(out["text"], "yo")
        self.assertEqual(out["usage"]["total_tokens"], 12)
        self.assertIn("***", g.redact("bad KEY123 here"))
        self.assertEqual(g.parse_stream_line("data: " + json.dumps({"candidates": [{"content": {"parts": [{"text": "a"}]}}]})), "a")


if __name__ == "__main__":
    unittest.main()
