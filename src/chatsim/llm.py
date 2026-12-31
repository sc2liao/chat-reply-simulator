"""Client for the local Ollama server, standard library only (P3-2).

Uses Ollama's native API (decision D4): GET /api/version, GET /api/tags, GET /api/ps, POST /api/show,
POST /api/chat (with "think": false, so Qwen3 answers without a thinking phase; checked on
Ollama 0.40.26, where models without thinking accept it too), POST /api/embed, and for managing models
POST /api/pull (download, only when the owner asks), DELETE /api/delete and POST /api/generate with
keep_alive 0 (free a model's memory).
Requests never go through a proxy: chat text must only reach the Ollama address in the settings.
Error messages are safe to show: they contain no chat text.
"""
from __future__ import annotations

import http.client
import json
import re
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Union

THINK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL)


class OllamaError(Exception):
    """Ollama is unreachable or refused a request. The message is safe to show."""


@dataclass
class ChatResult:
    text: str
    prompt_tokens: int = 0
    prompt_seconds: float = 0.0
    reply_tokens: int = 0
    reply_seconds: float = 0.0
    load_seconds: float = 0.0
    total_seconds: float = 0.0
    done_reason: str = ""

    def timing(self) -> str:
        """One line about speed, e.g. "prompt 640 tokens in 3.2 s, reply 25 tokens in 3.5 s"."""
        load = f"model load {self.load_seconds:.1f} s, " if self.load_seconds >= 0.5 else ""
        return (f"{load}prompt {self.prompt_tokens} tokens in {self.prompt_seconds:.1f} s, "
                f"reply {self.reply_tokens} tokens in {self.reply_seconds:.1f} s")


def _seconds(ns: Any) -> float:
    return round((ns or 0) / 1e9, 2)


def strip_think(text: str) -> str:
    """Remove a <think>...</think> block (and an unfinished one at the start)."""
    text = THINK_RE.sub("", text)
    if text.lstrip().startswith("<think>"):
        return ""
    return text


def same_model(a: str, b: str) -> bool:
    """Ollama treats "name" and "name:latest" as the same model."""
    def norm(s: str) -> str:
        return s if ":" in s else s + ":latest"
    return norm(a.strip()) == norm(b.strip())


class OllamaClient:
    def __init__(self, base_url: str = "http://127.0.0.1:11434", timeout: float = 300):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        # No proxy, even if the system has one configured (privacy; and corporate proxies break localhost).
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    # ------------------------------------------------------------ plumbing
    def _open(self, path: str, body: Optional[Dict[str, Any]] = None, model: Optional[str] = None,
              method: Optional[str] = None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            self.base_url + path, data=data, method=method or ("POST" if data is not None else "GET"),
            headers={"Content-Type": "application/json"},
        )
        try:
            return self._opener.open(req, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            raise self._http_error(exc, model) from None
        except (socket.timeout, TimeoutError):
            raise OllamaError(self._timeout_text()) from None
        except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise OllamaError(self._timeout_text()) from None
            raise OllamaError(
                f"Ollama does not answer at {self.base_url}. Start the Ollama app (or run `ollama serve`), "
                "or check the address with `chatsim settings ollama_url`."
            ) from None

    def _timeout_text(self) -> str:
        return f"Ollama did not answer within {self.timeout:g} s (raise timeout_s in chatsim settings)."

    def _read_failed(self, exc: BaseException) -> OllamaError:
        """An error while reading an answer that had started (the connection itself worked)."""
        if isinstance(exc, (socket.timeout, TimeoutError)):
            return OllamaError(self._timeout_text())
        if isinstance(exc, ValueError):
            return OllamaError(f"The answer from {self.base_url} is not what Ollama sends "
                               "(check the address with `chatsim settings ollama_url`).")
        return OllamaError(f"The connection to Ollama broke while reading its answer ({type(exc).__name__}). Try again.")

    _READ_ERRORS = (OSError, ValueError, http.client.HTTPException)     # socket.timeout is an OSError

    def _read_json(self, resp) -> Dict[str, Any]:
        try:
            obj = json.loads(resp.read().decode("utf-8"))
        except self._READ_ERRORS as exc:
            raise self._read_failed(exc) from None
        if not isinstance(obj, dict):
            raise self._read_failed(ValueError("not an object"))
        return obj

    def _json_lines(self, resp) -> Iterator[Dict[str, Any]]:
        """The objects of a streamed answer, one JSON object per line. Only reading is guarded here:
        an error raised by the caller while it handles an object is not mistaken for a broken answer."""
        while True:
            try:
                raw = resp.readline()
                if not raw:
                    return
                line = raw.decode("utf-8").strip()
                obj = json.loads(line) if line else None
            except self._READ_ERRORS as exc:
                raise self._read_failed(exc) from None
            if isinstance(obj, dict):
                yield obj
            elif obj is not None:
                raise self._read_failed(ValueError("not an object"))

    def _http_error(self, exc: urllib.error.HTTPError, model: Optional[str]) -> OllamaError:
        try:
            detail = json.loads(exc.read().decode("utf-8", errors="replace")).get("error", "")
        except (ValueError, OSError, AttributeError):
            detail = ""
        if exc.code == 404 and model and "not found" in detail:
            return OllamaError(f"The model '{model}' is not on this PC. Download it once with:  ollama pull {model}")
        if exc.code == 501 and model:
            return OllamaError(
                f"'{model}' cannot make embeddings on this Ollama ({detail or 'not supported'}). "
                "Use an embedding model, e.g.  ollama pull qwen3-embedding:0.6b"
            )
        return OllamaError(f"Ollama refused the request (HTTP {exc.code}){': ' + detail if detail else ''}.")

    def _get_json(self, path: str) -> Dict[str, Any]:
        with self._open(path) as resp:
            return self._read_json(resp)

    def _post_json(self, path: str, body: Dict[str, Any], model: Optional[str] = None) -> Dict[str, Any]:
        with self._open(path, body, model) as resp:
            return self._read_json(resp)

    # ------------------------------------------------------------ API
    def version(self) -> str:
        return str(self._get_json("/api/version").get("version", "unknown"))

    def list_models(self) -> List[str]:
        return [m.get("name", "") for m in self._get_json("/api/tags").get("models", [])]

    def model_details(self) -> List[Dict[str, Any]]:
        """The installed models as Ollama lists them: name, size in bytes, details (parameter_size, family, ...)."""
        return [m for m in self._get_json("/api/tags").get("models", []) if isinstance(m, dict) and m.get("name")]

    def loaded_models(self) -> List[str]:
        """The models that are in memory now."""
        return [str(m.get("name", "")) for m in self._get_json("/api/ps").get("models", []) if isinstance(m, dict)]

    def has_model(self, name: str, models: Optional[Iterable[str]] = None) -> bool:
        return any(same_model(name, m) for m in (models if models is not None else self.list_models()))

    def capabilities(self, model: str) -> List[str]:
        """E.g. ["completion", "tools", "thinking"] or ["embedding"] (empty if Ollama does not say)."""
        return list(self._post_json("/api/show", {"model": model}, model).get("capabilities") or [])

    def chat(
        self,
        model: str,
        messages: Sequence[Dict[str, str]],
        options: Optional[Dict[str, Any]] = None,
        keep_alive: Union[str, int, None] = None,
        on_text: Optional[Callable[[str], None]] = None,
    ) -> ChatResult:
        """One chat completion. With `on_text`, the reply is streamed and passed on piece by piece."""
        body: Dict[str, Any] = {"model": model, "messages": list(messages), "think": False,
                                "stream": on_text is not None, "options": dict(options or {})}
        if keep_alive is not None:
            body["keep_alive"] = keep_alive
        if on_text is None:
            final = self._post_json("/api/chat", body, model)
            text = (final.get("message") or {}).get("content", "")
        else:
            parts: List[str] = []
            final = {}
            with self._open("/api/chat", body, model) as resp:
                for chunk in self._json_lines(resp):
                    if chunk.get("error"):
                        raise OllamaError(f"Ollama stopped: {chunk['error']}")
                    piece = (chunk.get("message") or {}).get("content", "")
                    if piece:
                        parts.append(piece)
                        on_text(piece)
                    if chunk.get("done"):
                        final = chunk
                        break
            text = "".join(parts)
        return ChatResult(
            text=strip_think(text),
            prompt_tokens=int(final.get("prompt_eval_count") or 0),
            prompt_seconds=_seconds(final.get("prompt_eval_duration")),
            reply_tokens=int(final.get("eval_count") or 0),
            reply_seconds=_seconds(final.get("eval_duration")),
            load_seconds=_seconds(final.get("load_duration")),
            total_seconds=_seconds(final.get("total_duration")),
            done_reason=str(final.get("done_reason") or ""),
        )

    def pull(self, model: str, on_progress: Optional[Callable[[str, int, int], None]] = None) -> None:
        """Download a model (only when the owner asked for it). on_progress(status, done_bytes, total_bytes)."""
        with self._open("/api/pull", {"model": model, "stream": True}) as resp:
            for chunk in self._json_lines(resp):
                if chunk.get("error"):
                    raise OllamaError(f"The download of {model} failed: {chunk['error']}")
                status = str(chunk.get("status") or "")
                if on_progress is not None:
                    on_progress(status, int(chunk.get("completed") or 0), int(chunk.get("total") or 0))
                if status == "success":
                    return
        raise OllamaError(f"The download of {model} stopped before it was complete. Try again.")

    def delete(self, model: str) -> None:
        """Remove a model from this PC (its files in Ollama's model folder)."""
        with self._open("/api/delete", {"model": model}, method="DELETE"):
            pass

    def unload(self, model: str) -> None:
        """Free the memory of a loaded model now (a request with keep_alive 0, as Ollama documents it)."""
        self._post_json("/api/generate", {"model": model, "keep_alive": 0}, model)

    def embed(self, model: str, inputs: Sequence[str], keep_alive: Union[str, int, None] = None,
              options: Optional[Dict[str, Any]] = None) -> List[List[float]]:
        """One vector per input text."""
        if not inputs:
            return []
        body: Dict[str, Any] = {"model": model, "input": list(inputs)}
        if keep_alive is not None:
            body["keep_alive"] = keep_alive
        if options:
            body["options"] = dict(options)
        vectors = self._post_json("/api/embed", body, model).get("embeddings") or []
        if len(vectors) != len(inputs):
            raise OllamaError(f"Ollama returned {len(vectors)} embeddings for {len(inputs)} texts.")
        return vectors
