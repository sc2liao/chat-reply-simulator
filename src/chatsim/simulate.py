"""Simulated replies (P3-4, P4-3): prompt building, reply cleaning, and the chat loop.

Prompt (DESIGN section 6): system text for the role and language + a block of real example
exchanges (from retrieve.ExamplePicker) + the live conversation as user/assistant messages.
The reply is split on newlines into bubbles (decision D10). The program only shows replies;
it never sends anything to anyone (AGENTS.md, rule 3), and the live conversation is not saved.
In a group chat (D37) the lines of the others carry the writer's name, as in the datasets (dataset.to_chat).
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from .dataset import Person, bubble_text
from .llm import ChatResult, OllamaClient, OllamaError, same_model, strip_think
from .metrics import simplified_to_traditional
from .models import Exchange
from .prompts import LANG_ZH_HANT, check_role, colon, context_lines, examples_intro, labels, system_prompt
from .retrieve import Dialog, ExamplePicker, render_dialog, turn_dialog

MAX_BUBBLES = 5
REGEN_STEP = 0.2             # "Another reply" / /regen: a little more variety than the first answer
MAX_TEMPERATURE = 1.5        # the highest temperature the settings allow
_LABEL_WORDS = ("對方", "我", "Them", "Me", "them", "me", "THEM", "ME")
_LABEL_RE = re.compile(r"^\s*(?:對方|我|Them|Me|them|me|THEM|ME)\s*[:：]\s*")
_QUOTES = {"「": "」", "『": "』", '"': '"', "“": "”"}


def label_pattern(names: Sequence[str] = ()) -> "re.Pattern[str]":
    """A speaker label at the start of a line ("對方：", "Me:", and in a group "<name>："), to remove from replies."""
    if not names:
        return _LABEL_RE
    words = sorted({w for w in tuple(names) + _LABEL_WORDS if w.strip()}, key=len, reverse=True)
    return re.compile(r"^\s*(?:" + "|".join(re.escape(w) for w in words) + r")\s*[:：]\s*")


@dataclass
class LiveTurn:
    role: str                     # "me", "them" (the simulated one) or "m<N>" (another member of a group)
    bubbles: List[str] = field(default_factory=list)


def live_dialog(transcript: Sequence[LiveTurn], person: Optional[Person] = None) -> Dialog:
    """The live conversation as a dialog of speaker keys (with `person`: "them" becomes a group member's key)."""
    if person is None:
        return [(t.role, list(t.bubbles)) for t in transcript]
    return [(person.live_key(t.role), list(t.bubbles)) for t in transcript]


def examples_block(examples: Sequence[Exchange], person: Person, role: str, language: str, context_turns: int) -> str:
    """The examples as short transcripts, one bubble per line with a speaker label."""
    lab = person.speaker_labels(labels(language))
    key = person.role_key(role)
    word = "例" if language == LANG_ZH_HANT else "Example"
    parts = [examples_intro(role, language, lab[key] if person.is_group else None)]
    for i, ex in enumerate(examples, 1):
        dialog = turn_dialog(ex.context[-context_turns:], person) + [(key, [bubble_text(b) for b in ex.reply.bubbles])]
        parts.append(f"{word} {i}\n" + render_dialog(dialog, lab, colon(language)))
    return "\n\n".join(parts)


def base_system(person: Person, role: str, language: str) -> str:
    """The system prompt without the examples: every prompt of this role starts with it (Simulator.warm_up)."""
    check_role(role)
    speaker = person.speaker_labels(labels(language))[person.role_key(role)] if person.is_group else None
    return system_prompt(role, language, speaker)


def build_messages(
    person: Person,
    role: str,
    transcript: Sequence[LiveTurn],
    examples: Sequence[Exchange],
    language: str,
    live_turns: int = 8,
    example_context_turns: int = 2,
    now: Optional[str] = None,
    note: str = "",
) -> List[Dict[str, str]]:
    """Chat messages for Ollama. The side being simulated (`role`) is the assistant.
    In a group chat the user lines start with the writer's name, as in the datasets.
    `now` ("YYYY-MM-DDTHH:MM") and `note` add the context lines after the system prompt (prompts.context_lines, D40)."""
    lab = person.speaker_labels(labels(language)) if person.is_group else None
    system = base_system(person, role, language)
    extra = context_lines(language, now, note)
    if extra:
        system += "\n" + extra
    if examples:
        system += "\n\n" + examples_block(examples, person, role, language, example_context_turns)
    msgs: List[Dict[str, str]] = [{"role": "system", "content": system}]
    for t in transcript[-live_turns:]:
        r = "assistant" if t.role == role else "user"
        bubbles = [b for b in t.bubbles if b]
        if lab is not None and r == "user":
            bubbles = [lab[person.live_key(t.role)] + colon(language) + b for b in bubbles]
        text = "\n".join(bubbles)
        if not text:
            continue
        if msgs[-1]["role"] == r:
            msgs[-1]["content"] += "\n" + text
        else:
            msgs.append({"role": r, "content": text})
    while len(msgs) > 1 and msgs[1]["role"] == "assistant":
        del msgs[1]
    return msgs


def clean_bubble(line: str, language: str, label_re: Optional["re.Pattern[str]"] = None) -> str:
    """One output line as a bubble: no speaker label, no wrapping quotes; Simplified repaired for Traditional chats."""
    s = (label_re or _LABEL_RE).sub("", line.strip())
    if len(s) >= 2 and s[0] in _QUOTES and s.endswith(_QUOTES[s[0]]):
        s = s[1:-1].strip()
    if language == LANG_ZH_HANT:
        s = simplified_to_traditional(s)
    return s


def split_bubbles(text: str, language: str, label_re: Optional["re.Pattern[str]"] = None) -> List[str]:
    bubbles = [clean_bubble(line, language, label_re) for line in strip_think(text).split("\n")]
    return [b for b in bubbles if b][:MAX_BUBBLES]


class BubbleStream:
    """Turns streamed text into finished bubbles as soon as each line ends."""

    def __init__(self, language: str, on_bubble: Callable[[str], None], label_re: Optional["re.Pattern[str]"] = None):
        self.language = language
        self.on_bubble = on_bubble
        self.label_re = label_re
        self.buffer = ""
        self.bubbles: List[str] = []

    def _emit(self, line: str) -> None:
        b = clean_bubble(line, self.language, self.label_re)
        if b and len(self.bubbles) < MAX_BUBBLES:
            self.bubbles.append(b)
            self.on_bubble(b)

    def feed(self, piece: str) -> None:
        self.buffer += piece
        if self.buffer.lstrip().startswith("<think>"):
            if "</think>" not in self.buffer:
                return
            self.buffer = strip_think(self.buffer)
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            self._emit(line)

    def finish(self) -> List[str]:
        if not self.buffer.lstrip().startswith("<think>"):
            self._emit(self.buffer)
        self.buffer = ""
        return self.bubbles


class Simulator:
    """Generates replies for a saved person. `pickers` maps a role to its ExamplePicker (or None: no examples)."""

    def __init__(
        self,
        person: Person,
        client: OllamaClient,
        model: str,
        pickers: Optional[Dict[str, Optional[ExamplePicker]]] = None,
        picker_factory: Optional[Callable[[str], Optional[ExamplePicker]]] = None,
        examples: int = 6,
        language: Optional[str] = None,
        temperature: float = 0.8,
        max_reply_tokens: int = 120,
        live_turns: int = 8,
        example_context_turns: int = 2,
        refresh: str = "turn",
        keep_alive: Union[str, int] = "10m",
        cpu_threads: int = 0,
        preload: bool = False,
        time_in_prompt: bool = False,
        clock: Optional[Callable[[], str]] = None,
    ):
        """refresh: "turn" = new examples for every message (most relevant); "start" = examples chosen for the
        first message and kept until reset(), so the prompt start stays the same and Ollama can reuse its
        cache: on a PC without a GPU this turns ~10 s of prompt reading per message into well under a second.
        preload: start_warm_up() loads the models in the background (the setting `preload`, D38).
        time_in_prompt: the prompt says the date and time (D40); `clock` gives "YYYY-MM-DDTHH:MM" (default: now).
        The time is kept with the examples (refresh "start"), so the start of the prompt stays the same."""
        if refresh not in ("turn", "start"):
            raise ValueError("refresh must be 'turn' or 'start'")
        self.person = person
        self.client = client
        self.model = model
        self.pickers: Dict[str, Optional[ExamplePicker]] = dict(pickers or {})
        self.picker_factory = picker_factory
        self.examples = examples
        self.language = language or person.language()
        self.temperature = temperature
        self.max_reply_tokens = max_reply_tokens
        self.live_turns = live_turns
        self.example_context_turns = example_context_turns
        self.refresh = refresh
        self.keep_alive = keep_alive
        self.cpu_threads = cpu_threads
        self.preload = preload
        self.time_in_prompt = time_in_prompt
        self.clock = clock or (lambda: datetime.now().strftime("%Y-%m-%dT%H:%M"))
        self._kept: Dict[str, Tuple[List[Exchange], Optional[str]]] = {}     # role -> (examples, time in the prompt)
        self._warming = threading.Lock()          # held while warm_up loads the models; reply() waits for it
        self.label_re = label_pattern(person.members) if person.is_group else _LABEL_RE

    def picker(self, role: str) -> Optional[ExamplePicker]:
        if role not in self.pickers and self.picker_factory is not None:
            self.pickers[role] = self.picker_factory(role)
        return self.pickers.get(role)

    def reset(self) -> None:
        """Forget the kept examples (a new conversation starts)."""
        self._kept.clear()

    def messages_for(self, transcript: Sequence[LiveTurn], role: str,
                     now: Optional[str] = None) -> Tuple[List[Dict[str, str]], List[Exchange]]:
        """The messages for a reply and the examples in them. `now`: the time to put in the prompt instead of the
        clock's (evaluation: the time of the held-out reply)."""
        picker = self.picker(role)
        if self.refresh == "start" and role in self._kept:
            examples, when = self._kept[role]
        else:
            examples = picker.pick(live_dialog(transcript, self.person), self.examples) if picker else []
            when = self.clock() if self.time_in_prompt else None
            self._kept[role] = (examples, when)
        if now is not None:
            when = now if self.time_in_prompt else None
        msgs = build_messages(self.person, role, transcript, examples, self.language,
                              self.live_turns, self.example_context_turns, now=when, note=self.person.note)
        return msgs, examples

    def options(self, num_predict: Optional[int] = None, temperature: Optional[float] = None) -> Dict[str, Any]:
        """Ollama options of a reply. The warm-up uses the same ones: another num_thread would load the model again."""
        options: Dict[str, Any] = {"temperature": self.temperature if temperature is None else temperature,
                                   "top_p": 0.9, "num_predict": num_predict or self.max_reply_tokens}
        if self.cpu_threads:
            options["num_thread"] = self.cpu_threads
        return options

    def warm_up(self, role: str = "them") -> bool:
        """Load the models of the first reply now, while the owner is still typing (D38). On a PC without a GPU
        loading the chat model is most of the first reply's time (DESIGN section 6).

        The embedding model is loaded first when the role's examples are found by embedding search (it is
        needed first). Then the chat model reads the system prompt and writes one token, which loads it with
        the reply's options and leaves the start of every prompt of this role in Ollama's cache. A model that
        is already in memory is left alone. Never raises; False if the chat model could not be loaded."""
        if str(self.keep_alive) == "0":           # the model would be freed again at once
            return False
        with self._warming:
            return self._load(role)

    def _load(self, role: str) -> bool:
        model = self.model
        try:
            loaded = self.client.loaded_models()
        except OllamaError:
            return False
        scorer = getattr(self.pickers.get(role), "scorer", None)
        if callable(getattr(scorer, "warm_up", None)) and not any(same_model(m, scorer.model) for m in loaded):
            try:
                scorer.warm_up()
            except OllamaError:
                pass
        if any(same_model(m, model) for m in loaded):
            return True
        try:
            self.client.chat(model, [{"role": "system", "content": base_system(self.person, role, self.language)}],
                             options=self.options(num_predict=1), keep_alive=self.keep_alive)
        except OllamaError:
            return False
        return True

    def start_warm_up(self, role: str = "them",
                      done: Optional[Callable[[bool], None]] = None) -> Optional[threading.Thread]:
        """warm_up(role) in a background thread when `preload` is on (the setting); None when it is off.
        The lock is taken before this returns, so a reply asked for right after it waits for the warm-up.
        Never blocks the caller (the window's main thread): when an earlier warm-up still holds the lock, the new
        thread waits for it. `done(loaded)` is called in that thread at the end."""
        if not self.preload or str(self.keep_alive) == "0":
            return None
        taken = self._warming.acquire(blocking=False)

        def run() -> None:
            ok = False
            if not taken:
                self._warming.acquire()
            try:
                ok = self._load(role)
            finally:
                self._warming.release()
                if done is not None:
                    done(ok)
        thread = threading.Thread(target=run, name="chatsim-warm-up", daemon=True)
        try:
            thread.start()
        except RuntimeError:                      # no thread could be started: replies must not wait for it
            if taken:
                self._warming.release()
            return None
        return thread

    def reply(
        self,
        transcript: Sequence[LiveTurn],
        role: str,
        on_bubble: Optional[Callable[[str], None]] = None,
        temperature: Optional[float] = None,
        now: Optional[str] = None,
    ) -> Tuple[List[str], ChatResult]:
        """The simulated reply of `role` to the conversation so far, as bubbles. `temperature`: instead of the
        setting (Another reply); `now`: the time for the prompt (see messages_for)."""
        msgs, _ = self.messages_for(transcript, role, now)
        with self._warming:           # a warm-up still loading the model: the reply would wait for the load anyway
            pass
        options = self.options(temperature=temperature)
        if on_bubble is None:
            result = self.client.chat(self.model, msgs, options=options, keep_alive=self.keep_alive)
            return split_bubbles(result.text, self.language, self.label_re), result
        stream = BubbleStream(self.language, on_bubble, self.label_re)
        result = self.client.chat(self.model, msgs, options=options, keep_alive=self.keep_alive, on_text=stream.feed)
        return stream.finish(), result


class Conversation:
    """One live conversation: the transcript and whose replies are simulated. Kept in memory only, never saved.

    mode "them": the owner types as themself and the program answers as the saved person (core mode);
    mode "me": the owner types what the person wrote and the program suggests the owner's reply.
    Shared by the terminal chat (run_chat) and the web page (webui).
    """

    def __init__(self, sim: Simulator, mode: str = "them"):
        self.sim = sim
        self.mode = check_role(mode)
        self.transcript: List[LiveTurn] = []

    @property
    def typing_role(self) -> str:
        """The side the owner types for."""
        return "me" if self.mode == "them" else "them"

    def switch_mode(self, mode: Optional[str] = None) -> str:
        self.mode = check_role(mode or ("me" if self.mode == "them" else "them"))
        return self.mode

    def clear(self) -> None:
        self.transcript.clear()
        self.sim.reset()

    def add_typed(self, bubbles: Sequence[str]) -> None:
        bubbles = [b.strip() for b in bubbles if b.strip()]
        if bubbles:
            self.transcript.append(LiveTurn(self.typing_role, bubbles))

    def drop_last_reply(self) -> bool:
        """Before /regen: forget the last simulated reply. False if there is nothing to answer."""
        if self.transcript and self.transcript[-1].role == self.mode:
            self.transcript.pop()
        return bool(self.transcript)

    def reply(self, on_bubble: Optional[Callable[[str], None]] = None, regen: bool = False) -> Tuple[List[str], ChatResult]:
        """The next simulated reply. `regen` (Another reply, /regen): a slightly higher temperature, so the new
        answer differs more from the one it replaces."""
        temperature = min(self.sim.temperature + REGEN_STEP, MAX_TEMPERATURE) if regen else None
        bubbles, result = self.sim.reply(self.transcript, self.mode, on_bubble=on_bubble, temperature=temperature)
        if bubbles:
            self.transcript.append(LiveTurn(self.mode, bubbles))
        return bubbles, result


HELP = (
    "commands: /mode  switch between 'simulate them' and 'suggest my reply'\n"
    "          /regen another reply for the last message   /clear start over\n"
    "          /model [TAG] show or switch the chat model  /models list the installed chat models\n"
    "          /examples [N] show or set the example replies per answer\n"
    "          /timing show or hide the speed              /quit  leave (or Ctrl+Z / Ctrl+D)"
)


def model_command(sim: Simulator, cmd: str, arg: str, role: str = "them") -> str:
    """/model [TAG], /models and /examples [N]: change the model or the examples while chatting (decision D34).
    `role`: the side being simulated, for loading a new model in the background (D38)."""
    from .catalog import guess_kind
    if cmd == "/examples":
        if not arg:
            return f"examples: {sim.examples} per reply. /examples N changes it (more = closer style, slower on a CPU)"
        if not arg.isdigit() or int(arg) > 30:
            return "use /examples N with N from 0 to 30"
        sim.examples = int(arg)
        sim.reset()                               # pick new examples at the next message
        return f"examples: {sim.examples} per reply from the next message on (this chat only)"
    try:
        if cmd == "/models":
            tags = [t for t in sim.client.list_models() if guess_kind(sim.client, t) == "chat"]
            listed = ", ".join(f"{t} (in use)" if same_model(t, sim.model) else t for t in tags)
            return "installed chat models: " + (listed or "none") + ". /model TAG switches"
        if not arg:
            return f"model: {sim.model}. /model TAG switches, /models lists the installed ones"
        if not sim.client.has_model(arg):
            return f"{arg} is not on this PC. Download it with  ollama pull {arg}  (or in the window: Models)"
    except OllamaError as exc:
        return f"error: {exc}"
    old, sim.model = sim.model, arg
    if not same_model(old, arg):
        try:
            sim.client.unload(old)                # the old model's memory is not needed any more
        except OllamaError:
            pass
        sim.start_warm_up(role)                   # and the new one loads while the owner types (setting preload)
    return f"model: {arg} from the next reply on (this chat only; chatsim settings chat_model {arg} keeps it)"


def describe(mode: str) -> str:
    return "simulate them (you type as yourself)" if mode == "them" else \
        "suggest my reply (you type what they wrote)"


def run_chat(
    sim: Simulator,
    mode: str = "them",
    input_fn: Optional[Callable[[str], str]] = None,
    print_fn: Optional[Callable[[str], None]] = None,
    show_timing: bool = False,
) -> int:
    """The interactive loop. Returns 0. Errors from Ollama are shown and the loop goes on."""
    input_fn = input_fn or (lambda prompt: input(prompt))      # looked up at call time (tests replace it)
    print_fn = print_fn or (lambda text: print(text, flush=True))
    conv = Conversation(sim, mode)
    print_fn(f"mode: {describe(conv.mode)}. /help lists the commands. Nothing is sent to anyone; nothing is saved.")
    while True:
        try:
            line = input_fn("you> " if conv.mode == "them" else "they wrote> ").strip()
        except (EOFError, KeyboardInterrupt):
            print_fn("")
            return 0
        if not line:
            continue
        if line.startswith("/"):
            cmd = line.split()[0].lower()
            if cmd in ("/quit", "/exit", "/q"):
                return 0
            if cmd == "/help":
                print_fn(HELP)
                continue
            if cmd == "/mode":
                print_fn(f"mode: {describe(conv.switch_mode())}")
                continue
            if cmd == "/clear":
                conv.clear()
                print_fn("conversation cleared")
                continue
            if cmd == "/timing":
                show_timing = not show_timing
                print_fn(f"timing {'on' if show_timing else 'off'}")
                continue
            if cmd in ("/model", "/models", "/examples"):
                print_fn(model_command(conv.sim, cmd, line[len(cmd):].strip(), conv.mode))
                continue
            if cmd != "/regen":
                print_fn(f"unknown command {cmd}; /help lists the commands")
                continue
            if not conv.drop_last_reply():
                print_fn("nothing to answer yet")
                continue
        else:
            conv.add_typed([line])
        label = "them" if conv.mode == "them" else "me (suggestion)"
        try:                                   # only /regen gets here among the commands
            bubbles, result = conv.reply(on_bubble=lambda b: print_fn(f"{label}> {b}"), regen=line.startswith("/"))
        except OllamaError as exc:
            print_fn(f"error: {exc}")
            print_fn("(type /regen to try again)")
            continue
        if not bubbles:
            print_fn("(no reply; type /regen to try again)")
        if show_timing:
            print_fn(f"  [{result.timing()}]")
