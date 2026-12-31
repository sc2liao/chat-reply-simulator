import os
import unittest
from unittest import mock

import _path  # noqa: F401
from chatsim.llm import OllamaClient, OllamaError, same_model, strip_think
from stub_ollama import StubOllama, free_port_url


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.stub = StubOllama().__enter__()
        self.client = OllamaClient(self.stub.url, timeout=10)

    def tearDown(self):
        self.stub.__exit__(None, None, None)

    def test_version_and_models(self):
        self.assertEqual(self.client.version(), "0.0.0-stub")
        self.assertEqual(self.client.list_models(), ["stub-chat:1b", "stub-embed:1b"])
        self.assertTrue(self.client.has_model("stub-chat:1b"))
        self.assertFalse(self.client.has_model("qwen3:8b"))
        self.assertEqual(self.client.capabilities("stub-embed:1b"), ["embedding"])

    def test_chat_sends_think_false_and_reads_timings(self):
        res = self.client.chat("stub-chat:1b", [{"role": "user", "content": "嗨"}], options={"temperature": 0.5})
        self.assertEqual(res.text, "好啊～\n你呢？")
        body = self.stub.chat_bodies()[-1]
        self.assertIs(body["think"], False)
        self.assertIs(body["stream"], False)
        self.assertEqual(body["options"], {"temperature": 0.5})
        self.assertEqual((res.prompt_tokens, res.prompt_seconds, res.reply_tokens), (42, 1.5, 7))
        self.assertIn("prompt 42 tokens in 1.5 s", res.timing())

    def test_streaming_passes_pieces_on(self):
        pieces = []
        res = self.client.chat("stub-chat:1b", [{"role": "user", "content": "嗨"}], on_text=pieces.append)
        self.assertGreater(len(pieces), 1)
        self.assertEqual("".join(pieces), "好啊～\n你呢？")
        self.assertEqual(res.text, "好啊～\n你呢？")
        self.assertIs(self.stub.chat_bodies()[-1]["stream"], True)

    def test_think_blocks_are_removed(self):
        self.stub.reply = "<think>\n嗯</think>\n好"
        self.assertEqual(self.client.chat("stub-chat:1b", []).text, "好")
        self.assertEqual(strip_think("<think>unfinished"), "")

    def test_embed(self):
        vecs = self.client.embed("stub-embed:1b", ["你好", "今天"])
        self.assertEqual((len(vecs), len(vecs[0])), (2, 16))
        self.assertEqual(self.client.embed("stub-embed:1b", []), [])

    def test_missing_model_says_how_to_pull_it(self):
        with self.assertRaises(OllamaError) as ctx:
            self.client.chat("qwen3:8b", [])
        self.assertIn("ollama pull qwen3:8b", str(ctx.exception))

    def test_chat_model_cannot_embed(self):
        with self.assertRaises(OllamaError) as ctx:
            self.client.embed("stub-chat:1b", ["x"])
        self.assertIn("embedding model", str(ctx.exception))

    def test_other_http_errors(self):
        self.stub.fail_chat = (500, "model requires more system memory")
        with self.assertRaises(OllamaError) as ctx:
            self.client.chat("stub-chat:1b", [])
        self.assertIn("HTTP 500", str(ctx.exception))
        self.assertIn("more system memory", str(ctx.exception))

    def test_a_stream_that_goes_silent_is_a_clear_timeout(self):
        self.stub.stall_after = 1
        pieces = []
        with self.assertRaises(OllamaError) as ctx:
            OllamaClient(self.stub.url, timeout=0.2).chat("stub-chat:1b", [], on_text=pieces.append)
        self.assertIn("did not answer within 0.2 s", str(ctx.exception))
        self.assertEqual(len(pieces), 1)

    def test_an_answer_that_is_not_ollama_is_a_clear_error(self):
        self.stub.garble_after = 1
        with self.assertRaises(OllamaError) as ctx:
            self.client.chat("stub-chat:1b", [], on_text=lambda piece: None)
        self.assertIn("not what Ollama sends", str(ctx.exception))

    def test_an_error_in_the_callback_is_not_hidden(self):
        def broken(piece):
            raise UnicodeEncodeError("cp1252", piece, 0, 1, "cannot print")
        with self.assertRaises(UnicodeEncodeError):
            self.client.chat("stub-chat:1b", [], on_text=broken)

    def test_a_system_proxy_is_never_used(self):
        with mock.patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9",
                                          "NO_PROXY": "", "no_proxy": ""}):
            self.assertEqual(OllamaClient(self.stub.url, timeout=10).version(), "0.0.0-stub")

    def test_same_model(self):
        self.assertTrue(same_model("llama3", "llama3:latest"))
        self.assertFalse(same_model("qwen3:8b", "qwen3:4b"))


class NotRunningTests(unittest.TestCase):
    def test_clear_message_when_ollama_is_not_running(self):
        with self.assertRaises(OllamaError) as ctx:
            OllamaClient(free_port_url(), timeout=5).version()
        self.assertIn("does not answer", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
