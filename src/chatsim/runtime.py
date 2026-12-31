"""Wiring for the commands that talk to Ollama (chat, index, eval-generate, blind-test, doctor).

settings.json + hardware tier -> chat model, embedding model, number of examples;
a saved person + the retrieval choice -> an example picker per role.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from . import hw
from .dataset import Person
from .index import FILE_NAME as INDEX_FILE
from .index import EmbeddingIndex, EmbeddingSearch
from .llm import OllamaClient, OllamaError
from .prompts import labels
from .retrieve import ExamplePicker
from .simulate import Simulator
from .settings import load_settings, ollama_keep_alive
from .store import Vault

RETRIEVAL_MODES = ("auto", "embedding", "lexical", "none")
QUERY_TURNS = 2              # turns of context compared when looking for examples
EXAMPLE_CONTEXT_TURNS = 2    # turns of context shown with each example in the prompt
BY_MEANING = "examples found by embedding search"      # the start of a note for the index (see uses_index)


def uses_index(note: str) -> bool:
    """True for a picker_factory note that says the examples come from the embedding index. (The note for word
    overlap can name the index too, e.g. "no embedding index yet", so a search for "embedding" is not enough.)"""
    return BY_MEANING in note


class SetupError(Exception):
    """A setup problem (no index, unknown tier...). The message is safe to show."""


@dataclass
class Runtime:
    settings: Dict[str, Any]
    hardware: Dict[str, Any]
    tier: Dict[str, Any]
    chat_model: str
    embedding_model: str
    examples: int
    client: OllamaClient

    def options(self) -> Dict[str, Any]:
        return {"temperature": self.settings["temperature"], "max_reply_tokens": self.settings["max_reply_tokens"],
                "live_turns": self.settings["live_turns"], "refresh": self.refresh,
                "keep_alive": self.keep_alive, "cpu_threads": self.settings["cpu_threads"],
                "preload": bool(self.settings.get("preload", True)),
                "time_in_prompt": bool(self.settings.get("time_in_prompt", True))}

    @property
    def keep_alive(self):
        return ollama_keep_alive(self.settings["keep_alive"])

    def ollama_options(self) -> Dict[str, Any]:
        """Options for embedding calls (the chat options are set by simulate.Simulator)."""
        return {"num_thread": self.settings["cpu_threads"]} if self.settings["cpu_threads"] else {}

    @property
    def refresh(self) -> str:
        """How often examples change in a conversation: "turn" or "start" (see simulate.Simulator)."""
        value = self.settings.get("examples_refresh", "auto")
        if value == "auto":
            return "turn" if self.hardware.get("gpus") else "start"
        return value


def resolve(
    vault: Vault,
    model: Optional[str] = None,
    examples: Optional[int] = None,
    hardware: Optional[Dict[str, Any]] = None,
    tiers: Optional[Dict[str, Any]] = None,
) -> Runtime:
    """Command-line values beat settings.json, which beats the hardware tier."""
    settings = load_settings(vault.root)
    hardware = hardware if hardware is not None else hw.detect()
    tiers = tiers if tiers is not None else hw.load_tiers()
    try:
        tier = hw.choose_tier(hardware, tiers, settings.get("tier"))
    except ValueError as exc:
        raise SetupError(str(exc)) from None
    n = examples if examples is not None else settings.get("examples")
    return Runtime(
        settings=settings,
        hardware=hardware,
        tier=tier,
        chat_model=model or settings.get("chat_model") or tier["chat_model"],
        embedding_model=settings.get("embedding_model") or tiers.get("embedding_model", "qwen3-embedding:0.6b"),
        examples=int(n if n is not None else tier.get("examples", 6)),
        client=OllamaClient(settings["ollama_url"], timeout=settings["timeout_s"]),
    )


def make_simulator(
    vault: Vault,
    person: Person,
    rt: Runtime,
    retrieval: str = "auto",
    before: Optional[str] = None,
    notes: Optional[List[str]] = None,
    context_turns: int = 4,
    refresh: Optional[str] = None,
) -> Simulator:
    """A Simulator with this PC's settings; `notes` collects which search each role uses (shown to the owner)."""
    opts = rt.options()
    return Simulator(
        person, rt.client, rt.chat_model,
        picker_factory=picker_factory(vault, person, rt, retrieval, before=before, notes=notes, context_turns=context_turns),
        examples=rt.examples, temperature=opts["temperature"], max_reply_tokens=opts["max_reply_tokens"],
        live_turns=opts["live_turns"], example_context_turns=EXAMPLE_CONTEXT_TURNS,
        refresh=refresh or opts["refresh"], keep_alive=opts["keep_alive"], cpu_threads=opts["cpu_threads"],
        preload=opts["preload"], time_in_prompt=opts["time_in_prompt"],
    )


def index_for(vault: Vault, person: Person) -> EmbeddingIndex:
    return EmbeddingIndex(vault.person_path(person.pid, INDEX_FILE))


def picker_factory(
    vault: Vault,
    person: Person,
    rt: Runtime,
    retrieval: str = "auto",
    before: Optional[str] = None,
    notes: Optional[List[str]] = None,
    context_turns: int = 4,
) -> Callable[[str], Optional[ExamplePicker]]:
    """A function role -> ExamplePicker. `before` limits examples to replies before that time (evaluation).

    auto: the embedding index if it is usable (same embedding model, has this role, model installed), else word overlap.
    `notes` collects one line per role saying which search is used (no chat content).
    """
    if retrieval not in RETRIEVAL_MODES:
        raise SetupError(f"retrieval must be one of {RETRIEVAL_MODES}")
    language = person.language()
    labs = labels(language)
    index = index_for(vault, person)
    installed: Dict[str, bool] = {}

    def model_installed() -> bool:
        if "ok" not in installed:
            try:
                installed["ok"] = rt.client.has_model(rt.embedding_model)
            except OllamaError:
                installed["ok"] = False
        return installed["ok"]

    def factory(role: str) -> Optional[ExamplePicker]:
        if retrieval == "none":
            if notes is not None:
                notes.append(f"{role}: no examples")
            return None
        key = person.role_key(role)                  # "me", "them", or a group member's "m<N>" (the index's role)
        exchanges = person.exchanges(role, context_turns)
        why = ""
        if retrieval in ("auto", "embedding"):
            info = index.info()
            if not info:
                why = "no embedding index yet (chatsim index PERSON builds one)"
            elif info.get("model") != rt.embedding_model:
                why = f"the index was built with {info.get('model')}, not {rt.embedding_model} (chatsim index PERSON --rebuild)"
            elif not info.get("items", {}).get(key):
                why = (f"the index has no replies of member {key[1:]} yet (chatsim index PERSON --as {key[1:]})"
                       if person.is_group and key != "me" else
                       f"the index has no '{role}' replies (chatsim index PERSON --role both)")
            elif not model_installed():
                why = f"{rt.embedding_model} is not installed (ollama pull {rt.embedding_model})"
            else:
                picker = ExamplePicker(
                    person, exchanges, labs, query_turns=int(info.get("query_turns") or QUERY_TURNS),
                    scorer_factory=lambda ex, texts: EmbeddingSearch(index, rt.client, rt.embedding_model, key, ex, texts,
                                                                     keep_alive=rt.keep_alive, options=rt.ollama_options()),
                    before=before, name="embedding",
                )
                missing = getattr(picker.scorer, "missing", 0)
                if notes is not None:
                    extra = f"; {missing} newer exchanges not indexed (run chatsim index)" if missing else ""
                    notes.append(f"{role}: {BY_MEANING} ({rt.embedding_model}){extra}")
                return picker
            if retrieval == "embedding":
                raise SetupError(f"Embedding search is not available: {why}.")
        if notes is not None:
            notes.append(f"{role}: examples found by word overlap" + (f"; {why}" if why else ""))
        return ExamplePicker(person, exchanges, labs, query_turns=QUERY_TURNS, before=before, name="lexical")

    return factory
