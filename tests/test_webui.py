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
from chatsim.app import Core
from chatsim import webui
from chatsim.settings import load_overrides
from chatsim.store import Vault, slugify
from chatsim.webui import WebUI
from samples import ME, ME_LINES, OTHER, SAMPLE_WHATSAPP_AMBIGUOUS, THEM_LINES, synthetic_line_pc
from stub_ollama import StubOllama

HARDWARE = {"os": "Windows", "ram_gb": 15.7, "gpus": [], "max_vram_gb": 0.0}       # tier m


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
        self.ui = WebUI(Core(self.vault, hardware=HARDWARE))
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

    def upload(self, raw):
        status, payload = self.post("/api/import/upload", None, raw=raw)
        return status, json.loads(payload)

    def stream(self, path, body):
        status, payload = self.post(path, body)
        self.assertEqual(status, 200, payload)
        return self.items(payload)

    def test_import_from_the_page(self):
        other = synthetic_line_pc(seed=99).encode("utf-8")        # another invented chat, same names
        status, s = self.upload(other)
        self.assertEqual(status, 200, s)
        self.assertEqual((s["format"], s["format_name"], s["messages"] > 0), ("line_pc", "LINE (PC)", True))
        self.assertEqual(sorted(n for n, _ in s["participants"]), sorted([ME, OTHER]))
        self.assertEqual((s["me"], s["ids"][ME], s["group"]), (ME, slugify(OTHER), False))   # ME is a saved "me"
        status, payload = self.post("/api/import/save", {"upload": s["upload"], "me": ME, "person": slugify(OTHER)})
        r = json.loads(payload)
        self.assertEqual(status, 200, r)
        self.assertIn("different chat", r["another"])                        # D20: not merged without asking
        status, payload = self.post("/api/import/save", {"upload": s["upload"], "me": ME, "person": "hua-2"})
        r = json.loads(payload)
        self.assertEqual((status, r["person"], r["new"], r["added"] > 0), (200, "hua-2", True, True), r)
        self.assertEqual(self.post("/api/import/read", {"upload": s["upload"]})[0], 404)   # dropped once saved
        labels = {p["id"]: p["label"] for p in json.loads(self.request("GET", "/api/state")[2])["persons"]}
        self.assertEqual(labels, {slugify(OTHER): OTHER, "hua-2": f"{OTHER} (hua-2)"})   # same name: the id tells them apart
        status, s = self.upload((self.dir / "synthetic.txt").read_bytes())    # the file imported in setUp
        r = json.loads(self.post("/api/import/save", {"upload": s["upload"], "me": ME})[1])
        self.assertEqual((r["new"], r["added"], r["already_imported"]), (False, 0, True))
        meta = self.vault.load_meta(slugify(OTHER))
        self.assertEqual(meta["redaction_profile"], self.vault.load_meta("hua-2")["redaction_profile"])

    def test_import_asks_for_the_date_order_and_full_names(self):
        status, s = self.upload(SAMPLE_WHATSAPP_AMBIGUOUS.encode("utf-8"))
        self.assertEqual((status, s["format"], s["uncertain_date_order"]), (200, "whatsapp_txt", True))
        status, payload = self.post("/api/import/save", {"upload": s["upload"], "me": ME, "person": "wa"})
        self.assertEqual(status, 400)
        self.assertIn("--date-order", json.loads(payload)["error"])
        status, payload = self.post("/api/import/read", {"upload": s["upload"], "date_order": "mdy"})
        r = json.loads(payload)
        self.assertEqual((status, r["uncertain_date_order"], r["date_order"]), (200, False, "mdy"))
        r = json.loads(self.post("/api/import/save", {"upload": s["upload"], "me": ME, "person": "wa",
                                                     "date_order": "mdy"})[1])
        self.assertEqual((r["person"], r["new"]), ("wa", True), r)
        self.assertEqual(self.vault.load_meta("wa")["imports"][-1]["date_order"], "mdy")

    def test_import_refusals(self):
        status, r = self.upload(b"PK\x03\x04" + b"x" * 100)
        self.assertEqual(status, 400)
        self.assertIn("zip", r["error"])
        self.assertEqual(self.upload(b"")[0], 400)
        status, r = self.upload("just some text\nnothing more\n".encode("utf-8"))
        self.assertEqual(status, 200)
        self.assertTrue(r["error"])                                           # read, but not a chat export
        with mock.patch.object(webui, "MAX_UPLOAD", 1000):
            status, r = self.upload(b"x" * 2000)
        self.assertEqual(status, 413)
        self.assertIn("larger than", r["error"])
        self.assertEqual(self.post("/api/session", None, raw=b"x" * 2000)[0], 400)    # not JSON
        self.assertEqual(self.post("/api/session", None, raw=b"x" * (70 * 1024))[0], 413)   # JSON calls stay small
        self.assertEqual(self.post("/api/import/upload", None, raw=b"abc", token=False)[0], 403)
        status, s = self.upload(synthetic_line_pc(seed=5).encode("utf-8"))
        self.assertEqual(json.loads(self.post("/api/import/save", {"upload": s["upload"], "me": "nobody"})[1])["error"]
                         .count("not one of the participants"), 1)
        for _ in range(webui.MAX_UPLOADS):                                     # only a few files stay in memory
            self.upload(synthetic_line_pc(seed=6).encode("utf-8"))
        self.assertEqual(self.post("/api/import/read", {"upload": s["upload"]})[0], 404)

    def test_index_ask_statistics_note_and_remove(self):
        pid = slugify(OTHER)
        items = self.stream("/api/index", {"person": pid})
        self.assertTrue(any("progress" in i for i in items))
        self.assertGreater(items[-1]["items"], 0)
        [p] = json.loads(self.request("GET", "/api/state")[2])["persons"]
        self.assertEqual(p["index"], "ready")
        s = self.start()
        self.assertIn("embedding search", " ".join(s["notes"]))
        items = self.stream("/api/ask", {"person": pid, "question": "晚餐吃什麼？"})
        self.assertEqual("".join(i["text"] for i in items if "text" in i), "好啊～\n你呢？")
        done = items[-1]
        self.assertEqual((done["answer"], done["model"]), ("好啊～\n你呢？", "stub-chat:1b"))
        self.assertTrue(done["parts"])
        self.assertIn("error", self.stream("/api/ask", {"person": pid, "question": " "})[0])
        status, payload = self.post("/api/stats", {"person": pid})
        self.assertEqual(status, 200)
        self.assertIn("busiest hours", json.loads(payload)["text"])
        self.assertEqual(self.post("/api/stats", {"person": "nobody"})[0], 404)
        note = "invented note: a classmate from school"
        r = json.loads(self.post("/api/note", {"person": pid, "text": note})[1])
        self.assertEqual(r["note"], note)
        self.assertEqual(json.loads(self.post("/api/note", {"person": pid})[1])["note"], note)
        self.assertEqual(self.post("/api/note", {"person": pid, "text": "x" * 600})[0], 400)
        self.items(self.post("/api/send", {"session": s["session"], "text": "在嗎"})[1])
        contents = [m["content"] for m in self.stub.chat_bodies()[-1]["messages"]]
        self.assertTrue(any(note in c for c in contents))                     # the open conversation got it
        self.assertEqual(self.post("/api/remove", {"person": pid})[0], 400)    # needs the page's confirmation
        self.assertEqual(self.post("/api/remove", {"person": pid, "confirm": pid})[0], 200)
        self.assertEqual(self.post("/api/send", {"session": s["session"], "text": "x"})[0], 404)
        self.assertEqual(json.loads(self.request("GET", "/api/state")[2])["persons"], [])
        self.assertEqual(self.post("/api/remove", {"person": pid, "confirm": pid})[0], 404)

    def test_index_needs_the_embedding_model(self):
        self.stub.models.remove("stub-embed:1b")
        item = self.stream("/api/index", {"person": slugify(OTHER)})[-1]
        self.assertEqual(item["missing"], "stub-embed:1b")
        self.assertIn("ollama pull stub-embed:1b", item["error"])

    def test_one_job_at_a_time(self):
        status, s = self.upload(synthetic_line_pc(seed=99).encode("utf-8"))
        with self.ui.job:                                                      # e.g. an index build is running
            status, payload = self.post("/api/import/save", {"upload": s["upload"], "me": ME, "person": "x"})
            self.assertEqual(status, 409)
            self.assertIn("busy", json.loads(payload)["error"])
            self.assertIn("busy", self.stream("/api/index", {"person": slugify(OTHER)})[0]["error"])
            self.assertEqual(self.post("/api/remove", {"person": slugify(OTHER), "confirm": slugify(OTHER)})[0], 409)
        self.assertEqual(self.post("/api/import/save", {"upload": s["upload"], "me": ME, "person": "x"})[0], 200)

    def test_settings_from_the_page(self):
        status, _, payload = self.request("GET", "/api/settings")
        cfg = json.loads(payload)
        self.assertEqual(status, 200)
        keys = [r["key"] for r in cfg["rows"]]
        self.assertEqual(sorted(k for _, ks in cfg["groups"] for k in ks), sorted(keys))
        self.assertIn("stub-chat:1b", cfg["lists"]["chat_model"])
        self.assertIn("stub-embed:1b", cfg["lists"]["embedding_model"])
        self.assertEqual(self.request("GET", "/api/settings", token=False)[0], 403)
        s = self.start()
        self.items(self.post("/api/send", {"session": s["session"], "text": "在嗎"})[1])
        status, payload = self.post("/api/settings", {"changes": {"temperature": "0.5", "examples": "2"}})
        self.assertEqual(status, 200, payload)
        self.assertEqual(sorted(json.loads(payload)["saved"]), ["examples", "temperature"])
        status, payload = self.post("/api/reload", {"session": s["session"]})
        r = json.loads(payload)
        self.assertEqual((status, r["examples"]), (200, 2), r)
        self.items(self.post("/api/send", {"session": s["session"], "text": "早"})[1])
        body = self.stub.chat_bodies()[-1]
        self.assertEqual(body["options"]["temperature"], 0.5)
        self.assertIn({"role": "user", "content": "在嗎"}, body["messages"])     # the conversation was kept
        for bad in ({"temperature": "9"}, {"tier": "nonexistent"}, {"ollama_url": "http://192.0.2.1:11434"}):
            status, payload = self.post("/api/settings", {"changes": bad})
            self.assertEqual(status, 400, (bad, payload))
        self.assertEqual(load_overrides(self.vault.root).get("temperature"), 0.5)
        self.assertNotIn("tier", load_overrides(self.vault.root))
        self.assertEqual(self.post("/api/settings", {"changes": {"temperature": 1}})[0], 400)  # values are text

    def test_unexpected_errors_go_to_the_page_not_the_console(self):
        err = io.StringIO()
        with mock.patch("chatsim.app.Core.stats_text", side_effect=KeyError("boom")), contextlib.redirect_stderr(err):
            status, payload = self.post("/api/stats", {"person": slugify(OTHER)})
        self.assertEqual(status, 500)
        self.assertIn("Something went wrong (KeyError)", json.loads(payload)["error"])
        self.assertEqual(err.getvalue(), "")

    def test_cli_prints_only_the_address(self):
        with mock.patch("chatsim.webui.WebUI.serve_forever", side_effect=KeyboardInterrupt):
            code, out, err = run("ui", "--no-browser", "--vault", self.vault.root)
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out, r"http://127\.0\.0\.1:\d+/#token=")
        for text in ME_LINES + THEM_LINES:
            self.assertNotIn(text, out)


if __name__ == "__main__":
    unittest.main()
