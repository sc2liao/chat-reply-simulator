"""The local web page (P7) against the fake Ollama server: safety checks and a conversation."""
import contextlib
import http.client
import io
import json
import re
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
from chatsim import cli
from chatsim.runtime import resolve
from chatsim.store import Vault
from chatsim.webui import WebUI
from samples import ME, ME_LINES, OTHER, THEM_LINES, synthetic_line_pc
from stub_ollama import StubOllama


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


class WebUiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.vault = Vault(self.dir / "vault")
        self.stub = StubOllama().__enter__()
        self.addCleanup(self.stub.__exit__, None, None, None)
        export = self.dir / "synthetic.txt"
        export.write_text(synthetic_line_pc(), encoding="utf-8")
        self.assertEqual(run("import", export, "--me", ME, "--vault", self.vault.root)[0], 0)
        for key, value in (("ollama_url", self.stub.url), ("chat_model", "stub-chat:1b"),
                           ("embedding_model", "stub-embed:1b"), ("examples", "3")):
            self.assertEqual(run("settings", key, value, "--vault", self.vault.root)[0], 0)
        self.ui = WebUI(self.vault, resolve(self.vault))
        thread = threading.Thread(target=self.ui.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.ui.close)
        self.host = f"127.0.0.1:{self.ui.port}"

    def request(self, method, path, body=None, token=True, host=None, origin=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.ui.port, timeout=10)
        headers = {"Host": host or self.host, "Content-Type": "application/json"}
        if token:
            headers["X-Chatsim-Token"] = self.ui.token if token is True else token
        if origin:
            headers["Origin"] = origin
        data = raw if raw is not None else (json.dumps(body).encode("utf-8") if body is not None else None)
        conn.request(method, path, body=data, headers=headers)
        res = conn.getresponse()
        payload = res.read().decode("utf-8")
        conn.close()
        return res.status, dict(res.getheaders()), payload

    def post(self, path, body, **kw):
        status, _, payload = self.request("POST", path, body, **kw)
        return status, payload

    def items(self, payload):
        return [json.loads(line) for line in payload.splitlines() if line]

    def start(self, mode="them"):
        status, payload = self.post("/api/session", {"person": OTHER, "mode": mode})
        self.assertEqual(status, 200, payload)
        return json.loads(payload)

    def test_page_with_strict_headers_and_no_chat_content(self):
        status, headers, page = self.request("GET", "/", token=False)
        self.assertEqual(status, 200)
        csp = headers["Content-Security-Policy"]
        nonce = re.search(r"'nonce-([^']+)'", csp).group(1)
        self.assertIn(f'<script nonce="{nonce}">', page)
        self.assertNotIn("{{NONCE}}", page)
        self.assertIn("default-src 'none'", csp)
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        for text in ME_LINES + THEM_LINES + (ME, OTHER, self.ui.token):
            self.assertNotIn(text, page)
        self.assertNotIn("http://", page.replace("http://www.w3.org", ""))      # loads nothing from the internet

    def test_refuses_other_hosts_origins_and_missing_tokens(self):
        self.assertEqual(self.request("GET", "/", token=False, host="evil.example:80")[0], 403)
        self.assertEqual(self.request("GET", "/api/state", token=False)[0], 403)
        self.assertEqual(self.request("GET", "/api/state", token="wrong")[0], 403)
        self.assertEqual(self.post("/api/session", {"person": OTHER}, token=False)[0], 403)
        self.assertEqual(self.post("/api/session", {"person": OTHER}, origin="http://evil.example")[0], 403)
        self.assertEqual(self.post("/api/session", {"person": OTHER}, origin=f"http://{self.host}")[0], 200)
        self.assertEqual(self.post("/api/session", None, raw=b"x" * (70 * 1024))[0], 413)
        self.assertEqual(self.post("/api/session", None, raw=b"[1,2]")[0], 400)

    def test_state_lists_people(self):
        status, _, payload = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        state = json.loads(payload)
        self.assertEqual([p["id"] for p in state["persons"]], [OTHER])
        self.assertGreater(state["persons"][0]["messages"], 0)
        self.assertEqual((state["chat_model"], state["ollama"]["ok"]), ("stub-chat:1b", True))

    def test_a_conversation(self):
        s = self.start()
        self.assertIn("found by word overlap", " ".join(s["notes"]))
        status, payload = self.post("/api/send", {"session": s["session"], "text": "在嗎\n今天好累"})
        self.assertEqual(status, 200)
        items = self.items(payload)
        self.assertEqual([i["bubble"] for i in items if "bubble" in i], ["好啊～", "你呢？"])
        self.assertEqual((items[-1]["done"], items[-1]["role"]), (True, "them"))
        first = self.stub.chat_bodies()[-1]["messages"]
        self.assertEqual(first[-1], {"role": "user", "content": "在嗎\n今天好累"})     # two typed bubbles, one turn
        self.items(self.post("/api/regen", {"session": s["session"]})[1])
        self.assertEqual(self.stub.chat_bodies()[-1]["messages"][1:], first[1:])     # regen asks the same again
        temps = [b["options"]["temperature"] for b in self.stub.chat_bodies()[-2:]]
        self.assertAlmostEqual(temps[1], temps[0] + 0.2)                             # with a little more variety
        self.assertEqual(self.post("/api/clear", {"session": s["session"]})[0], 200)
        self.items(self.post("/api/send", {"session": s["session"], "text": "早"})[1])
        self.assertEqual(self.stub.chat_bodies()[-1]["messages"][1:], [{"role": "user", "content": "早"}])

    def test_suggest_my_reply_mode(self):
        s = self.start()
        status, payload = self.post("/api/mode", {"session": s["session"], "mode": "me"})
        self.assertEqual((status, json.loads(payload)["mode"]), (200, "me"))
        items = self.items(self.post("/api/send", {"session": s["session"], "text": "晚餐吃什麼？"})[1])
        self.assertEqual(items[-1]["role"], "me")
        self.assertIn("扮演「我」", self.stub.chat_bodies()[-1]["messages"][0]["content"])

    def test_errors_are_reported_in_the_stream(self):
        s = self.start()
        self.assertEqual(self.post("/api/send", {"session": "nope", "text": "x"})[0], 404)
        self.assertIn("error", self.items(self.post("/api/send", {"session": s["session"], "text": "  "})[1])[0])
        self.assertIn("Nothing to answer", self.items(self.post("/api/regen", {"session": s["session"]})[1])[0]["error"])
        self.stub.fail_chat = (500, "model requires more system memory")
        item = self.items(self.post("/api/send", {"session": s["session"], "text": "在嗎"})[1])[-1]
        self.assertIn("more system memory", item["error"])
        self.assertEqual(self.post("/api/session", {"person": "nobody"})[0], 404)

    def test_the_model_loads_when_a_conversation_opens(self):
        self.start()
        end = time.monotonic() + 10
        while not self.stub.warmup_bodies() and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual([b["model"] for b in self.stub.warmup_bodies()], ["stub-chat:1b"])   # setting preload (D38)

    def test_cli_prints_only_the_address(self):
        with mock.patch("chatsim.webui.WebUI.serve_forever", side_effect=KeyboardInterrupt):
            code, out, err = run("ui", "--no-browser", "--vault", self.vault.root)
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out, r"http://127\.0\.0\.1:\d+/#token=")
        for text in ME_LINES + THEM_LINES:
            self.assertNotIn(text, out)


if __name__ == "__main__":
    unittest.main()
