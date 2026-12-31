"""Local web page for chatting with saved people (P7, decision D27): `chatsim ui`.

Python's own http.server: no extra package, the same on every PC. The page is one file (ui/index.html) and
loads nothing from the internet. Safety:
* it listens on 127.0.0.1 only, so other computers cannot connect;
* every API call must carry a random token that exists only in the address opened at start (after "#", a
  part the browser never sends anywhere), so other web pages open in the same browser cannot use the API;
* a request with another Host (DNS rebinding) or a foreign Origin is refused, bodies are limited in size,
  and the page runs under a strict Content-Security-Policy;
* conversations live in memory and are gone when the program stops; nothing is sent to anyone (rule 3).
The page shows chat text by design (the owner is reading it). The console shows only the address.
"""
from __future__ import annotations

import hmac
import json
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .dataset import MemberError, load_person
from .index import FILE_NAME as INDEX_FILE
from .index import EmbeddingIndex
from .llm import OllamaError
from .prompts import ROLES, labels
from .runtime import Runtime, SetupError, make_simulator
from .simulate import Conversation
from .store import StoreError, Vault

PAGE = Path(__file__).resolve().parent / "ui" / "index.html"
MAX_BODY = 64 * 1024
MAX_DISCARD = 1024 * 1024        # a refused request up to this size is read to its end before the answer (see _discard)
MAX_TEXT = 4000
MAX_SESSIONS = 20
_QUIET_ERRORS = (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)


class _Session:
    def __init__(self, pid: str, conv: Conversation, notes: List[str]):
        self.pid = pid
        self.conv = conv
        self.notes = notes
        self.lock = threading.Lock()


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], _QUIET_ERRORS):       # a closed browser tab is not an error
            super().handle_error(request, client_address)


class WebUI:
    def __init__(self, vault: Vault, rt: Runtime, retrieval: str = "auto", port: int = 0):
        self.vault = vault
        self.rt = rt
        self.retrieval = retrieval
        self.token = secrets.token_urlsafe(24)
        self.nonce = secrets.token_urlsafe(16)
        self.sessions: Dict[str, _Session] = {}
        self.lock = threading.Lock()
        self.page = PAGE.read_text(encoding="utf-8").replace("{{NONCE}}", self.nonce).encode("utf-8")
        self.server = _Server(("127.0.0.1", port), self._handler())
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/#token={self.token}"

    def hosts(self) -> Tuple[str, str]:
        return f"127.0.0.1:{self.port}", f"localhost:{self.port}"

    def serve_forever(self) -> None:
        self.server.serve_forever(poll_interval=0.2)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    # ------------------------------------------------------------ API (return status, JSON object)
    def state(self) -> Dict[str, Any]:
        persons = []
        for meta in self.vault.list_persons():
            pid = meta.get("id", "")
            info = EmbeddingIndex(self.vault.person_dir(pid) / INDEX_FILE).info()
            group = meta.get("kind") == "group"
            persons.append({"id": pid, "name": meta.get("display_name") or pid,
                            "messages": (meta.get("counts") or {}).get("total", 0),
                            "first": (meta.get("first_ts") or "")[:10], "last": (meta.get("last_ts") or "")[:10],
                            "index": bool(info), "group": group,
                            "members": [n for n in meta.get("participants", []) if n != meta.get("me_name")] if group else []})
        try:
            ollama: Dict[str, Any] = {"ok": True, "version": self.rt.client.version()}
        except OllamaError as exc:
            ollama = {"ok": False, "error": str(exc)}
        return {"persons": persons, "chat_model": self.rt.chat_model, "tier": self.rt.tier.get("name"),
                "gpu": bool(self.rt.hardware.get("gpus")), "ollama": ollama}

    def new_session(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        mode = body.get("mode", "them")
        if mode not in ROLES:
            return 400, {"error": "mode must be 'them' or 'me'"}
        try:
            person = load_person(self.vault, str(body.get("person", "")))
            if person.is_group:                 # the member to simulate (name or number); default: who wrote most
                person = person.choose(str(body.get("member") or "") or person.most_active_member())
            notes: List[str] = []
            sim = make_simulator(self.vault, person, self.rt, self.retrieval, notes=notes)
            sim.picker(mode)                    # build it now, so the page can say which search is used
        except (StoreError, SetupError, MemberError) as exc:
            return 404 if isinstance(exc, StoreError) else 400, {"error": str(exc)}
        sim.start_warm_up(mode)                 # load the model while the owner types (setting preload, D38)
        sid = secrets.token_urlsafe(12)
        with self.lock:
            while len(self.sessions) >= MAX_SESSIONS:
                self.sessions.pop(next(iter(self.sessions)))
            self.sessions[sid] = _Session(person.pid, Conversation(sim, mode), notes)
        title = person.meta.get("display_name") or person.pid
        group = {"group": title, "member": person.member_number(person.member)} if person.is_group else {}
        return 200, {"session": sid, "person": person.pid, "name": person.member if person.is_group else title,
                     "mode": mode, "notes": notes, "labels": labels(person.language()),
                     "refresh": sim.refresh, "examples": sim.examples, **group}

    def session(self, body: Dict[str, Any]) -> Optional[_Session]:
        with self.lock:
            return self.sessions.get(str(body.get("session", "")))

    def set_mode(self, s: _Session, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        mode = body.get("mode")
        if mode not in ROLES:
            return 400, {"error": "mode must be 'them' or 'me'"}
        with s.lock:
            s.conv.switch_mode(mode)
            try:
                s.conv.sim.picker(mode)
            except SetupError as exc:
                return 400, {"error": str(exc)}
        return 200, {"mode": mode, "notes": s.notes}

    def clear(self, s: _Session) -> Tuple[int, Dict[str, Any]]:
        with s.lock:
            s.conv.clear()
        return 200, {"ok": True}

    def reply(self, s: _Session, body: Dict[str, Any], regen: bool, emit: Callable[[Dict[str, Any]], None]) -> None:
        """Stream one simulated reply as NDJSON objects: {"bubble"} ..., then {"done"} or {"error"}."""
        with s.lock:
            conv = s.conv
            if regen:
                if not conv.drop_last_reply():
                    return emit({"error": "Nothing to answer yet."})
            else:
                text = body.get("text")
                if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
                    return emit({"error": f"Type a message (at most {MAX_TEXT} characters)."})
                conv.add_typed(text.split("\n"))
            try:
                bubbles, result = conv.reply(on_bubble=lambda b: emit({"bubble": b}), regen=regen)
            except OllamaError as exc:
                return emit({"error": str(exc)})
            emit({"done": True, "role": conv.mode, "count": len(bubbles), "timing": result.timing()})

    # ------------------------------------------------------------ HTTP
    def _handler(self):
        ui = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "chatsim"
            sys_version = ""

            def log_message(self, *args):          # no request log: keep the console clean
                pass

            def _host_ok(self) -> bool:
                return self.headers.get("Host", "") in ui.hosts()

            def _origin_ok(self) -> bool:
                origin = self.headers.get("Origin")
                return origin is None or origin in tuple("http://" + h for h in ui.hosts())

            def _token_ok(self) -> bool:
                return hmac.compare_digest(self.headers.get("X-Chatsim-Token", "").encode(), ui.token.encode())

            def _start(self, status: int, ctype: str, length: Optional[int] = None, csp: bool = False) -> None:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                if csp:
                    self.send_header("Content-Security-Policy",
                                     f"default-src 'none'; script-src 'nonce-{ui.nonce}'; style-src 'unsafe-inline'; "
                                     "connect-src 'self'; img-src data:; base-uri 'none'; form-action 'none'; "
                                     "frame-ancestors 'none'")
                if length is not None:
                    self.send_header("Content-Length", str(length))
                self.end_headers()

            def _json(self, status: int, obj: Dict[str, Any]) -> None:
                data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self._start(status, "application/json; charset=utf-8", len(data))
                self.wfile.write(data)

            def _discard(self, length: int) -> None:
                # Read a refused body before answering: when a connection is closed with data still unread,
                # Windows resets it, and the client may get "connection aborted" instead of the answer.
                left = length if 0 < length <= MAX_DISCARD else 0
                while left > 0:
                    chunk = self.rfile.read(min(left, 65536))
                    if not chunk:
                        break
                    left -= len(chunk)

            def do_GET(self):
                if not self._host_ok():
                    return self._json(403, {"error": "forbidden"})
                if self.path in ("/", "/index.html"):
                    self._start(200, "text/html; charset=utf-8", len(ui.page), csp=True)
                    self.wfile.write(ui.page)
                    return None
                if self.path == "/api/state":
                    if not self._token_ok():
                        return self._json(403, {"error": "Open the address that `chatsim ui` printed."})
                    return self._json(200, ui.state())
                return self._json(404, {"error": "not found"})

            def do_POST(self):
                if not (self._host_ok() and self._origin_ok() and self._token_ok()):
                    return self._json(403, {"error": "Open the address that `chatsim ui` printed."})
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = -1
                if length < 0 or length > MAX_BODY:
                    self._discard(length)          # only after the checks above: foreign requests are not read
                    return self._json(413, {"error": "request too large"})
                try:
                    body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
                    if not isinstance(body, dict):
                        raise ValueError
                except ValueError:
                    return self._json(400, {"error": "bad request"})
                if self.path == "/api/session":
                    return self._json(*ui.new_session(body))
                s = ui.session(body)
                if s is None:
                    return self._json(404, {"error": "This conversation has ended. Choose the person again."})
                if self.path == "/api/mode":
                    return self._json(*ui.set_mode(s, body))
                if self.path == "/api/clear":
                    return self._json(*ui.clear(s))
                if self.path in ("/api/send", "/api/regen"):
                    self._start(200, "application/x-ndjson; charset=utf-8")

                    def emit(obj):
                        self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
                        self.wfile.flush()
                    try:
                        ui.reply(s, body, self.path == "/api/regen", emit)
                    except _QUIET_ERRORS:
                        pass                       # the tab was closed while a reply was coming
                    return None
                return self._json(404, {"error": "not found"})

        return Handler
