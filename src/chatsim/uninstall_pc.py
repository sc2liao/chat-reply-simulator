"""`chatsim uninstall` (`chatsim.bat uninstall`, or `python run_chatsim.py uninstall`): remove what `chatsim setup` installed (decision D33).

It asks before every removal; `--yes` answers yes, `--check` only lists what would go. In this order:
1. the models chatsim uses (removed through Ollama, so Ollama must be running); other models are kept;
2. Ollama itself, only with --ollama, because other programs may use it;
3. the private Python environment `.venv` (cryptography and what it needs);
4. the saved people and this PC's settings, only with --data, after typing DELETE (or with --yes --data).
The code folder stays (a running program cannot delete its own folder): delete it yourself at the end.
Never uses administrator rights: on Linux it shows how to remove Ollama instead of doing it.
"""
from __future__ import annotations

import platform
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import hw
from .catalog import EMBEDDING_ALTERNATIVES
from .llm import OllamaClient, OllamaError, same_model
from .settings import FILE_NAME as SETTINGS_FILE
from .settings import SettingsError, load_settings
from .setup_pc import BLOCKED_HINT, REPO_ROOT, Result, System, ask_yes_no, find_ollama, models_dir, say
from .store import Vault

WINGET_UNINSTALL = ["winget", "uninstall", "--id", "Ollama.Ollama", "--exact"]
OLLAMA_LINUX_REMOVAL = "https://github.com/ollama/ollama/blob/main/docs/linux.md (section Uninstall)"
CONFIRM_WORD = "DELETE"


def size_text(gb: float) -> str:
    return f"{gb * 1000:.0f} MB" if gb < 1 else f"{gb:.1f} GB"


def ask_text(question: str) -> str:
    try:
        return input(question)
    except EOFError:
        return ""


def chatsim_models(tiers: Dict[str, Any], settings: Dict[str, Any]) -> List[str]:
    """The model tags chatsim installs or suggests: every tier's chat model, the embedding models, this PC's choices."""
    tags = [t["chat_model"] for t in tiers.get("tiers", [])]
    tags.append(tiers.get("embedding_model", "qwen3-embedding:0.6b"))
    tags += list(EMBEDDING_ALTERNATIVES)
    tags += [settings[k] for k in ("chat_model", "embedding_model") if settings.get(k)]
    out: List[str] = []
    for tag in tags:
        if not any(same_model(tag, t) for t in out):
            out.append(tag)
    return out


def is_chatsim_model(tag: str, known: List[str]) -> bool:
    return tag.startswith("chatsim-") or any(same_model(tag, k) for k in known)


class PcUninstall:
    def __init__(
        self,
        vault: Vault,
        *,
        repo: Path = REPO_ROOT,
        yes: bool = False,
        check_only: bool = False,
        remove_ollama: bool = False,
        remove_data: bool = False,
        system: Optional[System] = None,
        ask: Callable[[str], bool] = ask_yes_no,
        ask_text: Callable[[str], str] = ask_text,
        out: Callable[[str], None] = say,
        os_name: Optional[str] = None,
        prefix: Optional[str] = None,
        tiers: Optional[Dict[str, Any]] = None,
        client: Optional[OllamaClient] = None,
    ):
        self.vault = vault
        self.repo = Path(repo)
        self.yes = yes
        self.check_only = check_only
        self.remove_ollama = remove_ollama
        self.remove_data = remove_data
        self.system = system or System()
        self.ask = ask
        self.ask_text = ask_text
        self.out = out
        self.os_name = os_name or platform.system()
        self.prefix = Path(prefix or sys.prefix)
        self.tiers = tiers
        self.client = client
        self.results: List[Result] = []

    # ------------------------------------------------------------ helpers
    def add(self, step: str, status: str, detail: str = "") -> Result:
        mark = {"ok": "ok  ", "done": "done", "todo": "TODO", "skipped": "keep", "plan": "plan"}[status]
        self.out(f"[{mark}] {step}: {detail}" if detail else f"[{mark}] {step}")
        result = Result(step, status, detail)
        self.results.append(result)
        return result

    def decide(self, step: str, question: str, action: str) -> bool:
        """True: go ahead. Otherwise records 'plan' (--check) or 'skipped' (the owner said no)."""
        if self.check_only:
            self.add(step, "plan", f"would {action}")
            return False
        if self.yes:
            self.out(f"{question} yes (--yes)")
            return True
        if self.ask(question):
            return True
        self.add(step, "skipped", "kept")
        return False

    # ------------------------------------------------------------ steps
    def step_models(self) -> None:
        try:
            settings = load_settings(self.vault.root)
        except SettingsError as exc:
            self.add("models", "todo", f"{exc} (fix it with chatsim settings, then run uninstall again)")
            return
        client = self.client or OllamaClient(settings["ollama_url"], timeout=60)
        try:
            details = client.model_details()
        except OllamaError:
            self.add("models", "todo", "Ollama does not answer, so its models cannot be removed now. Start Ollama and run "
                                       f"uninstall again (the models are in {models_dir()})")
            return
        known = chatsim_models(self.tiers if self.tiers is not None else hw.load_tiers(), settings)
        mine = [m for m in details if is_chatsim_model(str(m["name"]), known)]
        others = [str(m["name"]) for m in details if m not in mine]
        if not mine:
            self.add("models", "ok", "no model of chatsim is installed")
        for m in mine:
            tag = str(m["name"])
            size = m.get("size")
            gb = size_text(size / 1e9) if isinstance(size, (int, float)) else "size unknown"
            if not self.decide(f"model {tag}", f"Remove the model {tag} ({gb})?", f"remove it ({gb})"):
                continue
            try:
                client.delete(tag)
                self.add(f"model {tag}", "done", f"removed ({gb} freed)")
            except OllamaError as exc:
                self.add(f"model {tag}", "todo", str(exc))
        if others:
            self.out(f"       other models are kept (chatsim does not use them): {', '.join(others)}")

    def step_ollama(self) -> None:
        if not self.remove_ollama:
            self.add("ollama", "skipped", "kept, because other programs may use it (uninstall --ollama removes it too)")
            return
        if find_ollama(self.system, self.os_name) is None:
            self.add("ollama", "ok", "not installed")
            return
        if self.os_name != "Windows":
            self.add("ollama", "todo", "remove it yourself; it needs administrator rights, which chatsim never uses: "
                                       + OLLAMA_LINUX_REMOVAL)
            return
        if not self.system.which("winget"):
            self.add("ollama", "todo", "remove it in Windows Settings > Apps > Installed apps (Ollama)")
            return
        if not self.decide("ollama", "Uninstall Ollama itself (winget uninstall Ollama.Ollama)? Programs that use it "
                                     "stop working.", "uninstall Ollama with winget"):
            return
        rc = self.system.run(WINGET_UNINSTALL)
        if rc == 0:
            self.add("ollama", "done", f"uninstalled; its folder with any other models stays: {models_dir().parent}")
        else:
            self.add("ollama", "todo", f"winget could not uninstall Ollama (exit {rc}); remove it in Windows Settings > "
                                       f"Apps. {BLOCKED_HINT}")

    def step_venv(self) -> None:
        venv = self.repo / ".venv"
        if not self.system.exists(venv):
            self.add("python packages", "ok", "no .venv folder")
            return
        try:
            inside = self.prefix.resolve() == venv.resolve()
        except OSError:
            inside = False
        size = size_text(self.system.size_gb(venv))
        if inside:
            if self.check_only:
                self.add("python packages", "plan", f"would delete .venv ({size}); chatsim.bat uninstall does it, because "
                                                    "it runs with the system Python")
            else:
                self.add("python packages", "todo", "this program runs from .venv, which cannot delete itself: use "
                                                    "chatsim.bat uninstall or python run_chatsim.py uninstall "
                                                    "(they run with the system Python)")
            return
        if not self.decide("python packages", f"Delete the private Python environment .venv ({size}: cryptography "
                                              "and the packages it needs)?", f"delete .venv ({size})"):
            return
        try:
            self.system.remove_tree(venv)
            self.add("python packages", "done", "deleted .venv")
        except OSError as exc:
            self.add("python packages", "todo", f"could not delete .venv ({type(exc).__name__}); close every chatsim "
                                                "window and try again")

    def step_data(self) -> None:
        root = self.vault.root
        persons, settings = root / "persons", root / SETTINGS_FILE
        if not self.system.exists(persons) and not self.system.exists(settings):
            self.add("saved people", "ok", "no saved data")
            return
        n = len(self.vault.list_persons())
        if not self.remove_data:
            self.add("saved people", "skipped", f"kept: {n} saved person(s) and this PC's settings in {root} "
                                                "(uninstall --data deletes them; export packs first to keep a copy)")
            return
        if self.check_only:
            self.add("saved people", "plan", f"would delete {n} saved person(s) and the settings in {root}")
            return
        question = f"Delete ALL {n} saved person(s) and this PC's settings in {root}? This cannot be undone."
        if self.yes:
            self.out(f"{question} yes (--yes --data)")
        elif self.ask_text(f"{question}\nType {CONFIRM_WORD} to delete them (anything else keeps them): ").strip() != CONFIRM_WORD:
            self.add("saved people", "skipped", "kept")
            return
        try:
            if self.system.exists(persons):
                self.system.remove_tree(persons)
            if self.system.exists(settings):
                self.system.remove_file(settings)
            self.add("saved people", "done", f"deleted the saved people and settings in {root}")
        except OSError as exc:
            self.add("saved people", "todo", f"could not delete everything ({type(exc).__name__}); close every chatsim "
                                             "window and try again")

    # ------------------------------------------------------------ all
    def run(self) -> int:
        how = " (--check: nothing is changed)" if self.check_only else " (--yes answers yes to all)" if self.yes else ""
        self.out("chatsim uninstall: removes what setup installed, and asks before every change" + how)
        self.step_models()
        self.step_ollama()
        self.step_venv()
        self.step_data()
        counts = {s: sum(1 for r in self.results if r.status == s) for s in ("ok", "done", "plan", "skipped", "todo")}
        names = {"ok": "nothing to do", "done": "removed", "plan": "would be removed", "skipped": "kept", "todo": "to do"}
        self.out("")
        self.out("summary: " + ", ".join(f"{n} {names[s]}" for s, n in counts.items() if n))
        todo = [r for r in self.results if r.status == "todo"]
        for r in todo:
            self.out(f"  - {r.step}: {r.detail}")
        self.out(f"The code folder stays; delete it yourself when you no longer need it: {self.repo}")
        return 1 if todo else 0
