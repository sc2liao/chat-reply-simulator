"""`chatsim setup`: check this PC, then install and set up what chatsim needs (decision D28).

Run it after cloning the code on a PC, and again at any time (`chatsim.bat setup` on Windows). Every step checks
first and changes something only after the owner answers yes (or with --yes); `--check` changes nothing.

1. Python 3.10 or newer.
2. Device: RAM, NVIDIA GPU, free disk -> tier, chat model, embedding model (config/tiers.json, settings.json).
3. Python packages for optional features (requirements.txt: `cryptography` for packs) in a private environment
   `.venv` inside the code folder: the system Python is not changed and no administrator rights are needed.
   run_chatsim.py and chatsim.bat use `.venv` by themselves.
4. Ollama installed and answering. Windows: install with winget (the official package, for this user);
   elsewhere the official instructions are shown, because they need administrator rights, which chatsim never uses.
5. Models: `ollama pull` this PC's chat model and the shared embedding model.
6. Git (in a clone only): the privacy check before each commit; a warning when commits would carry a real e-mail.
7. The tests.

Rules (AGENTS.md, rule 5): plain Python and plain .bat files, no EXE wrappers, no encoded scripts, never elevate.
When an install fails or is blocked (endpoint protection), setup stops that step and reports; it never tries variants.
Output holds no chat content.
"""
from __future__ import annotations

import os
import platform
import shutil
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from . import hw
from .llm import OllamaClient, OllamaError
from .runtime import Runtime, resolve
from .settings import LOCAL_HOSTS, set_value
from .store import Vault

REPO_ROOT = Path(__file__).resolve().parents[2]
MIN_PYTHON = (3, 10)
NOREPLY_SUFFIX = "@users.noreply.github.com"
WINGET_OLLAMA = ["winget", "install", "--id", "Ollama.Ollama", "--exact",
                 "--accept-source-agreements", "--accept-package-agreements"]
OLLAMA_DOWNLOAD = "https://ollama.com/download"
OLLAMA_LINUX = "curl -fsSL https://ollama.com/install.sh | sh"
DISK_MARGIN_GB = 2.0
BLOCKED_HINT = ("If a security program blocked it, stop here and ask IT (note the command, the message and the time); "
                "do not try other ways.")


@dataclass
class Result:
    step: str
    status: str          # ok | done | todo | skipped
    detail: str = ""


class System:
    """Everything that touches the PC, so tests can replace it."""

    def run(self, cmd: Sequence[str], cwd: Optional[Path] = None) -> int:
        """Run a command with its output shown (progress of pip, winget, ollama pull). -1 if it cannot start."""
        try:
            return subprocess.run([str(c) for c in cmd], cwd=cwd).returncode
        except OSError as exc:
            print(f"  cannot start {cmd[0]}: {exc}")
            return -1

    def capture(self, cmd: Sequence[str], cwd: Optional[Path] = None, timeout: float = 60) -> Tuple[int, str]:
        try:
            p = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, timeout=timeout)
            return p.returncode, (p.stdout or "").strip()
        except (OSError, subprocess.SubprocessError):
            return -1, ""

    def start(self, cmd: Sequence[str]) -> None:
        """Start a program that keeps running after setup ends (the Ollama app)."""
        flags = 0
        if os.name == "nt":
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
        subprocess.Popen([str(c) for c in cmd], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=flags, start_new_session=os.name != "nt")

    def which(self, name: str) -> Optional[str]:
        return shutil.which(name)

    def exists(self, path: Path) -> bool:
        return Path(path).exists()

    def free_gb(self, path: Path) -> Optional[float]:
        p = Path(path)
        while not p.exists() and p.parent != p:
            p = p.parent
        try:
            return round(shutil.disk_usage(p).free / 1024 ** 3, 1)
        except OSError:
            return None

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def size_gb(self, path: Path) -> float:
        """Size of a folder and everything in it (for the uninstall questions)."""
        total = 0
        for root, _dirs, files in os.walk(path):
            for name in files:
                try:
                    total += os.lstat(os.path.join(root, name)).st_size
                except OSError:
                    pass
        return total / 1e9

    def remove_tree(self, path: Path) -> None:
        """Delete a folder and everything in it, read-only files too."""
        def retry(func, p, _exc):
            os.chmod(p, stat.S_IWRITE)
            func(p)
        if sys.version_info >= (3, 12):
            shutil.rmtree(path, onexc=retry)
        else:
            shutil.rmtree(path, onerror=retry)

    def remove_file(self, path: Path) -> None:
        Path(path).unlink()


def say(text: str) -> None:
    print(text, flush=True)      # flushed, so the lines stay in order with the output of pip, winget and ollama


def ask_yes_no(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def read_requirements(path: Path) -> List[Tuple[str, str]]:
    """[(name, version)] from lines "name==version  # comment"."""
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if "==" in line:
            name, version = line.split("==", 1)
            out.append((name.strip(), version.strip()))
    return out


def find_ollama(system: "System", os_name: str) -> Optional[str]:
    """The ollama program: on PATH, or where the Windows installer puts it for this user."""
    found = system.which("ollama")
    if found:
        return found
    if os_name == "Windows":
        p = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Programs" / "Ollama" / "ollama.exe"
        if system.exists(p):
            return str(p)
    return None


def ollama_start_command(system: "System", exe: str, os_name: str) -> List[str]:
    """How to start Ollama: the tray app on Windows (as the installer sets it up), else `ollama serve`."""
    app = Path(exe).with_name("ollama app.exe")
    return [str(app)] if os_name == "Windows" and system.exists(app) else [exe, "serve"]


def models_dir() -> Path:
    return Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")


class PcSetup:
    def __init__(
        self,
        vault: Vault,
        *,
        repo: Path = REPO_ROOT,
        yes: bool = False,
        check_only: bool = False,
        model: Optional[str] = None,
        pull_models: bool = True,
        run_tests: bool = True,
        system: Optional[System] = None,
        ask: Callable[[str], bool] = ask_yes_no,
        out: Callable[[str], None] = say,
        hardware=None,
        tiers=None,
        os_name: Optional[str] = None,
        python: Optional[str] = None,
        wait_seconds: int = 30,
    ):
        self.vault = vault
        self.repo = Path(repo)
        self.yes = yes
        self.check_only = check_only
        self.model = model
        self.pull_models = pull_models
        self.run_tests = run_tests and not check_only
        self.system = system or System()
        self.ask = ask
        self.out = out
        self.hardware = hardware
        self.tiers = tiers
        self.os_name = os_name or platform.system()
        self.python = python or sys.executable
        self.wait_seconds = wait_seconds
        self.results: List[Result] = []

    # ------------------------------------------------------------ helpers
    def add(self, step: str, status: str, detail: str = "") -> Result:
        mark = {"ok": "ok  ", "done": "done", "todo": "TODO", "skipped": "skip"}[status]
        self.out(f"[{mark}] {step}: {detail}" if detail else f"[{mark}] {step}")
        result = Result(step, status, detail)
        self.results.append(result)
        return result

    def confirm(self, question: str) -> bool:
        if self.check_only:
            return False
        if self.yes:
            self.out(f"{question} yes (--yes)")
            return True
        return self.ask(question)

    def would(self, action: str) -> str:
        return f"would {action} (run setup without --check)" if self.check_only else f"not done: {action}"

    def venv_python(self) -> Path:
        rel = Path("Scripts", "python.exe") if self.os_name == "Windows" else Path("bin", "python")
        return self.repo / ".venv" / rel

    # ------------------------------------------------------------ steps
    def step_python(self) -> bool:
        v = sys.version_info
        if tuple(v[:2]) >= MIN_PYTHON:
            self.add("python", "ok", f"Python {v.major}.{v.minor}.{v.micro}")
            return True
        self.add("python", "todo", f"Python {v.major}.{v.minor} is too old: install 3.10 or newer (python.org)")
        return False

    def step_device(self) -> Runtime:
        if self.model and not self.check_only:
            set_value(self.vault.root, "chat_model", self.model)
            self.add("chat model fixed", "done", f"{self.model} is now this PC's chat model (chatsim settings chat_model --unset undoes it)")
        if self.tiers is None:
            self.tiers = hw.load_tiers()
        rt = resolve(self.vault, model=self.model, hardware=self.hardware, tiers=self.tiers)
        h = rt.hardware
        gpus = ", ".join(f"{g['name']} {g['vram_gb']:g} GB" for g in h["gpus"]) or "none"
        ram = f"{h['ram_gb']:g} GB" if h.get("ram_gb") else "unknown"
        self.out(f"device: {h['os']}, RAM {ram}, NVIDIA GPU: {gpus}")
        self.out(f"tier {rt.tier['name']} ({rt.tier['reason']}): chat model {rt.chat_model}, "
                 f"embedding model {rt.embedding_model}, {rt.examples} examples per reply")
        if not h["gpus"]:
            self.out("note: no NVIDIA GPU, so the models run on the CPU: replies take seconds, and training "
                     "(fine-tuning) is not practical on this PC.")
        need = sum(gb for gb in self.download_sizes(rt).values() if gb)
        free = self.system.free_gb(models_dir())
        if free is None:
            self.add("device", "ok", "free disk space unknown")
        elif free < need + DISK_MARGIN_GB:
            self.add("device", "todo", f"only {free:g} GB free where Ollama keeps models ({models_dir()}); "
                                       f"the models need about {need:g} GB")
        else:
            self.add("device", "ok", f"{free:g} GB free for models (they need about {need:g} GB)")
        return rt

    def download_sizes(self, rt: Runtime) -> dict:
        """Approximate download size in GB per model tag, from config/tiers.json (None if unknown)."""
        chat = rt.tier.get("download_gb") if rt.chat_model == rt.tier.get("chat_model") else None
        return {rt.chat_model: chat, rt.embedding_model: (self.tiers or {}).get("embedding_download_gb")}

    def step_packages(self) -> None:
        reqs = read_requirements(self.repo / "requirements.txt")
        if not reqs:
            self.add("python packages", "skipped", "requirements.txt lists nothing")
            return
        wanted = ", ".join(f"{n} {v}" for n, v in reqs)
        vpy = self.venv_python()
        if not self.system.exists(vpy):
            if not self.confirm("Create a private Python environment in .venv inside the code folder "
                                "(the system Python is not changed)?"):
                self.add("python packages", "todo", self.would(f"create .venv and install {wanted} (needed for packs)"))
                return
            rc = self.system.run([self.python, "-m", "venv", str(self.repo / ".venv")])
            if rc != 0 or not self.system.exists(vpy):
                self.add("python packages", "todo", "creating .venv failed (on Debian/Ubuntu install python3-venv). "
                                                    + BLOCKED_HINT)
                return
            self.out("created .venv")
        missing = [(n, v) for n, v in reqs if self.installed_version(vpy, n) != v]
        if not missing:
            self.add("python packages", "ok", f"{wanted} in .venv")
            return
        todo = ", ".join(f"{n} {v}" for n, v in missing)
        if not self.confirm(f"Install {todo} into .venv (from the Python Package Index)?"):
            self.add("python packages", "todo", self.would(f"install {todo} into .venv (needed for packs)"))
            return
        rc = self.system.run([str(vpy), "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
                              "-r", str(self.repo / "requirements.txt")])
        still = [n for n, v in missing if self.installed_version(vpy, n) != v]
        if rc != 0 or still:
            self.add("python packages", "todo", f"pip could not install {', '.join(still) or todo} (exit {rc}). " + BLOCKED_HINT)
        else:
            self.add("python packages", "done", f"installed {todo} into .venv")

    def installed_version(self, vpy: Path, name: str) -> Optional[str]:
        rc, out = self.system.capture([str(vpy), "-c",
                                       "import importlib.metadata as m, sys; print(m.version(sys.argv[1]))", name])
        return out if rc == 0 and out else None

    def find_ollama(self) -> Optional[str]:
        return find_ollama(self.system, self.os_name)

    def ollama_version(self, client: OllamaClient) -> Optional[str]:
        try:
            return client.version()
        except OllamaError:
            return None

    def wait_for_ollama(self, client: OllamaClient) -> Optional[str]:
        for _ in range(self.wait_seconds):
            version = self.ollama_version(client)
            if version:
                return version
            self.system.sleep(1)
        return None

    def step_ollama(self, rt: Runtime) -> bool:
        client = rt.client
        version = self.ollama_version(client)
        if version:
            self.add("ollama", "ok", f"answers at {client.base_url} (version {version})")
            return True
        if urlparse(client.base_url).hostname not in LOCAL_HOSTS:
            self.add("ollama", "todo", f"no answer at {client.base_url} (another machine, set in chatsim settings)")
            return False
        exe = self.find_ollama()
        if exe is None:
            if self.os_name == "Windows" and self.system.which("winget"):
                if not self.confirm("Install Ollama with winget (the official package Ollama.Ollama, for this user only)?"):
                    self.add("ollama", "todo", self.would(f"install Ollama with winget (or yourself from {OLLAMA_DOWNLOAD})"))
                    return False
                rc = self.system.run(WINGET_OLLAMA)
                exe = self.find_ollama()
                if rc != 0 and exe is None:
                    self.add("ollama", "todo", f"winget could not install Ollama (exit {rc}). {BLOCKED_HINT} "
                                               f"Otherwise install it from {OLLAMA_DOWNLOAD}.")
                    return False
                version = self.wait_for_ollama(client)     # the installer starts the Ollama app by itself
                if version:
                    self.add("ollama", "done", f"installed; answers at {client.base_url} (version {version})")
                    return True
            else:
                how = OLLAMA_LINUX if self.os_name == "Linux" else OLLAMA_DOWNLOAD
                self.add("ollama", "todo", f"not installed. Install it yourself: {how} "
                                           "(it needs administrator rights, which chatsim never uses)")
                return False
        if exe is None:
            self.add("ollama", "todo", f"installed but not found; start the Ollama app ({OLLAMA_DOWNLOAD})")
            return False
        cmd = ollama_start_command(self.system, exe, self.os_name)
        if not self.confirm("Ollama is installed but not running. Start it now?"):
            self.add("ollama", "todo", self.would("start Ollama (the Ollama app, or `ollama serve`)"))
            return False
        self.system.start(cmd)
        version = self.wait_for_ollama(client)
        if version:
            self.add("ollama", "done", f"started; answers at {client.base_url} (version {version})")
            return True
        self.add("ollama", "todo", f"started, but no answer within {self.wait_seconds} s. {BLOCKED_HINT}")
        return False

    def step_models(self, rt: Runtime) -> None:
        if not self.pull_models:
            self.add("models", "skipped", "--no-models")
            return
        try:
            models = rt.client.list_models()
        except OllamaError as exc:
            self.add("models", "todo", str(exc))
            return
        exe = self.find_ollama() or "ollama"
        sizes = self.download_sizes(rt)
        for purpose, tag in (("chat model", rt.chat_model), ("embedding model", rt.embedding_model)):
            if rt.client.has_model(tag, models):
                self.add(purpose, "ok", f"{tag} installed")
                continue
            size = f" (about {sizes[tag]:g} GB)" if sizes.get(tag) else ""
            if not self.confirm(f"Download the {purpose} {tag} with Ollama{size}?"):
                self.add(purpose, "todo", self.would(f"download it: ollama pull {tag}"))
                continue
            rc = self.system.run([exe, "pull", tag])
            try:
                ok = rt.client.has_model(tag)
            except OllamaError:
                ok = False
            if ok:
                self.add(purpose, "done", f"downloaded {tag}")
            else:
                self.add(purpose, "todo", f"ollama pull {tag} failed (exit {rc}); check the network and run it again")

    def step_git(self) -> None:
        if not self.system.exists(self.repo / ".git") or not self.system.which("git"):
            self.add("git", "skipped", "not a git clone")
            return
        _, hooks = self.system.capture(["git", "-C", str(self.repo), "config", "core.hooksPath"])
        if hooks == ".githooks":
            self.add("git privacy check", "ok", "runs before each commit")
        elif self.confirm("Turn on the privacy check that runs before each commit (git config core.hooksPath .githooks)?"):
            rc = self.system.run(["git", "-C", str(self.repo), "config", "core.hooksPath", ".githooks"])
            self.add("git privacy check", "done" if rc == 0 else "todo", "turned on" if rc == 0 else "git config failed")
        else:
            self.add("git privacy check", "todo", self.would("git config core.hooksPath .githooks"))
        _, email = self.system.capture(["git", "-C", str(self.repo), "config", "user.email"])
        if email and not email.lower().endswith(NOREPLY_SUFFIX):
            self.add("git e-mail", "todo", "commits from this clone would show an e-mail address that is not a GitHub "
                                           "noreply address, and the repository is public: see docs/NEW_PC.md")
        elif email:
            self.add("git e-mail", "ok", "GitHub noreply address")
        else:
            self.add("git e-mail", "ok", "not set (only needed to commit; see docs/NEW_PC.md)")

    def step_tests(self) -> None:
        if not self.run_tests:
            self.add("tests", "skipped", "--check" if self.check_only else "--skip-tests")
            return
        vpy = self.venv_python()
        py = str(vpy) if self.system.exists(vpy) else self.python
        self.out("running the tests (about 20 s)...")
        rc = self.system.run([py, "-m", "unittest", "discover", "-s", "tests", "-q"], cwd=self.repo)
        self.add("tests", "ok" if rc == 0 else "todo", "all passed" if rc == 0 else "some tests failed (see above)")

    # ------------------------------------------------------------ all
    def run(self) -> int:
        self.out("chatsim setup: checks this PC and asks before every change"
                 + (" (--check: nothing is changed)" if self.check_only else " (--yes answers yes to all)" if self.yes else ""))
        if self.step_python():
            rt = self.step_device()
            self.step_packages()
            if self.step_ollama(rt):
                self.step_models(rt)
            self.step_git()
            self.step_tests()
        todo = [r for r in self.results if r.status == "todo"]
        counts = {s: sum(1 for r in self.results if r.status == s) for s in ("ok", "done", "todo", "skipped")}
        self.out("")
        self.out("summary: " + ", ".join(f"{n} {s}" for s, n in counts.items() if n))
        if todo:
            self.out("still to do:")
            for r in todo:
                self.out(f"  - {r.step}: {r.detail}")
            return 1
        self.out("ready. Next: open the window (double-click chatsim.bat, or chatsim gui) and click Import chat…; "
                 "in a terminal: chatsim import FILE --me \"YOUR NAME\", then chatsim chat PERSON")
        return 0
