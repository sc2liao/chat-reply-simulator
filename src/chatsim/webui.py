"""Local web page for saved people (P7, decision D27): `chatsim ui`.

Python's own http.server: no extra package, the same on every PC. The page is one file (ui/index.html) and
loads nothing from the internet. It does what the desktop window does, through the same code (app.Core, D32):
chat, import an export, build the example index, ask about a chat, statistics, the note, settings, remove a person.
Safety:
* it listens on 127.0.0.1 only, so other computers cannot connect;
* every API call must carry a random token that exists only in the address opened at start (after "#", a
  part the browser never sends anywhere), so other web pages open in the same browser cannot use the API;
* a request with another Host (DNS rebinding) or a foreign Origin is refused, bodies are limited in size (an
  export file may be bigger than the other requests, and it is read only after those checks), and the page runs
  under a strict Content-Security-Policy;
* conversations and export files sent by the page live in memory and are gone when the program stops; an import
  saves what `chatsim import` saves (the redacted messages, never the file). Nothing is sent to anyone (rule 3).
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

from .app import SETTING_CHOICES, SETTING_GROUPS, Core, MissingModelError
from .dataset import MemberError, Person, load_person
from .importers import ImporterError
from .importing import FORMAT_NAMES, Sniff
from .llm import OllamaError
from .prompts import ROLES, labels
from .runtime import Runtime, SetupError
from .settings import SettingsError
from .simulate import Conversation
from .store import NOTE_MAX, StoreError, slugify

PAGE = Path(__file__).resolve().parent / "ui" / "index.html"
MAX_BODY = 64 * 1024
MAX_UPLOAD = 200 * 1024 * 1024    # an export file; the page checks the size before it sends one
MAX_UPLOADS = 2                   # export files kept in memory between reading and saving them
MAX_DISCARD = 1024 * 1024         # a refused request up to this size is read to its end before the answer (see _discard)
MAX_TEXT = 4000
MAX_SESSIONS = 20
BUSY = ("The page is busy with an import, an index build or a removal. Try again when it has finished.")
GONE = "The file is no longer in memory. Choose it again."
TOO_BIG = (f"The file is larger than {MAX_UPLOAD // (1024 * 1024)} MB; a chat export is usually much smaller. "
           "Is it the right file? (`chatsim import FILE` reads any size.)")
_QUIET_ERRORS = (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)
Emit = Callable[[Dict[str, Any]], None]
Reply = Tuple[int, Dict[str, Any]]


class _Session:
    def __init__(self, person: Person, conv: Conversation, notes: List[str]):
        self.person = person
        self.pid = person.pid
        self.conv = conv
        self.notes = notes
        self.lock = threading.Lock()


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], _QUIET_ERRORS):       # a closed browser tab is not an error
            super().handle_error(request, client_address)


def _unexpected(exc: BaseException) -> str:
    return f"Something went wrong ({type(exc).__name__}): {exc}"


class WebUI:
    def __init__(self, core: Core, port: int = 0):
        self.core = core
        self.vault = core.vault
        self.token = secrets.token_urlsafe(24)
        self.nonce = secrets.token_urlsafe(16)
        self.sessions: Dict[str, _Session] = {}
        self.uploads: Dict[str, bytes] = {}         # export files sent by the page, until saved (MAX_UPLOADS)
        self.lock = threading.Lock()                # guards sessions and uploads
        self.job = threading.Lock()                 # one import, index build or removal at a time
        self.index_stop = threading.Event()         # set by Pause: the running index build stops after its batch (D45)
        self.settings_lock = threading.Lock()
        self.page = PAGE.read_text(encoding="utf-8").replace("{{NONCE}}", self.nonce).encode("utf-8")
        self.server = _Server(("127.0.0.1", port), self._handler())
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/#token={self.token}"

    @property
    def rt(self) -> Runtime:
        return self.core.rt                         # replaced when the settings change

    def hosts(self) -> Tuple[str, str]:
        return f"127.0.0.1:{self.port}", f"localhost:{self.port}"

    def serve_forever(self) -> None:
        self.server.serve_forever(poll_interval=0.2)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    # ------------------------------------------------------------ people and status
    def state(self) -> Dict[str, Any]:
        rt = self.rt
        try:
            ollama: Dict[str, Any] = {"ok": True, "version": rt.client.version()}
        except OllamaError as exc:
            ollama = {"ok": False, "error": str(exc)}
        return {"persons": self.core.persons(), "chat_model": rt.chat_model, "embedding_model": rt.embedding_model,
                "tier": rt.tier.get("name"), "gpu": bool(rt.hardware.get("gpus")), "ollama": ollama,
                "max_upload": MAX_UPLOAD, "note_max": NOTE_MAX,
                "resume_index": str(rt.settings.get("resume_index") or "ask")}

    # ------------------------------------------------------------ conversations
    def new_session(self, body: Dict[str, Any]) -> Reply:
        mode = body.get("mode", "them")
        if mode not in ROLES:
            return 400, {"error": "mode must be 'them' or 'me'"}
        try:                                    # in a group: the member to simulate (name or number); default: who wrote most
            conv, notes, person = self.core.open_conversation(str(body.get("person", "")), mode,
                                                              str(body.get("member") or "") or None)
        except (StoreError, SetupError, MemberError) as exc:
            return 404 if isinstance(exc, StoreError) else 400, {"error": str(exc)}
        conv.sim.start_warm_up(mode)            # load the model while the owner types (setting preload, D38)
        sid = secrets.token_urlsafe(12)
        s = _Session(person, conv, notes)
        with self.lock:
            while len(self.sessions) >= MAX_SESSIONS:
                self.sessions.pop(next(iter(self.sessions)))
            self.sessions[sid] = s
        return 200, self._describe(sid, s)

    def _describe(self, sid: str, s: _Session) -> Dict[str, Any]:
        person, sim = s.person, s.conv.sim
        title = person.meta.get("display_name") or person.pid
        group = {"group": title, "member": person.member_number(person.member)} if person.is_group else {}
        return {"session": sid, "person": person.pid, "name": person.member if person.is_group else title,
                "mode": s.conv.mode, "notes": s.notes, "labels": labels(person.language()),
                "refresh": sim.refresh, "examples": sim.examples, "model": sim.model, **group}

    def session(self, body: Dict[str, Any]) -> Optional[_Session]:
        with self.lock:
            return self.sessions.get(str(body.get("session", "")))

    def reload(self, sid: str, s: _Session) -> Reply:
        """The open conversation with the current settings, messages and index (after a change); what was said stays."""
        with s.lock:
            try:
                person = load_person(self.vault, s.pid)
                if person.is_group:
                    person = person.choose(s.person.member)
                conv, notes = self.core.rebuild_conversation(s.conv, person)
            except (StoreError, SetupError, MemberError) as exc:
                return 400, {"error": str(exc)}
            s.person, s.conv, s.notes = person, conv, notes
        conv.sim.start_warm_up(conv.mode)       # e.g. another chat model was saved as the default
        return 200, self._describe(sid, s)

    def set_mode(self, s: _Session, body: Dict[str, Any]) -> Reply:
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

    def clear(self, s: _Session) -> Reply:
        with s.lock:
            s.conv.clear()
        return 200, {"ok": True}

    def reply(self, s: _Session, body: Dict[str, Any], regen: bool, emit: Emit) -> None:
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

    # ------------------------------------------------------------ import (the same steps as the window's)
    def upload(self, raw: bytes) -> Reply:
        """An export file sent by the page: kept in memory until it is saved, then read like `chatsim sniff`."""
        if not raw:
            return 400, {"error": "The file is empty."}
        uid = secrets.token_urlsafe(12)
        with self.lock:
            while len(self.uploads) >= MAX_UPLOADS:
                self.uploads.pop(next(iter(self.uploads)))
            self.uploads[uid] = raw
        status, out = self.read_upload({"upload": uid})
        return status, dict(out, upload=uid)

    def _upload_of(self, body: Dict[str, Any]) -> Optional[bytes]:
        with self.lock:
            return self.uploads.get(str(body.get("upload", "")))

    @staticmethod
    def _names(body: Dict[str, Any]) -> Optional[List[str]]:
        """Both full names, typed by the owner when a name may be cut at a space (D16)."""
        names = body.get("names")
        if isinstance(names, list) and len(names) == 2 and all(isinstance(n, str) and n.strip() for n in names):
            return [n.strip() for n in names]
        return None

    @staticmethod
    def _order(body: Dict[str, Any]) -> Optional[str]:
        order = body.get("date_order")
        return order if order in ("dmy", "mdy") else None

    def read_upload(self, body: Dict[str, Any]) -> Reply:
        raw = self._upload_of(body)
        if raw is None:
            return 404, {"error": GONE}
        try:
            s = self.core.sniff(raw, names=self._names(body), date_order=self._order(body))
        except ImporterError as exc:
            return 400, {"error": str(exc)}
        return 200, self._sniffed(s)

    def _sniffed(self, s: Sniff) -> Dict[str, Any]:
        """What the file holds (counts and names), and the choices the window would make for the owner."""
        names = list(s.participants)
        known = {p.get("me_name") for p in self.vault.list_persons()}
        ids: Dict[str, str] = {}                 # chat of two: the person id for each choice of "me"
        if len(names) == 2:
            for me in names:
                ids[me] = _slug(next(n for n in names if n != me))
        title = (s.partner or "").strip()        # a group's name in the file's header (LINE phone)
        return {"format": s.format, "format_name": FORMAT_NAMES.get(s.format, s.format), "error": s.error,
                "messages": s.messages, "participants": [[n, c] for n, c in s.participants.items()],
                "uncertain_names": s.uncertain_names, "uncertain_date_order": s.uncertain_date_order,
                "date_order": s.date_order, "warnings": s.warnings, "group": s.looks_like_group,
                "me": next((n for n in names if n in known), s.suggested_me or ""),
                "ids": ids, "group_id": _slug(title) if title else ""}

    def save_upload(self, body: Dict[str, Any]) -> Reply:
        uid = str(body.get("upload", ""))
        raw = self._upload_of(body)
        if raw is None:
            return 404, {"error": GONE}
        me = body.get("me")
        if not isinstance(me, str) or not me.strip():
            return 400, {"error": "Choose which name is you."}
        if not self.job.acquire(blocking=False):
            return 409, {"error": BUSY}
        try:
            plan = self.core.prepare_import(raw, me, person=str(body.get("person") or "").strip() or None,
                                            names=self._names(body), redact="off" if body.get("mask") is False else "standard",
                                            group=body.get("group") is True, date_order=self._order(body))
            if plan.another_chat and body.get("merge") is not True:
                return 200, {"another": plan.another_chat_text(), "person": plan.pid}
            res = self.core.save_import(plan)
        except (ImporterError, StoreError) as exc:
            return 400, {"error": str(exc)}
        finally:
            self.job.release()
        with self.lock:
            self.uploads.pop(uid, None)
        return 200, {"person": plan.pid, "name": plan.display_name or plan.pid, "new": not plan.plan["exists"],
                     "added": res["added"], "duplicates": res["duplicates"], "total": res["total"],
                     "already_imported": bool(res["already_imported"])}

    # ------------------------------------------------------------ one person: index, ask, numbers, note, remove
    def build_index(self, body: Dict[str, Any], emit: Emit) -> None:
        """Stream {"progress": [done, total]} ..., then {"done"} or {"error"}. Pause (/api/index/pause) or a closed
        page stops the build; what was embedded stays saved and the next build goes on from there (D39, D45)."""
        if not self.job.acquire(blocking=False):
            return emit({"error": BUSY})
        self.index_stop.clear()
        try:
            res = self.core.build_index(str(body.get("person", "")), rebuild=body.get("rebuild") is True,
                                        on_progress=lambda done, total: emit({"progress": [done, total]}),
                                        stop=self.index_stop.is_set)
        except MissingModelError as exc:
            return emit({"error": f"{exc} Download it once (about {self.core.tiers.get('embedding_download_gb', '?')} GB) "
                                  f"with `ollama pull {exc.tag}` in a terminal or in the desktop window (Models…), "
                                  "then build the index again.", "missing": exc.tag})
        except (OllamaError, StoreError, SetupError) as exc:
            return emit({"error": str(exc)})
        finally:
            self.job.release()
        emit({"done": True, "items": res["items"], "added": res["added"], "stopped": bool(res["stopped"]),
              "unfinished": res["unfinished"]})

    def pause_index(self, body: Dict[str, Any]) -> Reply:
        """Pause the running index build after its current batch (D45)."""
        running = self.job.locked()
        if running:
            self.index_stop.set()
        return 200, {"pausing": running}

    def ask(self, body: Dict[str, Any], emit: Emit) -> None:
        """Stream the answer to a question about a chat (D42): {"text"} pieces, then {"done"} with the parts."""
        question = body.get("question")
        if not isinstance(question, str) or not question.strip() or len(question) > MAX_TEXT:
            return emit({"error": f"Type a question (at most {MAX_TEXT} characters)."})
        model = self.rt.chat_model
        try:
            answer = self.core.ask(str(body.get("person", "")), question.strip(), on_text=lambda t: emit({"text": t}))
        except (OllamaError, StoreError, SetupError) as exc:
            return emit({"error": str(exc)})
        emit({"done": True, "answer": answer.text, "parts": answer.texts, "note": answer.note,
              "model": model if answer.result is not None else ""})

    def stats(self, body: Dict[str, Any]) -> Reply:
        try:
            return 200, {"text": self.core.stats_text(str(body.get("person", "")))}
        except StoreError as exc:
            return 404, {"error": str(exc)}

    def note(self, body: Dict[str, Any]) -> Reply:
        """The owner's note about a chat (D40): read it, or save it with "text" ('' removes it)."""
        pid = str(body.get("person", ""))
        try:
            if "text" not in body:
                return 200, {"note": self.core.note(pid), "max": NOTE_MAX}
            text = body.get("text")
            if not isinstance(text, str):
                return 400, {"error": "bad request"}
            note = self.core.set_note(pid, text)
        except StoreError as exc:
            return 400, {"error": str(exc)}
        with self.lock:
            open_ = [s for s in self.sessions.values() if s.pid == pid]
        for s in open_:
            s.person.meta["note"] = note        # the next reply of an open conversation carries it
        return 200, {"note": note, "max": NOTE_MAX}

    def remove(self, body: Dict[str, Any]) -> Reply:
        pid = str(body.get("person", ""))
        if not pid or body.get("confirm") != pid:
            return 400, {"error": "Removing a person needs the page's confirmation."}
        if not self.job.acquire(blocking=False):
            return 409, {"error": BUSY}
        try:
            with self.lock:
                for sid in [k for k, s in self.sessions.items() if s.pid == pid]:
                    del self.sessions[sid]
            self.core.remove_person(pid)
        except StoreError as exc:
            return 404, {"error": str(exc)}
        except OSError as exc:
            return 500, {"error": f"Some files could not be deleted ({exc}). Close other programs that use the data "
                                  "folder (for example the chatsim window), then try again."}
        finally:
            self.job.release()
        return 200, {"removed": pid}

    # ------------------------------------------------------------ settings
    def settings(self) -> Dict[str, Any]:
        rows = self.core.settings_rows()
        try:
            models = self.core.models()
        except OllamaError:
            models = []                          # Ollama is not running: the model fields are typed by hand
        keys = [r["key"] for r in rows]
        groups = [[title, [k for k in ks if k in keys]] for title, ks in SETTING_GROUPS]
        groups[-1][1].extend(k for k in keys if not any(k in ks for _, ks in SETTING_GROUPS))   # added later
        return {"rows": rows, "groups": groups, "choices": SETTING_CHOICES,
                "lists": {"chat_model": [m.tag for m in models if m.kind == "chat" and m.installed],
                          "embedding_model": [m.tag for m in models if m.kind == "embedding" and m.installed],
                          "tier": [t["name"] for t in self.core.tiers.get("tiers", [])]}}

    def save_settings(self, body: Dict[str, Any]) -> Reply:
        changes = body.get("changes")
        if not isinstance(changes, dict) or not all(isinstance(v, str) for v in changes.values()):
            return 400, {"error": "bad request"}
        with self.settings_lock:
            try:
                saved = self.core.save_settings(changes)
            except (SettingsError, SetupError) as exc:
                return 400, {"error": str(exc)}
        return 200, {"saved": saved, "chat_model": self.rt.chat_model}

    # ------------------------------------------------------------ HTTP
    def _handler(self):
        ui = self
        plain: Dict[str, Callable[[Dict[str, Any]], Reply]] = {
            "/api/session": ui.new_session, "/api/import/read": ui.read_upload, "/api/import/save": ui.save_upload,
            "/api/stats": ui.stats, "/api/note": ui.note, "/api/remove": ui.remove, "/api/settings": ui.save_settings,
            "/api/index/pause": ui.pause_index}
        streams: Dict[str, Callable[[Dict[str, Any], Emit], None]] = {"/api/index": ui.build_index, "/api/ask": ui.ask}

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

            def _call(self, work: Callable[[], Reply]) -> None:
                try:
                    status, obj = work()
                except Exception as exc:           # shown on the page, for the owner; this console stays clean
                    status, obj = 500, {"error": _unexpected(exc)}
                self._json(status, obj)

            def _stream(self, work: Callable[[Emit], None]) -> None:
                """Answer with NDJSON lines as they come (a reply, an answer, index progress)."""
                self._start(200, "application/x-ndjson; charset=utf-8")

                def emit(obj: Dict[str, Any]) -> None:
                    self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
                    self.wfile.flush()
                try:
                    work(emit)
                except _QUIET_ERRORS:
                    pass                           # the tab was closed while the answer was coming
                except Exception as exc:
                    try:
                        emit({"error": _unexpected(exc)})
                    except _QUIET_ERRORS:
                        pass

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
                if self.path in ("/api/state", "/api/settings"):
                    if not self._token_ok():
                        return self._json(403, {"error": "Open the address that `chatsim ui` printed."})
                    return self._call(lambda: (200, ui.state() if self.path == "/api/state" else ui.settings()))
                return self._json(404, {"error": "not found"})

            def do_POST(self):
                if not (self._host_ok() and self._origin_ok() and self._token_ok()):
                    return self._json(403, {"error": "Open the address that `chatsim ui` printed."})
                upload = self.path == "/api/import/upload"
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = -1
                if length < 0 or length > (MAX_UPLOAD if upload else MAX_BODY):
                    self._discard(length)          # only after the checks above: foreign requests are not read
                    return self._json(413, {"error": TOO_BIG if upload else "request too large"})
                data = self.rfile.read(length)
                if len(data) != length:
                    return self._json(400, {"error": "The request did not arrive completely."})
                if upload:
                    return self._call(lambda: ui.upload(data))
                try:
                    body = json.loads(data.decode("utf-8") or "{}")
                    if not isinstance(body, dict):
                        raise ValueError
                except ValueError:
                    return self._json(400, {"error": "bad request"})
                if self.path in plain:
                    return self._call(lambda: plain[self.path](body))
                if self.path in streams:
                    return self._stream(lambda emit: streams[self.path](body, emit))
                s = ui.session(body)
                if s is None:
                    return self._json(404, {"error": "This conversation has ended. Choose the person again."})
                if self.path == "/api/mode":
                    return self._call(lambda: ui.set_mode(s, body))
                if self.path == "/api/clear":
                    return self._call(lambda: ui.clear(s))
                if self.path == "/api/reload":
                    return self._call(lambda: ui.reload(str(body.get("session")), s))
                if self.path in ("/api/send", "/api/regen"):
                    return self._stream(lambda emit: ui.reply(s, body, self.path == "/api/regen", emit))
                return self._json(404, {"error": "not found"})

        return Handler


def _slug(name: str) -> str:
    """The id the import would make from a name ('' when it has no letters or digits)."""
    try:
        return slugify(name)
    except StoreError:
        return ""
