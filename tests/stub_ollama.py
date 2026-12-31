"""A tiny stand-in for the Ollama server, for tests (no real Ollama needed).

Implements GET /api/version, GET /api/tags, POST /api/show, POST /api/chat (streamed or not) and
POST /api/embed like Ollama does, records every request body, and can be told to fail.
"""
import hashlib
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _QuietServer(ThreadingHTTPServer):
    """Tests close connections on purpose (timeouts, broken answers): do not print those as errors."""

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


class StubOllama:
    def __init__(self, models=("stub-chat:1b", "stub-embed:1b"), embed_models=("stub-embed:1b",),
                 reply="好啊～\n你呢？", dim=16, port=0):
        self.models = list(models)
        self.embed_models = set(embed_models)
        self.reply = reply                 # str, or a function(request_body) -> str
        self.dim = dim
        self.requests = []                 # (path, body) in order
        self.fail_chat = None              # (status, error text) to fail /api/chat
        self.stall_after = None            # streamed /api/chat: go silent after this many pieces (timeout tests)
        self.stall_seconds = 0.6
        self.garble_after = None           # streamed /api/chat: send a line that is not JSON after this many pieces
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):     # keep test output quiet
                pass

            def _send(self, status, obj):
                data = json.dumps(obj).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                stub.requests.append((self.path, None))
                if self.path == "/api/version":
                    self._send(200, {"version": "0.0.0-stub"})
                elif self.path == "/api/tags":
                    self._send(200, {"models": [{"name": m} for m in stub.models]})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                stub.requests.append((self.path, body))
                model = body.get("model", "")
                if self.path in ("/api/chat", "/api/embed", "/api/show") and model not in stub.models:
                    return self._send(404, {"error": f"model '{model}' not found"})
                if self.path == "/api/show":
                    caps = ["embedding"] if model in stub.embed_models else ["completion", "thinking"]
                    return self._send(200, {"capabilities": caps})
                if self.path == "/api/embed":
                    if model not in stub.embed_models:
                        return self._send(501, {"error": "This server does not support embeddings."})
                    inputs = body["input"] if isinstance(body["input"], list) else [body["input"]]
                    return self._send(200, {"model": model, "embeddings": [stub.vector(t) for t in inputs]})
                if self.path == "/api/chat":
                    if stub.fail_chat:
                        return self._send(stub.fail_chat[0], {"error": stub.fail_chat[1]})
                    text = stub.reply(body) if callable(stub.reply) else stub.reply
                    stats = {"done": True, "done_reason": "stop", "prompt_eval_count": 42,
                             "prompt_eval_duration": 1_500_000_000, "eval_count": 7, "eval_duration": 700_000_000,
                             "load_duration": 100_000_000, "total_duration": 2_400_000_000}
                    if not body.get("stream", True):
                        return self._send(200, dict(stats, message={"role": "assistant", "content": text}))
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-ndjson")
                    self.end_headers()
                    for n, i in enumerate(range(0, len(text), 3)):  # small pieces, lines split across pieces
                        if n == stub.stall_after:
                            self.wfile.flush()
                            time.sleep(stub.stall_seconds)
                            return None
                        if n == stub.garble_after:
                            self.wfile.write(b"<html>502 Bad Gateway</html>\n")
                            return None
                        chunk = {"message": {"role": "assistant", "content": text[i:i + 3]}, "done": False}
                        self.wfile.write((json.dumps(chunk) + "\n").encode("utf-8"))
                    final = dict(stats, message={"role": "assistant", "content": ""})
                    self.wfile.write((json.dumps(final) + "\n").encode("utf-8"))
                    return None
                return self._send(404, {"error": "not found"})

        self.server = _QuietServer(("127.0.0.1", port), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)

    def vector(self, text):
        """Deterministic vector: character-pair counts hashed into `dim` buckets (similar texts -> similar vectors)."""
        vec = [0.0] * self.dim
        for i in range(max(len(text) - 1, 1)):
            h = int(hashlib.md5(text[i:i + 2].encode("utf-8")).hexdigest(), 16)
            vec[h % self.dim] += 1.0
        return vec

    def chat_bodies(self):
        return [b for p, b in self.requests if p == "/api/chat"]

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def free_port_url():
    """An address where nothing listens (for "Ollama is not running" tests)."""
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    return f"http://127.0.0.1:{port}"
