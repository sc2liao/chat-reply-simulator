"""What the desktop window does, without any window code (decision D32), so it can be tested with the stub Ollama.

Saved people, conversations, switching the chat model while the program runs (D34), downloading and removing
models, import, the example index, settings and packs. gui.py calls these from background threads and shows the
results. Nothing here prints or logs message text.
"""
from __future__ import annotations

import platform
import shutil
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union
from urllib.parse import urlparse

from . import hw, pack
from .ask import Answer, ask as ask_chat
from .catalog import ModelEntry, catalog
from .dataset import Person, load_person
from .importing import ImportPlan, Sniff, prepare_import, save_import, sniff_file
from .index import EmbeddingIndex
from .index import FILE_NAME as INDEX_FILE
from .llm import OllamaError, same_model
from .prompts import labels
from .runtime import QUERY_TURNS, Runtime, SetupError, index_for, make_simulator, resolve
from .settings import LOCAL_HOSTS, SPEC, SettingsError, load_overrides, parse_value, set_value, set_values
from .setup_pc import BLOCKED_HINT, System, find_ollama, ollama_start_command
from .simulate import Conversation
from .stats import compute_stats, format_stats
from .store import StoreError, Vault, slugify

# Settings in the order the window shows them, with a plain label each.
SETTING_LABELS = (
    ("chat_model", "Chat model (writes the replies)"),
    ("examples", "Example replies per answer"),
    ("examples_refresh", "When to pick examples"),
    ("temperature", "Variety (temperature)"),
    ("max_reply_tokens", "Longest reply (tokens)"),
    ("live_turns", "Turns of this conversation sent"),
    ("cpu_threads", "CPU threads (0 = automatic)"),
    ("keep_alive", "Keep the model in memory for"),
    ("preload", "Load the model when a chat opens"),
    ("time_in_prompt", "Tell the model the date and time"),
    ("resume_index", "Go on with an unfinished index"),
    ("embedding_model", "Example search model"),
    ("tier", "Hardware tier"),
    ("ollama_url", "Ollama address"),
    ("allow_remote_ollama", "Allow Ollama on another machine"),
    ("timeout_s", "Wait for Ollama (seconds)"),
)
# The settings in two groups (the window's tabs, the web page's sections), and the fixed choices of some of them.
SETTING_GROUPS = (
    ("Replies", ("chat_model", "examples", "examples_refresh", "temperature", "max_reply_tokens", "live_turns",
                 "time_in_prompt")),
    ("This PC and Ollama", ("cpu_threads", "keep_alive", "preload", "resume_index", "embedding_model", "tier", "ollama_url",
                            "allow_remote_ollama", "timeout_s")),
)
SETTING_CHOICES = {"examples_refresh": ["", "auto", "turn", "start"], "allow_remote_ollama": ["", "false", "true"],
                   "preload": ["", "true", "false"], "time_in_prompt": ["", "true", "false"],
                   "resume_index": ["", "ask", "auto", "off"]}


class MissingModelError(OllamaError):
    """A model chatsim needs is not on this PC; `tag` says which (the window offers the download)."""

    def __init__(self, tag: str, purpose: str):
        super().__init__(f"The {purpose} '{tag}' is not on this PC yet.")
        self.tag = tag
        self.purpose = purpose


class Core:
    def __init__(self, vault: Vault, model: Optional[str] = None, examples: Optional[int] = None,
                 retrieval: str = "auto", hardware: Optional[Dict[str, Any]] = None,
                 tiers: Optional[Dict[str, Any]] = None):
        self.vault = vault
        self.retrieval = retrieval
        self.model_override = model            # chosen in the window (or --model) for this run; not saved
        self.examples_override = examples
        self.hardware = hardware if hardware is not None else hw.detect()     # once: nvidia-smi can be slow
        self.tiers = tiers if tiers is not None else hw.load_tiers()
        self.rt: Runtime = self.reload()

    def reload(self) -> Runtime:
        """Read the settings again (after they changed)."""
        self.rt = resolve(self.vault, model=self.model_override, examples=self.examples_override,
                          hardware=self.hardware, tiers=self.tiers)
        return self.rt

    # ------------------------------------------------------------ people
    def index_state(self, pid: str) -> str:
        """'ready' (examples by meaning), 'rebuild' (built with another embedding model) or '' (no index)."""
        info = EmbeddingIndex(self.vault.person_dir(pid) / INDEX_FILE).info()
        if not info:
            return ""
        return "ready" if same_model(str(info.get("model", "")), self.rt.embedding_model) else "rebuild"

    def index_unfinished(self, pid: str) -> Optional[Dict[str, int]]:
        """{"done", "total", "percent"} when the person's index build was paused or stopped before its end (D45)."""
        if self.index_state(pid) != "ready":
            return None
        left = EmbeddingIndex(self.vault.person_dir(pid) / INDEX_FILE).unfinished()
        if left is None:
            return None
        return dict(left, percent=int(100 * left["done"] / max(left["total"], 1)))

    def resume_plan(self) -> Tuple[str, List[Dict[str, Any]]]:
        """What to do at start about unfinished indexes: (the resume_index setting, the people whose index is unfinished)."""
        mode = str(self.rt.settings.get("resume_index") or "ask")
        todo = [p for p in self.persons() if p.get("unfinished")]
        return mode, todo

    def persons(self) -> List[Dict[str, Any]]:
        out = []
        for meta in self.vault.list_persons():
            pid = meta.get("id", "")
            group = meta.get("kind") == "group"
            me = meta.get("me_name")
            name = meta.get("display_name") or pid
            out.append({"id": pid, "name": name, "label": person_label(pid, name),
                        "messages": (meta.get("counts") or {}).get("total", 0),
                        "first": str(meta.get("first_ts") or "")[:10], "last": str(meta.get("last_ts") or "")[:10],
                        "index": self.index_state(pid), "unfinished": self.index_unfinished(pid), "group": group,
                        "members": [n for n in meta.get("participants", []) if n != me] if group else []})
        return out

    def remove_person(self, pid: str) -> None:
        self.vault.remove_person(pid)

    def note(self, pid: str) -> str:
        """The owner's note about a saved chat ('' if none)."""
        return str(self.vault.load_meta(pid).get("note") or "")

    def set_note(self, pid: str, text: str, person: Optional[Person] = None) -> str:
        """Save the note (D40); `person` (an open conversation's) gets it too, so its next prompt carries it."""
        meta = self.vault.set_note(pid, text)
        if person is not None and person.pid == pid:
            person.meta["note"] = meta.get("note", "")         # shared with the copies made by Person.choose
        return meta.get("note", "")

    # ------------------------------------------------------------ status and models
    def overview(self) -> Dict[str, Any]:
        """Status line and model list in one call; never raises for a missing Ollama."""
        rt = self.rt
        out: Dict[str, Any] = {"chat_model": rt.chat_model, "tier": rt.tier.get("name"),
                               "gpu": bool(rt.hardware.get("gpus")), "embedding_model": rt.embedding_model,
                               "ollama": None, "error": "", "models": []}
        try:
            out["ollama"] = rt.client.version()
            out["models"] = self.models()
        except OllamaError as exc:
            out["error"] = str(exc)
        return out

    def models(self) -> List[ModelEntry]:
        return catalog(self.rt.client, self.rt, self.tiers)

    def set_model(self, tag: str, conv: Optional[Conversation] = None) -> str:
        """Use another chat model from the next reply on, for this run only. Returns the previous model."""
        old = self.rt.chat_model
        self.model_override = tag
        self.rt.chat_model = tag
        if conv is not None:
            conv.sim.model = tag
        return old

    def make_default(self, tag: str, kind: str = "chat") -> None:
        """Save a model as this PC's default (settings.json)."""
        set_value(self.vault.root, "embedding_model" if kind == "embedding" else "chat_model", tag)
        if kind != "embedding":
            self.model_override = None
        self.reload()

    def download(self, tag: str, on_progress: Optional[Callable[[str, int, int], None]] = None) -> None:
        self.rt.client.pull(tag, on_progress)

    def delete_model(self, tag: str) -> None:
        self.rt.client.delete(tag)

    def free_memory(self, tags: Optional[Sequence[str]] = None, only: Optional[Sequence[str]] = None) -> List[str]:
        """Unload models from memory now. Default: every model Ollama has loaded; with `only`, just the loaded ones
        among those (chatsim's own, when the window closes). Returns the freed ones; never raises."""
        client = self.rt.client
        if tags is None:
            try:
                tags = client.loaded_models()
            except OllamaError:
                return []
            if only is not None:
                tags = [t for t in tags if any(same_model(t, o) for o in only)]
        freed: List[str] = []

        def one(tag: str) -> None:
            try:
                client.unload(tag)
                freed.append(tag)
            except OllamaError:
                pass
        # All at once: freeing a big model can take a few seconds, and the window may be closing.
        threads = [threading.Thread(target=one, args=(tag,), daemon=True) for tag in tags]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        return [tag for tag in tags if tag in freed]

    def start_ollama(self, wait_seconds: int = 30, system: Optional[System] = None, os_name: Optional[str] = None) -> str:
        """Start the installed Ollama and wait until it answers. Returns its version."""
        system = system or System()
        os_name = os_name or platform.system()
        if urlparse(self.rt.client.base_url).hostname not in LOCAL_HOSTS:
            raise SetupError("Ollama runs on another machine (settings: ollama_url); start it there.")
        exe = find_ollama(system, os_name)
        if not exe:
            raise SetupError("Ollama is not installed. Run chatsim.bat setup once (python run_chatsim.py setup elsewhere): it can install it.")
        system.start(ollama_start_command(system, exe, os_name))
        for _ in range(wait_seconds):
            try:
                return self.rt.client.version()
            except OllamaError:
                system.sleep(1)
        raise SetupError(f"Ollama was started but does not answer yet. Wait a little and try again. {BLOCKED_HINT}")

    # ------------------------------------------------------------ conversations
    def open_conversation(self, pid: str, mode: str = "them",
                          member: Optional[str] = None) -> Tuple[Conversation, List[str], Person]:
        """A new conversation with a saved person; `notes` says which example search each role uses.
        In a group chat `member` (a name or a number) is the one simulated; default: the one who wrote most."""
        person = load_person(self.vault, pid)
        if person.is_group:
            person = person.choose(member if member else person.most_active_member())
        notes: List[str] = []
        sim = make_simulator(self.vault, person, self.rt, self.retrieval, notes=notes)
        sim.picker(mode)                        # build it now (embedding vectors load here), not at the first message
        return Conversation(sim, mode), notes, person

    def rebuild_conversation(self, conv: Conversation, person: Person) -> Tuple[Conversation, List[str]]:
        """The same conversation with the current settings (after a settings change or a new index)."""
        notes: List[str] = []
        sim = make_simulator(self.vault, person, self.rt, self.retrieval, notes=notes)
        sim.picker(conv.mode)
        new = Conversation(sim, conv.mode)
        new.transcript = list(conv.transcript)
        return new, notes

    def labels(self, person: Person) -> Dict[str, str]:
        """Speaker labels by key ("me", "them", and the members' names under "m<N>" in a group)."""
        return person.speaker_labels(labels(person.language()))

    # ------------------------------------------------------------ import and index
    # ------------------------------------------------------------ ask the chat, numbers (P8-5, D42)
    def ask(self, pid: str, question: str, on_text: Optional[Callable[[str], None]] = None) -> Answer:
        """Answer a question from the parts of a saved chat about it, with the chat model of this run."""
        return ask_chat(self.vault, load_person(self.vault, pid), question, self.rt, on_text=on_text)

    def stats_text(self, pid: str) -> str:
        """The numbers of `chatsim stats` (counts only, no message text), after a line that says who is who."""
        person = load_person(self.vault, pid)
        if person.is_group:
            who = f"me = you ({person.me}); " + ", ".join(f"member{i} = {n}" for i, n in enumerate(person.members, 1))
            numbers = compute_stats(person.messages, person.me, person.members)
        else:
            who = f"me = you ({person.me}), them = {person.other}"
            numbers = compute_stats(person.messages, person.me, person.other)
        return who + "\n\n" + format_stats(numbers)

    def sniff(self, path: Union[Path, bytes], names: Optional[Sequence[str]] = None,
              date_order: Optional[str] = None) -> Sniff:
        """What an export holds (counts and names); `path` may be the file's bytes (the web page sends them)."""
        return sniff_file(path, names=names, date_order=date_order)

    def prepare_import(self, path: Union[Path, bytes], me: str, person: Optional[str] = None,
                       names: Optional[Sequence[str]] = None, redact: str = "standard",
                       group: bool = False, date_order: Optional[str] = None) -> ImportPlan:
        return prepare_import(self.vault, path, me, person=person, names=names, redact=redact, group=group,
                              date_order=date_order)

    def save_import(self, plan: ImportPlan) -> Dict[str, Any]:
        return save_import(self.vault, plan)

    def embedding_installed(self) -> bool:
        return self.rt.client.has_model(self.rt.embedding_model)

    def build_index(self, pid: str, on_progress: Optional[Callable[[int, int], None]] = None,
                    rebuild: bool = False, stop: Optional[Callable[[], bool]] = None) -> Dict[str, Any]:
        """Build or update the person's example index (both roles; in a group chat every member and you).
        `stop()` returning true pauses it after the current batch ("stopped" in the result; D45).
        Raises MissingModelError without the model."""
        rt = self.rt
        if not rt.client.has_model(rt.embedding_model):
            raise MissingModelError(rt.embedding_model, "example search model")
        person = load_person(self.vault, pid)
        index = index_for(self.vault, person)
        res = index.build(person, rt.client, rt.embedding_model, ["members", "me"], labels(person.language()),
                          query_turns=QUERY_TURNS, rebuild=rebuild or self.index_state(pid) == "rebuild",
                          progress=on_progress, keep_alive=rt.keep_alive, options=rt.ollama_options(), stop=stop)
        return dict(res, items=sum(index.info().get("items", {}).values()), unfinished=self.index_unfinished(pid))

    # ------------------------------------------------------------ settings
    def settings_rows(self) -> List[Dict[str, Any]]:
        """One row per setting: key, label, the value saved on this PC ('' = automatic), what automatic means."""
        saved = load_overrides(self.vault.root)
        rt = self.rt
        automatic = {"chat_model": f"{rt.settings.get('chat_model') or rt.tier['chat_model']} (tier {rt.tier['name']})",
                     "examples": f"{rt.tier.get('examples', 6)} (tier {rt.tier['name']})",
                     "embedding_model": rt.embedding_model, "tier": f"{hw.choose_tier(rt.hardware, self.tiers)['name']} (this PC)"}
        rows = []
        for key, label in SETTING_LABELS:
            default = SPEC[key][0]
            value = saved.get(key)
            rows.append({"key": key, "label": label, "help": SPEC[key][2],
                         "value": "" if value is None else _text(value),
                         "automatic": automatic.get(key, _text(default))})
        return rows

    def save_settings(self, changes: Dict[str, str]) -> List[str]:
        """Save the changed settings ('' = back to automatic), all in one write after every value was checked.
        Returns the changed keys. Raises SettingsError naming the first wrong value."""
        for key, raw in changes.items():
            if key not in SPEC:
                raise SettingsError(f"Unknown setting '{key}'.")
            if raw.strip():
                try:
                    parse_value(key, raw.strip())
                    if key == "tier":           # a tier that is not in config/tiers.json would stop every command
                        hw.choose_tier(self.hardware, self.tiers, raw.strip())
                except (SettingsError, ValueError) as exc:
                    raise SettingsError(f"{dict(SETTING_LABELS).get(key, key)}: {exc}") from None
        set_values(self.vault.root, {key: raw.strip() or None for key, raw in changes.items()})
        if "chat_model" in changes:
            self.model_override = None          # a saved choice replaces the one made in the window
        if "examples" in changes:
            self.examples_override = None
        self.reload()
        return list(changes)

    # ------------------------------------------------------------ packs
    def export_pack(self, pid: str, path: Path, passphrase: str, include_index: bool = True,
                    force: bool = False) -> Dict[str, Any]:
        return pack.make_pack(self.vault, pid, Path(path), passphrase, include_index=include_index, force=force)

    def import_pack(self, path: Path, passphrase: str) -> Dict[str, Any]:
        return pack.unpack(self.vault, Path(path), passphrase, embedding_model=self.rt.embedding_model)

    def data_folder(self) -> Path:
        return self.vault.root


def person_label(pid: str, name: str) -> str:
    """The name, with the id in brackets when the id is not simply made from the name: two saved chats with the same
    name (a LINE PC and a LINE phone export, D36) can then be told apart, also when one of them is removed."""
    try:
        same = slugify(name) == pid
    except StoreError:
        same = False
    return name if same else f"{name} ({pid})"


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return "" if value is None else str(value)


def disk_free_gb(path: Path) -> Optional[float]:
    try:
        return round(shutil.disk_usage(path).free / 1e9, 1)
    except OSError:
        return None
