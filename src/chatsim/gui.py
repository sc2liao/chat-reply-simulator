"""Desktop window (decision D32): `chatsim gui`, or double-click chatsim.bat on Windows.

Tkinter is part of Python, so the window needs no extra package and works the same on Windows and Linux.
Everything in one window: saved people, import, the example index, the chat itself, switching the chat model
while the program runs, downloading and removing models (D34), settings and packs. Work that takes time (model
calls, import, indexing, downloads) runs in background threads; only the main thread touches the widgets, so
results come back through a queue. The window shows chat text by design (the owner reads it); nothing is written
to a console or a log file, and conversations are kept in memory only.
"""
from __future__ import annotations

import gc
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable, Dict, List, Optional, Sequence

from . import __version__
from .app import SETTING_CHOICES, SETTING_GROUPS, Core, MissingModelError, disk_free_gb
from .catalog import ModelEntry
from .importers import ImporterError
from .importing import FORMAT_NAMES
from .llm import OllamaError, same_model
from .pack import MIN_PASSPHRASE, PackError
from .runtime import SetupError, uses_index
from .settings import SettingsError
from .setup_pc import models_dir
from .store import NOTE_MAX, StoreError, Vault, slugify

SAFE_ERRORS = (ImporterError, OllamaError, PackError, SettingsError, SetupError, StoreError, OSError, ValueError)

CHAT_BG = "#EEF1F5"
BUBBLE = {"left": ("#FFFFFF", "#D6DAE1"), "right": ("#CDEFBA", "#B2DC9B")}
TEXT_COLOR = "#14171C"
MUTED = "#687080"
ERROR_COLOR = "#B42318"
FONT_FAMILIES = ("Microsoft JhengHei UI", "Microsoft JhengHei", "Noto Sans CJK TC", "Noto Sans TC",
                 "Source Han Sans TC", "PingFang TC", "Segoe UI")
SEARCH_TEXT = {"ready": "by meaning", "rebuild": "rebuild", "": "by words"}

# Tk objects must be freed by the main thread. A background thread that finishes after the window closed could
# otherwise drop the last reference to the window and Python would stop with "Tcl_AsyncDelete". So the window
# objects stay referenced here until the program ends.
_OPEN_WINDOWS: List[Any] = []

HELP_TEXT = """How to use chatsim

1. Import a chat. Click "Import chat…" and choose the export file: LINE (PC or phone), Telegram (result.json)
   or WhatsApp. In LINE for PC: open the chat, use the menu at the top right and choose "Save chat" (scroll up
   first, so older messages are included). The import window says how to export from the other apps.
   Say which name is you, then click Import.

2. Build the example index (the import offers it). The program then finds past conversations with a
   similar meaning, so replies fit better. The "Search" column shows "by meaning" when the index is ready,
   "by words" without it.

3. Choose the person on the left and type.
   Simulate them: you write as yourself; the program answers the way the person would.
   Suggest my reply: you type or paste what the person wrote; the program suggests your answer.
   Enter sends. Shift+Enter starts a new bubble. "Another reply" tries again, with a little more variety.
   Right-click a bubble, or click "Copy reply", to copy it. You send it yourself: chatsim never sends anything.

4. Faster or better replies. Choose a model at the top right: bigger models write better replies but are slower.
   "Models…" shows which models suit this PC, downloads new ones and removes old ones.
   Settings changes the number of examples, the variety of replies and how much of the PC the model may use.

5. A note about the person (Person > Note about this person…): who they are to you, their age, how they
   usually talk. It goes into every prompt, so the replies fit better. The prompt also says the date and time.

6. Ask about a chat (Person > Ask about this chat…): "When did we go to Tainan?" The chat model answers from
   the parts of the chat that match the question, and shows them. Person > Statistics… shows the numbers.

Conversations are not saved. The saved people stay in this PC's data folder (File > Open the data folder).
To take a person to another PC: File > Export person to a pack, then File > Import a person pack there.
"""


def side_of(role: str) -> str:
    return "right" if role == "me" else "left"


def set_dpi_awareness() -> None:
    """Sharp text on Windows screens with scaling (otherwise Windows stretches a blurry bitmap)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _round_rect(c: tk.Canvas, x1: float, y1: float, x2: float, y2: float, r: float, **kw: Any) -> int:
    r = min(r, (x2 - x1) / 2, (y2 - y1) / 2)
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, splinesteps=12, **kw)


class ChatView(ttk.Frame):
    """The conversation as bubbles on a canvas: the person on the left, the owner on the right."""

    def __init__(self, master: tk.Misc, app: "App"):
        super().__init__(master)
        self.app = app
        self.canvas = tk.Canvas(self, background=CHAT_BG, highlightthickness=0, borderwidth=0,
                                yscrollincrement=app.px(20))
        bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.items: List[Dict[str, Any]] = []      # kind: bubble | label | note | typing
        self.y = 0
        self.width = 0
        self.canvas.bind("<Configure>", self._resized)
        self.canvas.bind("<Enter>", lambda e: self._wheel(True))
        self.canvas.bind("<Leave>", lambda e: self._wheel(False))
        self.canvas.tag_bind("bubble", "<Button-3>", self._menu)
        self.canvas.tag_bind("bubble", "<Double-Button-1>", self._copy_current)
        self.menu = tk.Menu(self, tearoff=0)
        self.menu.add_command(label="Copy this bubble", command=lambda: self._copy(self._menu_item, whole=False))
        self.menu.add_command(label="Copy the whole reply", command=lambda: self._copy(self._menu_item, whole=True))
        self._menu_item: Optional[int] = None

    # ------------------------------------------------------------ content
    def clear(self) -> None:
        self.items = []
        self.redraw()

    def add_bubble(self, side: str, text: str, group: int, label: Optional[str] = None) -> None:
        if label:
            self._add({"kind": "label", "side": side, "text": label, "group": group})
        self._add({"kind": "bubble", "side": side, "text": text, "group": group})

    def add_note(self, text: str, error: bool = False) -> None:
        self._add({"kind": "note", "side": "center", "text": text, "group": None, "error": error})

    def show_typing(self, side: str, text: str = "…") -> None:
        self.remove_typing()
        self._add({"kind": "typing", "side": side, "text": text, "group": None})

    def remove_typing(self) -> None:
        if any(i["kind"] == "typing" for i in self.items):
            self.items = [i for i in self.items if i["kind"] != "typing"]
            self.redraw()

    def remove_group(self, group: int) -> None:
        self.items = [i for i in self.items if i.get("group") != group]
        self.redraw()

    def group_text(self, group: Optional[int]) -> str:
        return "\n".join(i["text"] for i in self.items if i["kind"] == "bubble" and i.get("group") == group)

    def bubbles(self) -> List[tuple]:
        return [(i["side"], i["text"]) for i in self.items if i["kind"] == "bubble"]

    def notes(self) -> List[str]:
        return [i["text"] for i in self.items if i["kind"] == "note"]

    # ------------------------------------------------------------ drawing
    def _add(self, item: Dict[str, Any]) -> None:
        self.items.append(item)
        self._draw(len(self.items) - 1)
        self._finish()

    def redraw(self) -> None:
        self.canvas.delete("all")
        self.y = self.app.px(12)
        for n in range(len(self.items)):
            self._draw(n)
        self._finish()

    def _draw(self, index: int) -> None:
        item, c, px = self.items[index], self.canvas, self.app.px
        width = max(self.canvas.winfo_width(), px(320))
        margin = px(14)
        kind = item["kind"]
        if kind == "note":
            tid = c.create_text(width // 2, self.y + px(4), text=item["text"], width=width - 4 * margin, anchor="n",
                                justify="center", font=self.app.f_small, fill=ERROR_COLOR if item.get("error") else MUTED)
            self.y = c.bbox(tid)[3] + px(10)
            return
        if kind == "label":
            self.y += px(4)
            left = item["side"] == "left"
            tid = c.create_text(margin + px(4) if left else width - margin - px(4), self.y, text=item["text"],
                                anchor="nw" if left else "ne", font=self.app.f_small, fill=MUTED)
            self.y = c.bbox(tid)[3] + px(2)
            return
        fill, line = BUBBLE["right" if item["side"] == "right" else "left"]
        maxw = int(min(width * 0.7, px(560)))
        padx, pady = px(11), px(7)
        tags = ("bubble", f"i{index}") if kind == "bubble" else ()
        tid = c.create_text(0, 0, text=item["text"], anchor="nw", width=maxw - 2 * padx, font=self.app.f_chat,
                            fill=MUTED if kind == "typing" else TEXT_COLOR, tags=tags)
        x1, y1, x2, y2 = c.bbox(tid)
        bw, bh = (x2 - x1) + 2 * padx, (y2 - y1) + 2 * pady
        bx = margin if item["side"] == "left" else width - margin - bw
        c.coords(tid, bx + padx, self.y + pady)
        rid = _round_rect(c, bx, self.y, bx + bw, self.y + bh, px(14), fill=fill, outline=line, tags=tags)
        c.tag_lower(rid, tid)
        self.y += bh + px(5)

    def _finish(self) -> None:
        height = max(self.y + self.app.px(12), self.canvas.winfo_height())
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), height))
        self.canvas.yview_moveto(1.0)

    def _resized(self, event: tk.Event) -> None:
        if event.width != self.width:
            self.width = event.width
            self.redraw()

    def _wheel(self, on: bool) -> None:
        if on:
            self.canvas.bind_all("<MouseWheel>", self._on_wheel)
            self.canvas.bind_all("<Button-4>", lambda e: self.canvas.yview_scroll(-2, "units"))
            self.canvas.bind_all("<Button-5>", lambda e: self.canvas.yview_scroll(2, "units"))
        else:
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.canvas.unbind_all(seq)

    def _on_wheel(self, event: tk.Event) -> None:
        steps = int(-event.delta / 120) * 2 or (-1 if event.delta > 0 else 1)
        self.canvas.yview_scroll(steps, "units")

    # ------------------------------------------------------------ copy
    def _item_at_pointer(self) -> Optional[int]:
        current = self.canvas.find_withtag("current")
        for tag in self.canvas.gettags(current[0]) if current else ():
            if tag.startswith("i") and tag[1:].isdigit():
                return int(tag[1:])
        return None

    def _menu(self, event: tk.Event) -> None:
        self._menu_item = self._item_at_pointer()
        if self._menu_item is not None:
            self.menu.tk_popup(event.x_root, event.y_root)

    def _copy_current(self, event: tk.Event) -> None:
        self._copy(self._item_at_pointer(), whole=False)

    def _copy(self, index: Optional[int], whole: bool) -> None:
        if index is None or index >= len(self.items):
            return
        item = self.items[index]
        self.app.copy_text(self.group_text(item["group"]) if whole else item["text"])


class App:
    """The main window. `core` and `start=False` are for tests."""

    def __init__(self, root: tk.Tk, vault: Vault, model: Optional[str] = None, examples: Optional[int] = None,
                 retrieval: str = "auto", core: Optional[Core] = None, start: bool = True,
                 import_file: Optional[Path] = None):
        self.root = root
        self.vault = vault
        self.import_file = import_file    # an export dropped onto chatsim.bat: the import opens with it when ready
        self.dropped_import: Optional["ImportDialog"] = None
        self.q: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self.alive = True
        self.threads: List[threading.Thread] = []     # background work (see run_bg)
        self.core: Optional[Core] = None
        self.conv = None
        self.person = None
        self.notes: List[str] = []
        self.conv_id = 0
        self.busy = ""                    # what runs now: "" (nothing), "reply", "index", "download", ...
        self.index_stop = threading.Event()    # Pause: the index build stops after its current batch (D45)
        self.index_queue: List[str] = []       # people whose unfinished index goes on next (resume at start)
        self._resume_job = ""
        self.last_group: Optional[int] = None
        self.group_seq = 0
        self.speeds: Dict[str, float] = {}     # measured tokens per second per chat model
        self.loaded: set = set()               # chat models that answered in this run (already in memory)
        self.installed_chat: List[str] = []
        self.persons: List[Dict[str, Any]] = []
        self.overview: Dict[str, Any] = {}
        self._warned_missing = False
        self._style()
        self._build()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.report_callback_exception = self._callback_error
        self._pump_job = root.after(40, self._pump)
        if core is not None:
            self._core_ready(core)
        elif start:
            self.set_status("Starting: checking this PC and Ollama…")
            self.run_bg(lambda: Core(vault, model=model, examples=examples, retrieval=retrieval),
                        done=self._core_ready, fail=self._core_failed)

    # ------------------------------------------------------------ helpers
    def px(self, n: float) -> int:
        return int(round(n * self.scale))

    def run_bg(self, work: Callable[[], Any], done: Optional[Callable[[Any], None]] = None,
               fail: Optional[Callable[[BaseException], None]] = None) -> None:
        """Run `work` in a background thread; `done(result)` or `fail(error)` then run in the main thread."""
        def target() -> None:
            try:
                result = work()
            except Exception as exc:          # shown to the owner, never lost
                # Bound as a default value: Python deletes `exc` when the except block ends.
                self.post(lambda e=exc: (fail or self.show_error)(e))
                return
            if done is not None:
                self.post(lambda: done(result))
        thread = threading.Thread(target=target, daemon=True)
        self.threads = [t for t in self.threads if t.is_alive()] + [thread]
        thread.start()

    def wait_for_work(self, timeout: float) -> None:
        """Wait until the background work has finished (used before a window is destroyed in tests)."""
        end = time.monotonic() + timeout
        for thread in list(self.threads):
            thread.join(max(0.0, end - time.monotonic()))

    def post(self, fn: Callable[[], None]) -> None:
        self.q.put(fn)

    def _pump(self) -> None:
        while True:
            try:
                fn = self.q.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception as exc:
                self.show_error(exc)
        if self.alive:
            self._pump_job = self.root.after(40, self._pump)

    def stop(self) -> None:
        """Stop the queue pump before the window is destroyed (no timer may fire into a destroyed window)."""
        self.alive = False
        for job in (self._pump_job, self._resume_job):
            if job:
                try:
                    self.root.after_cancel(job)
                except (tk.TclError, ValueError):
                    pass

    def show_error(self, exc: BaseException, parent: Optional[tk.Misc] = None) -> None:
        text = str(exc) if isinstance(exc, SAFE_ERRORS) else f"Something went wrong ({type(exc).__name__}): {exc}"
        if not self.alive:
            return
        try:
            if parent is None or not parent.winfo_exists():
                parent = self.root
        except tk.TclError:
            parent = self.root
        messagebox.showerror("chatsim", text, parent=parent)

    def model_values(self) -> List[str]:
        """The models in the model box (splitlist: Tk may return one value as a plain string)."""
        return list(self.root.tk.splitlist(self.model_box.cget("values")))

    def _callback_error(self, exc_type: type, exc: BaseException, tb: Any) -> None:
        self.show_error(exc)

    def set_status(self, text: str, error: bool = False) -> None:
        self.status.configure(text=text, style="Error.TLabel" if error else "TLabel")

    def set_activity(self, text: str) -> None:
        self.activity.configure(text=text)

    def set_busy(self, kind: str, text: str = "") -> None:
        self.busy = kind
        self.set_activity(text or ("" if kind else "Ready"))
        self.update_controls()
        if not kind and self.index_queue:
            self.root.after_idle(self._next_index)

    def show_progress(self, done: int, total: int, text: str = "") -> None:
        if not self.progress.winfo_ismapped():
            self.progress.pack(side="right", padx=(self.px(8), 0))
        self.progress.configure(maximum=max(total, 1), value=min(done, max(total, 1)))
        if text:
            self.set_activity(text)

    def hide_progress(self) -> None:
        self.progress.pack_forget()
        self.b_pause.pack_forget()

    def copy_text(self, text: str) -> None:
        if not text:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.set_activity("Copied: paste it in LINE yourself")

    def selected_pid(self) -> Optional[str]:
        sel = self.people.selection()
        return sel[0] if sel else None

    def name(self) -> str:
        """The saved chat's name: the other person, or the group."""
        if self.person is None:
            return ""
        return self.person.meta.get("display_name") or self.person.pid

    def them_name(self) -> str:
        """The one simulated: the other person, or the chosen member of a group."""
        if self.person is not None and self.person.is_group and self.person.member:
            return self.person.member
        return self.name()

    def label(self, role: str, generated: bool) -> str:
        if role == "them":
            return self.them_name() + (" (simulated)" if generated else "")
        return "Me (suggestion)" if generated else "Me"

    def mode_hint(self) -> str:
        if self.conv is None:
            return ""
        who = self.them_name()
        where = f" in the group {self.name()} (choose another member in the box at the top)" \
            if self.person is not None and self.person.is_group else ""
        if self.conv.mode == "them":
            return (f"Simulating {who}{where}: you type as yourself, and the program answers the way {who} would. "
                    "Nothing is sent to anyone.")
        return (f"Suggesting your reply{where}: type or paste what {who} wrote, and the program suggests your answer. "
                "Nothing is sent to anyone.")

    def new_group(self) -> int:
        self.group_seq += 1
        return self.group_seq

    # ------------------------------------------------------------ look and layout
    def _style(self) -> None:
        self.scale = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
        families = set(tkfont.families(self.root))
        family = next((f for f in FONT_FAMILIES if f in families), tkfont.nametofont("TkDefaultFont").actual("family"))
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
            try:
                tkfont.nametofont(name).configure(family=family, size=10)
            except tk.TclError:
                pass
        self.f_chat = tkfont.Font(root=self.root, family=family, size=11)
        self.f_small = tkfont.Font(root=self.root, family=family, size=9)
        self.f_title = tkfont.Font(root=self.root, family=family, size=13, weight="bold")
        self.f_bold = tkfont.Font(root=self.root, family=family, size=10, weight="bold")
        style = ttk.Style(self.root)
        style.configure("Treeview", rowheight=int(self.f_chat.metrics("linespace") * 1.45))
        style.configure("Treeview.Heading", font=self.f_bold)
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Small.TLabel", foreground=MUTED, font=self.f_small)
        style.configure("Title.TLabel", font=self.f_title)
        style.configure("Bold.TLabel", font=self.f_bold)
        style.configure("Error.TLabel", foreground=ERROR_COLOR)

    def _build(self) -> None:
        r, px = self.root, self.px
        r.title("chatsim")
        r.geometry(f"{px(1060)}x{px(700)}")
        r.minsize(px(800), px(520))
        self._menus()

        bar = ttk.Frame(r, padding=(px(10), px(3)))
        bar.pack(side="bottom", fill="x")
        ttk.Separator(r, orient="horizontal").pack(side="bottom", fill="x")
        self.status = ttk.Label(bar, text="")
        self.status.pack(side="left")
        self.b_start = ttk.Button(bar, text="Start Ollama", command=self.start_ollama)
        self.progress = ttk.Progressbar(bar, mode="determinate", length=px(160))
        self.b_pause = ttk.Button(bar, text="Pause", command=self.pause_index)     # shown while an index is built (D45)

        main = ttk.PanedWindow(r, orient="horizontal")
        main.pack(fill="both", expand=True)
        left = ttk.Frame(main, padding=(px(10), px(10), px(6), px(8)))
        right = ttk.Frame(main, padding=(px(6), px(10), px(10), px(8)))
        main.add(left, weight=0)
        main.add(right, weight=1)

        ttk.Label(left, text="People", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        self.people = ttk.Treeview(left, columns=("messages", "search"), show="tree headings", selectmode="browse")
        self.people.heading("#0", text="Name", anchor="w")
        self.people.heading("messages", text="Messages")
        self.people.heading("search", text="Search")
        self.people.column("#0", width=px(130), minwidth=px(80))
        self.people.column("messages", width=px(74), anchor="e", stretch=False)
        self.people.column("search", width=px(84), anchor="center", stretch=False)
        self.people.grid(row=1, column=0, sticky="nsew", pady=(px(6), px(4)))
        self.people.bind("<<TreeviewSelect>>", self._person_selected)
        self.person_info = ttk.Label(left, text="", style="Small.TLabel", wraplength=px(280), justify="left")
        self.person_info.grid(row=2, column=0, sticky="w")
        buttons = ttk.Frame(left)
        buttons.grid(row=3, column=0, sticky="ew", pady=(px(8), 0))
        self.b_import = ttk.Button(buttons, text="Import chat…", command=self.open_import)
        self.b_index = ttk.Button(buttons, text="Build index", command=self.build_index)
        self.b_remove = ttk.Button(buttons, text="Remove…", command=self.remove_person)
        for i, b in enumerate((self.b_import, self.b_index, self.b_remove)):
            b.grid(row=0, column=i, sticky="ew", padx=(0, px(4) if i < 2 else 0))
            buttons.columnconfigure(i, weight=1)
        left.rowconfigure(1, weight=1)
        left.columnconfigure(0, weight=1)

        head = ttk.Frame(right)
        head.grid(row=0, column=0, sticky="ew", pady=(0, px(8)))
        self.title = ttk.Label(head, text="Choose a person", style="Title.TLabel")
        self.title.pack(side="left")
        self.member_frame = ttk.Frame(head)             # shown for group chats only
        ttk.Label(self.member_frame, text="Member:").pack(side="left", padx=(px(12), px(4)))
        self.member_var = tk.StringVar()
        self.member_box = ttk.Combobox(self.member_frame, textvariable=self.member_var, state="readonly", width=16)
        self.member_box.pack(side="left")
        self.member_box.bind("<<ComboboxSelected>>", lambda e: self._member_changed())
        self.mode_var = tk.StringVar(value="them")
        self.r_them = ttk.Radiobutton(head, text="Simulate them", value="them", variable=self.mode_var,
                                      command=self._mode_changed, style="Toolbutton")
        self.r_me = ttk.Radiobutton(head, text="Suggest my reply", value="me", variable=self.mode_var,
                                    command=self._mode_changed, style="Toolbutton")
        self.r_them.pack(side="left", padx=(px(16), 0))
        self.r_me.pack(side="left")
        self.b_models = ttk.Button(head, text="Models…", command=self.open_models)
        self.b_models.pack(side="right")
        self.model_var = tk.StringVar()
        self.model_box = ttk.Combobox(head, textvariable=self.model_var, state="readonly", width=20)
        self.model_box.pack(side="right", padx=(0, px(6)))
        self.model_box.bind("<<ComboboxSelected>>", lambda e: self.choose_model(self.model_var.get()))
        ttk.Label(head, text="Model:").pack(side="right", padx=(0, px(4)))

        self.chat = ChatView(right, self)
        self.chat.grid(row=1, column=0, sticky="nsew")

        entry = ttk.Frame(right)
        entry.grid(row=2, column=0, sticky="ew", pady=(px(8), 0))
        self.input = tk.Text(entry, height=3, wrap="word", font=self.f_chat, relief="solid", borderwidth=1,
                             undo=True, padx=px(6), pady=px(4))
        self.input.grid(row=0, column=0, sticky="ew")
        self.b_send = ttk.Button(entry, text="Send", command=self.send)
        self.b_send.grid(row=0, column=1, sticky="ns", padx=(px(6), 0))
        entry.columnconfigure(0, weight=1)
        self.input.bind("<Return>", self._enter)
        self.input.bind("<KP_Enter>", self._enter)

        actions = ttk.Frame(right)
        actions.grid(row=3, column=0, sticky="ew", pady=(px(6), 0))
        self.b_regen = ttk.Button(actions, text="Another reply", command=self.regen)
        self.b_new = ttk.Button(actions, text="New conversation", command=self.new_conversation)
        self.b_copy = ttk.Button(actions, text="Copy reply", command=self.copy_last_reply)
        for b in (self.b_regen, self.b_new, self.b_copy):
            b.pack(side="left", padx=(0, px(6)))
        self.speed_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(actions, text="Show speed", variable=self.speed_var).pack(side="left", padx=(px(4), 0))
        self.activity = ttk.Label(actions, text="", style="Muted.TLabel")
        self.activity.pack(side="right")
        ttk.Label(right, text="Enter sends · Shift+Enter starts a new bubble · right-click a bubble to copy it",
                  style="Small.TLabel").grid(row=4, column=0, sticky="w", pady=(px(4), 0))
        right.rowconfigure(1, weight=1)
        right.columnconfigure(0, weight=1)

        for seq, fn in (("<Control-o>", self.open_import), ("<Control-n>", self.new_conversation),
                        ("<Control-r>", self.regen), ("<Control-q>", self.on_close)):
            handler = (lambda f: (lambda e: (f(), "break")[1]))(fn)
            self.root.bind(seq, handler)
            self.input.bind(seq, handler)
        self.update_controls()

    def _menus(self) -> None:
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=0)
        f.add_command(label="Import chat export…", accelerator="Ctrl+O", command=self.open_import)
        f.add_command(label="Import a person pack…", command=self.import_pack)
        f.add_command(label="Export person to a pack…", command=self.export_pack)
        f.add_separator()
        f.add_command(label="Open the data folder", command=self.open_data_folder)
        f.add_separator()
        f.add_command(label="Quit", accelerator="Ctrl+Q", command=self.on_close)
        m.add_cascade(label="File", menu=f)
        p = tk.Menu(m, tearoff=0)
        p.add_command(label="Build example index", command=self.build_index)
        p.add_command(label="Note about this person…", command=self.open_note)
        p.add_command(label="Ask about this chat…", command=self.open_ask)
        p.add_command(label="Statistics…", command=self.open_stats)
        p.add_command(label="Remove person…", command=self.remove_person)
        m.add_cascade(label="Person", menu=p)
        mm = tk.Menu(m, tearoff=0)
        mm.add_command(label="Manage models…", command=self.open_models)
        mm.add_command(label="Free model memory now", command=self.free_memory)
        m.add_cascade(label="Models", menu=mm)
        m.add_command(label="Settings…", command=self.open_settings)
        h = tk.Menu(m, tearoff=0)
        h.add_command(label="How to use", command=self.show_help)
        h.add_command(label="About chatsim", command=self.show_about)
        m.add_cascade(label="Help", menu=h)
        self.root.configure(menu=m)

    def update_controls(self) -> None:
        def state(w: Any, on: bool) -> None:
            w.state(["!disabled"] if on else ["disabled"])
        ready, idle, conv = self.core is not None, not self.busy, self.conv is not None
        pid = self.selected_pid()
        for w in (self.b_send, self.b_regen, self.b_new, self.r_them, self.r_me):
            state(w, conv and idle)
        self.member_box.configure(state="readonly" if conv and idle else "disabled")
        state(self.b_copy, self.last_group is not None)
        state(self.b_import, ready and idle)
        state(self.b_index, ready and idle and pid is not None)
        state(self.b_remove, ready and idle and pid is not None)
        state(self.b_models, ready)
        self.model_box.configure(state="readonly" if ready and idle and self.model_values() else "disabled")

    # ------------------------------------------------------------ start
    def _core_ready(self, core: Core) -> None:
        self.core = core
        self.set_status(f"{core.rt.chat_model} · checking Ollama…")
        self.refresh_persons()
        self.refresh_overview()
        self.update_controls()
        if self.import_file is not None:
            path, self.import_file = self.import_file, None
            self.dropped_import = self.open_import(path)
        else:
            self._resume_job = self.root.after(300, self.offer_resume)

    def offer_resume(self) -> None:
        """An index build that was paused or stopped (window closed, PC turned off) goes on, as the setting
        resume_index says: ask first (default), go on by itself, or not at all (D45)."""
        if self.core is None or not self.alive:
            return
        mode, todo = self.core.resume_plan()
        if not todo or mode == "off":
            return
        if mode == "ask":
            names = "\n".join(f"  {p['label']}: {p['unfinished']['percent']}% built" for p in todo)
            if not messagebox.askyesno(
                    "Example index", f"The example index was not finished for:\n{names}\n\nGo on now? What is done "
                    "is kept, and Pause stops it again. (Settings: Go on with an unfinished index.)", parent=self.root):
                self.set_activity("Example index not finished: Build index goes on")
                return
        self.index_queue = [p["id"] for p in todo]
        self._next_index()

    def _next_index(self) -> None:
        if self.index_queue and not self.busy and self.core is not None and self.alive:
            self.build_index(self.index_queue.pop(0))

    def pause_index(self) -> None:
        if self.busy == "index":
            self.index_stop.set()
            self.index_queue = []
            self.b_pause.state(["disabled"])
            self.set_activity("Pausing after this part…")

    def _core_failed(self, exc: BaseException) -> None:
        self.set_status(f"chatsim could not start: {exc}", error=True)
        self.show_error(exc)

    def refresh_overview(self) -> None:
        if self.core is not None:
            self.run_bg(self.core.overview, done=self._show_overview)

    def status_text(self) -> str:
        ov, core = self.overview, self.core
        if core is None or not ov:
            return ""
        where = "NVIDIA GPU" if ov.get("gpu") else "CPU"
        return (f"Model {core.rt.chat_model} · tier {ov.get('tier')} · runs on the {where} · Ollama {ov.get('ollama')} · "
                f"example search {core.rt.embedding_model}")

    def _show_overview(self, ov: Dict[str, Any]) -> None:
        self.overview = ov
        core = self.core
        if ov.get("ollama"):
            self.set_status(self.status_text())
            self.b_start.pack_forget()
        else:
            self.set_status(ov.get("error") or "Ollama does not answer.", error=True)
            if not self.b_start.winfo_ismapped():
                self.b_start.pack(side="right")
        self.installed_chat = [e.tag for e in ov.get("models", []) if e.kind == "chat" and e.installed]
        current = core.rt.chat_model
        values = list(self.installed_chat)
        if not any(same_model(v, current) for v in values):
            values.insert(0, current)
        self.model_box.configure(values=values)
        self.model_var.set(current)
        self.update_controls()
        if ov.get("ollama") and not any(same_model(t, current) for t in self.installed_chat) and not self._warned_missing:
            self._warned_missing = True
            self.chat.add_note(f"The chat model {current} is not on this PC yet. Open “Models…” (top right) to download it, "
                               "or choose another model.", error=True)

    def start_ollama(self) -> None:
        if self.core is None:
            return
        self.set_activity("Starting Ollama…")
        self.b_start.state(["disabled"])

        def done(version: str) -> None:
            self.b_start.state(["!disabled"])
            self.set_activity(f"Ollama {version} is running")
            self.refresh_overview()

        def fail(exc: BaseException) -> None:
            self.b_start.state(["!disabled"])
            self.set_activity("")
            self.show_error(exc)
        self.run_bg(self.core.start_ollama, done=done, fail=fail)

    # ------------------------------------------------------------ people
    def refresh_persons(self, select: Optional[str] = None) -> None:
        if self.core is None:
            return
        self.persons = self.core.persons()
        keep = select or self.selected_pid()
        self.people.delete(*self.people.get_children())
        for p in self.persons:
            self.people.insert("", "end", iid=p["id"], text=p["label"] + (" (group)" if p.get("group") else ""),
                               values=(f"{p['messages']:,}", f"{p['unfinished']['percent']}% built" if p.get("unfinished")
                                       else SEARCH_TEXT.get(p["index"], "")))
        if keep and self.people.exists(keep):
            self.people.selection_set(keep)
            self.people.see(keep)
        elif len(self.persons) == 1 and self.conv is None:
            self.people.selection_set(self.persons[0]["id"])
        if not self.persons:
            self.chat.clear()
            self.chat.add_note("No saved people yet. Click “Import chat…” on the left and choose a LINE chat export (.txt).")
        self._show_person_info()
        self.update_controls()

    def _show_person_info(self) -> None:
        pid = self.selected_pid()
        p = next((x for x in self.persons if x["id"] == pid), None)
        if p is None:
            self.person_info.configure(text="")
            return
        tip = {"": "Tip: Build index, so the examples are found by meaning.",
               "rebuild": "The index was built with another example search model: Build index again."}.get(p["index"], "")
        if p.get("unfinished"):
            tip = (f"The example index is {p['unfinished']['percent']}% built (paused or stopped): "
                   "Build index goes on from there.")
        self.person_info.configure(text=f"{p['first']} – {p['last']}" + (f"\n{tip}" if tip else ""))

    def _person_selected(self, event: Any = None) -> None:
        self._show_person_info()
        self.update_controls()
        pid = self.selected_pid()
        if pid and (self.person is None or self.person.pid != pid):
            self.open_person(pid)

    def open_person(self, pid: str, member: Optional[str] = None) -> None:
        """Open a new conversation; in a group chat with `member` (default: the member who wrote most)."""
        if self.core is None:
            return
        self.conv_id += 1
        cid = self.conv_id
        self.conv, self.person, self.last_group = None, None, None
        self.title.configure(text="…")
        self.chat.clear()
        self.chat.add_note("Preparing the conversation…")
        mode = self.mode_var.get()
        core = self.core
        self.run_bg(lambda: core.open_conversation(pid, mode, member), done=lambda r: self._conv_ready(cid, r),
                    fail=lambda e: self._conv_failed(cid, e))
        self.update_controls()

    def _show_members(self) -> None:
        """The member box: shown with the group's members for a group chat, hidden otherwise."""
        person = self.person
        if person is not None and person.is_group:
            self.member_box.configure(values=person.members)
            self.member_var.set(person.member or "")
            if not self.member_frame.winfo_ismapped():
                self.member_frame.pack(side="left", after=self.title)
        else:
            self.member_frame.pack_forget()

    def _member_changed(self) -> None:
        member = self.member_var.get()
        if self.person is None or self.busy or not member or member == self.person.member:
            return
        self.open_person(self.person.pid, member)

    def _conv_ready(self, cid: int, result: Any) -> None:
        if cid != self.conv_id:
            return
        self.conv, self.notes, self.person = result
        self.title.configure(text=self.name())
        self._show_members()
        self.chat.clear()
        self.chat.add_note(self.mode_hint())
        self._search_note()
        self.update_controls()
        self.input.focus_set()
        # An index that was finished while the conversation was opening (e.g. right after an import) is used now.
        core = self.core
        if core is not None and core.retrieval in ("auto", "embedding") and not any(uses_index(n) for n in self.notes) \
                and core.index_state(self.person.pid) == "ready":
            self._reload_conversation()
        self._warm_up()

    def _warm_up(self) -> None:
        """Load the chat model in the background while the owner types, unless the setting preload is off (D38)."""
        conv, cid = self.conv, self.conv_id
        if conv is None or not conv.sim.preload or str(conv.sim.keep_alive) == "0":
            return
        model = conv.sim.model

        def done(ok: bool) -> None:                    # main thread
            if ok:
                self.loaded.add(model)
            if cid != self.conv_id or self.busy or self.conv is None or self.conv.sim.model != model:
                return
            if ok:
                self.set_activity(" · ".join(t for t in (f"{model} is ready", self._search_text()) if t))
            else:                                      # the first reply shows the reason (e.g. Ollama not running)
                self._search_note()
        thread = conv.sim.start_warm_up(conv.mode, done=lambda ok: self.post(lambda: done(ok)))
        if thread is None:
            return
        self.threads = [t for t in self.threads if t.is_alive()] + [thread]
        if model not in self.loaded:
            self.set_activity(f"Loading {model} in the background, so the first reply comes sooner…")

    def _conv_failed(self, cid: int, exc: BaseException) -> None:
        if cid != self.conv_id:
            return
        self.title.configure(text="Choose a person")
        self.member_frame.pack_forget()
        self.chat.clear()
        self.chat.add_note(str(exc) if isinstance(exc, SAFE_ERRORS) else f"Could not open the conversation: {exc}", error=True)
        self.update_controls()

    def _search_text(self) -> str:
        """How the examples of the open conversation are found ('' if not known)."""
        if self.conv is None:
            return ""
        mine = [n for n in self.notes if n.startswith(f"{self.conv.mode}:")]
        text = mine[-1] if mine else ""
        if uses_index(text):
            return "Examples are found by meaning (index)"
        return "Examples are found by shared words; Build index for better ones" if text else ""

    def _search_note(self) -> None:
        text = self._search_text()
        if text:
            self.set_activity(text)

    def remove_person(self) -> None:
        pid = self.selected_pid()
        if self.core is None or pid is None or self.busy:
            return
        name = next((p["label"] for p in self.persons if p["id"] == pid), pid)
        if not messagebox.askyesno(
                "Remove person", f"Delete everything saved for {name} on this PC (messages, index, test results)?\n\n"
                "This cannot be undone. To keep a copy, export a pack first (File menu).", icon="warning", parent=self.root):
            return
        self.core.remove_person(pid)
        if self.person is not None and self.person.pid == pid:
            self.conv_id += 1
            self.conv, self.person, self.last_group = None, None, None
            self.title.configure(text="Choose a person")
            self.member_frame.pack_forget()
            self.chat.clear()
        self.refresh_persons()
        self.set_activity(f"Removed {name}")

    # ------------------------------------------------------------ chat
    def _enter(self, event: tk.Event) -> Optional[str]:
        if event.state & 0x0001:          # Shift+Enter: a new line, which becomes a new bubble
            return None
        self.send()
        return "break"

    def send(self) -> None:
        if self.conv is None or self.busy:
            return
        lines = [line.strip() for line in self.input.get("1.0", "end").split("\n") if line.strip()]
        if not lines:
            return
        self.input.delete("1.0", "end")
        conv = self.conv
        side = side_of(conv.typing_role)
        group = self.new_group()
        for i, line in enumerate(lines):
            self.chat.add_bubble(side, line, group, label=self.label(conv.typing_role, False) if i == 0 else None)
        conv.add_typed(lines)
        self._reply()

    def regen(self) -> None:
        conv = self.conv
        if conv is None or self.busy:
            return
        if conv.transcript and conv.transcript[-1].role == conv.mode and self.last_group is not None:
            self.chat.remove_group(self.last_group)
            self.last_group = None
        if not conv.drop_last_reply():
            self.set_activity("Nothing to answer yet: type a message first")
            return
        self._reply(regen=True)

    def _reply(self, regen: bool = False) -> None:
        conv, cid, core = self.conv, self.conv_id, self.core
        side = side_of(conv.mode)
        group = self.new_group()
        model = conv.sim.model
        first = model not in self.loaded
        self.chat.show_typing(side, f"…  loading {model} into memory: the first reply takes longer "
                                    "(on a PC without an NVIDIA GPU about half a minute)" if first else "…")
        self.set_busy("reply", f"Loading {model}…" if first else "Writing…")
        count = [0]

        def on_bubble(text: str) -> None:              # background thread
            self.post(lambda: self._bubble(cid, group, side, text, count))
        self.run_bg(lambda: conv.reply(on_bubble=on_bubble, regen=regen), done=lambda r: self._reply_done(cid, group, model, r),
                    fail=lambda e: self._reply_failed(cid, e))

    def _bubble(self, cid: int, group: int, side: str, text: str, count: List[int]) -> None:
        if cid != self.conv_id or self.conv is None:
            return
        self.chat.remove_typing()
        first = count[0] == 0
        count[0] += 1
        self.chat.add_bubble(side, text, group, label=self.label(self.conv.mode, True) if first else None)
        if first:
            self.set_activity("Writing…")

    def _reply_done(self, cid: int, group: int, model: str, result: Any) -> None:
        if cid != self.conv_id:
            return
        bubbles, info = result
        self.chat.remove_typing()
        self.loaded.add(model)
        if info.reply_seconds > 0 and info.reply_tokens:
            self.speeds[model] = info.reply_tokens / info.reply_seconds
        if bubbles:
            self.last_group = group
        else:
            self.chat.add_note("No reply this time. Try “Another reply”.")
        if self.speed_var.get():
            self.chat.add_note(f"{model}: {info.timing()}")
        self.set_busy("", f"Ready · {info.total_seconds:.1f} s with {model}" if info.total_seconds else "Ready")

    def _reply_failed(self, cid: int, exc: BaseException) -> None:
        if cid != self.conv_id:
            return
        self.chat.remove_typing()
        text = str(exc) if isinstance(exc, SAFE_ERRORS) else f"Something went wrong ({type(exc).__name__}): {exc}"
        self.chat.add_note(text + " Click “Another reply” to try again.", error=True)
        self.set_busy("", "")
        if isinstance(exc, OllamaError):
            self.refresh_overview()

    def new_conversation(self) -> None:
        if self.conv is None or self.busy:
            return
        self.conv.clear()
        self.last_group = None
        self.chat.clear()
        self.chat.add_note(self.mode_hint())
        self.update_controls()
        self.input.focus_set()

    def copy_last_reply(self) -> None:
        if self.last_group is not None:
            self.copy_text(self.chat.group_text(self.last_group))

    def _mode_changed(self) -> None:
        conv, mode = self.conv, self.mode_var.get()
        if conv is None or self.busy or mode == conv.mode:
            if conv is not None:
                self.mode_var.set(conv.mode)
            return
        conv.switch_mode(mode)
        self.chat.add_note(self.mode_hint())
        cid = self.conv_id
        self.set_busy("mode", "Preparing the examples…")

        def done(_r: Any) -> None:
            if cid == self.conv_id:
                self.set_busy("")
                self._search_note()

        def fail(exc: BaseException) -> None:
            self.set_busy("")
            self.chat.add_note(str(exc), error=True)
        self.run_bg(lambda: conv.sim.picker(mode), done=done, fail=fail)

    def _reload_conversation(self) -> None:
        """Apply new settings or a new index to the open conversation; the conversation itself is kept."""
        if self.conv is None or self.person is None or self.core is None:
            return
        conv, person, cid, core = self.conv, self.person, self.conv_id, self.core

        def done(r: Any) -> None:
            if cid == self.conv_id:
                self.conv, self.notes = r
                self._search_note()
                self.update_controls()
                self._warm_up()                         # e.g. another chat model was made the default
        self.run_bg(lambda: core.rebuild_conversation(conv, person), done=done)

    # ------------------------------------------------------------ models
    def choose_model(self, tag: str) -> None:
        """Switch the chat model from the next reply on (this run only)."""
        if self.core is None or not tag or self.busy:
            return
        if same_model(tag, self.core.rt.chat_model):
            self.model_var.set(self.core.rt.chat_model)
            return
        old = self.core.set_model(tag, self.conv)
        values = self.model_values()
        if tag not in values:
            self.model_box.configure(values=[tag] + values)
        self.model_var.set(tag)
        self.chat.add_note(f"Model {tag} from the next reply on (only while this window is open; "
                           "Models… > Make default keeps it).")
        self.set_status(self.status_text())
        core = self.core
        self.loaded.discard(old)
        self.run_bg(lambda: core.free_memory([old]))       # the old model's memory is not needed any more
        self._warm_up()                                     # and the new one loads while the owner types

    def make_default(self, entry: ModelEntry) -> None:
        if self.core is None:
            return
        self.core.make_default(entry.tag, entry.kind)
        if entry.kind == "embedding":
            messagebox.showinfo("Example search model",
                                f"{entry.tag} now finds the examples on this PC.\n\nBuild the index again for each person "
                                "(Build index): it starts over with the new model.", parent=self.root)
            self.refresh_persons()
        else:
            if self.conv is not None:
                self.conv.sim.model = entry.tag
            self.chat.add_note(f"{entry.tag} is now the default chat model on this PC.")
        self._reload_conversation()
        self.refresh_overview()

    def download_model(self, tag: str, size_gb: Optional[float] = None, then: Optional[Callable[[], None]] = None,
                       parent: Optional[tk.Misc] = None) -> None:
        if self.core is None:
            return
        if self.busy:
            messagebox.showinfo("chatsim", "Please wait until the current work is finished.", parent=parent or self.root)
            return
        size = f" (about {size_gb:g} GB)" if size_gb else ""
        if not messagebox.askyesno("Download model", f"Download {tag}{size} from the internet (ollama.com)?\n\n"
                                   "Ollama keeps it on this PC; Models… can remove it again.", parent=parent or self.root):
            return
        self.set_busy("download", f"Downloading {tag}…")
        last = [-1]

        def progress(status: str, done: int, total: int) -> None:          # background thread
            pct = int(done * 100 / total) if total else -1
            if pct != last[0]:
                last[0] = pct
                text = f"Downloading {tag}: {pct}%" if total else f"Downloading {tag}: {status}"
                self.post(lambda: self.show_progress(done, total or 1, text))

        def done(_r: Any) -> None:
            self.hide_progress()
            self.set_busy("", f"{tag} is downloaded")
            self.refresh_overview()
            if then is not None:
                then()

        def fail(exc: BaseException) -> None:
            self.hide_progress()
            self.set_busy("", "")
            self.show_error(exc, parent=parent)
        core = self.core
        self.run_bg(lambda: core.download(tag, progress), done=done, fail=fail)

    def free_memory(self) -> None:
        if self.core is None:
            return
        core = self.core
        self.run_bg(core.free_memory, done=lambda freed: self.set_activity(
            "Freed the memory of " + ", ".join(freed) if freed else "No model was in memory"))

    def open_models(self) -> None:
        if self.core is not None:
            ModelsDialog(self)

    # ------------------------------------------------------------ index and import
    def build_index(self, pid: Optional[str] = None) -> None:
        pid = pid or self.selected_pid()
        if self.core is None or pid is None or self.busy:
            return
        core = self.core
        self.index_stop.clear()
        self.set_busy("index", "Building the example index…")
        self.show_progress(0, 1)
        self.b_pause.state(["!disabled"])
        self.b_pause.pack(side="right", padx=(self.px(6), 0))

        def progress(done: int, total: int) -> None:                          # background thread
            self.post(lambda: self.show_progress(done, total, f"Building the example index: {done}/{total}"))

        def done(res: Dict[str, Any]) -> None:
            self.hide_progress()
            if res.get("stopped") and res.get("unfinished"):
                self.index_queue = []
                self.set_busy("", f"Example index paused at {res['unfinished']['percent']}%: Build index goes on")
            else:
                self.set_busy("", f"Example index ready: {res['items']:,} past conversations")
            self.refresh_persons(select=pid)
            if self.person is not None and self.person.pid == pid:
                self._reload_conversation()

        def fail(exc: BaseException) -> None:
            self.hide_progress()
            self.index_queue = []
            self.set_busy("", "")
            if isinstance(exc, MissingModelError):
                size = core.tiers.get("embedding_download_gb")
                self.download_model(exc.tag, size, then=lambda: self.build_index(pid))
            else:
                self.show_error(exc)
        self.run_bg(lambda: core.build_index(pid, progress, stop=self.index_stop.is_set), done=done, fail=fail)

    def open_note(self) -> Optional["NoteDialog"]:
        pid = self.selected_pid()
        if self.core is None or pid is None:
            return None
        return NoteDialog(self, pid)

    def open_ask(self) -> Optional["AskDialog"]:
        pid = self.selected_pid()
        if self.core is None or pid is None:
            return None
        return AskDialog(self, pid)

    def open_stats(self) -> Optional["StatsDialog"]:
        pid = self.selected_pid()
        if self.core is None or pid is None:
            return None
        return StatsDialog(self, pid)

    def open_import(self, path: Optional[Path] = None) -> Optional["ImportDialog"]:
        if self.core is None or self.busy:
            return None
        return ImportDialog(self, path)

    def after_import(self, pid: str, build_index: bool) -> None:
        self.refresh_persons(select=pid)
        if self.person is not None and self.person.pid == pid:
            self._reload_conversation()
        if build_index:
            self.build_index(pid)

    # ------------------------------------------------------------ settings, packs, help
    def open_settings(self) -> None:
        if self.core is not None:
            SettingsDialog(self)

    def after_settings(self) -> None:
        self.set_activity("Settings saved")
        if self.core is not None:
            self.model_var.set(self.core.rt.chat_model)
            if self.conv is not None:
                self.conv.sim.model = self.core.rt.chat_model
        self._reload_conversation()
        self.refresh_overview()
        self.refresh_persons()

    def export_pack(self) -> None:
        pid = self.selected_pid()
        if self.core is None or self.busy:
            return
        if pid is None:
            messagebox.showinfo("Export a pack", "Choose a person on the left first.", parent=self.root)
            return
        name = filedialog.asksaveasfilename(parent=self.root, title="Save the pack", defaultextension=".cpack",
                                            initialfile=f"{pid}.cpack", filetypes=[("chatsim pack", "*.cpack")])
        if not name:
            return
        passphrase = ask_passphrase(self, "Passphrase for the pack",
                                    f"At least {MIN_PASSPHRASE} characters; a few words are easiest to remember. "
                                    "You need it to open the pack on the other PC. It cannot be recovered.", confirm=True)
        if passphrase is None:
            return
        path, core = Path(name), self.core
        self.set_busy("pack", "Writing the pack…")

        def done(res: Dict[str, Any]) -> None:
            self.set_busy("", "Pack saved")
            messagebox.showinfo("Pack saved", f"Saved {res['messages']:,} messages"
                                + (" and the example index" if res["index"] else "") + f" to\n{path}\n\n"
                                "Carry it on a USB drive or a personal storage you trust, not in a company cloud folder.",
                                parent=self.root)

        def fail(exc: BaseException) -> None:
            self.set_busy("", "")
            self.show_error(exc)
        self.run_bg(lambda: core.export_pack(pid, path, passphrase, force=path.exists()), done=done, fail=fail)

    def import_pack(self) -> None:
        if self.core is None or self.busy:
            return
        name = filedialog.askopenfilename(parent=self.root, title="Choose a chatsim pack",
                                          filetypes=[("chatsim pack", "*.cpack"), ("All files", "*.*")])
        if not name:
            return
        passphrase = ask_passphrase(self, "Passphrase", "The passphrase that was set when the pack was made.", confirm=False)
        if passphrase is None:
            return
        core = self.core
        self.set_busy("pack", "Reading the pack…")

        def done(res: Dict[str, Any]) -> None:
            self.set_busy("", "Pack imported")
            self.refresh_persons(select=res["person"])
            what = "a new person" if res["new"] else f"{res['added']:,} new messages"
            messagebox.showinfo("Pack imported", f"{res['person']}: {what}; {res['total']:,} messages in total.\n"
                                f"Example index: {res['index']}.", parent=self.root)

        def fail(exc: BaseException) -> None:
            self.set_busy("", "")
            self.show_error(exc)
        self.run_bg(lambda: core.import_pack(Path(name), passphrase), done=done, fail=fail)

    def open_data_folder(self) -> None:
        folder = self.core.data_folder() if self.core is not None else self.vault.root
        if not folder.exists():
            messagebox.showinfo("Data folder", f"There is no data yet; the first import creates the folder:\n{folder}",
                                parent=self.root)
            return
        try:
            if sys.platform == "win32":
                os.startfile(str(folder))                 # opens Explorer
            else:
                subprocess.Popen(["xdg-open", str(folder)])
        except OSError:
            messagebox.showinfo("Data folder", str(folder), parent=self.root)

    def show_help(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("How to use chatsim")
        win.transient(self.root)
        text = tk.Text(win, wrap="word", width=96, height=34, font=self.f_chat, padx=self.px(12), pady=self.px(10),
                       relief="flat", background="#FFFFFF")
        text.insert("1.0", HELP_TEXT)
        text.configure(state="disabled")
        text.pack(fill="both", expand=True)
        ttk.Button(win, text="Close", command=win.destroy).pack(pady=self.px(8))

    def show_about(self) -> None:
        messagebox.showinfo("About chatsim", f"chatsim {__version__}\n\nSimulates how a saved person would reply, "
                            "with a local model (Ollama) on this PC. Nothing is sent to anyone.", parent=self.root)

    def on_close(self) -> None:
        if self.busy == "download" and not messagebox.askyesno(
                "Quit", "A download is running. Quit anyway? (Ollama may finish or stop it.)", parent=self.root):
            return
        if self.busy == "index" and not messagebox.askyesno(
                "Quit", "The example index is being built. Quit anyway?\n\nWhat is done so far is kept, and the "
                "build goes on from there next time (chatsim asks when it opens).", parent=self.root):
            return
        self.index_stop.set()
        core = self.core
        # Free closed dialogs here, in the main thread. A dialog and its widgets refer to each other, so Python frees
        # them with its cycle collector, which can run in any thread; in the thread started below, each Tk variable
        # would wait for this thread, which is waiting for that one, and the window would close seconds later.
        gc.collect()
        if core is not None and str(core.rt.settings.get("keep_alive")) != "-1":
            # Free the memory of chatsim's models now instead of after the keep_alive time: the window is closing.
            # Only chatsim's: another program may be using Ollama too.
            mine = set(self.loaded) | {core.rt.chat_model, core.rt.embedding_model}
            t = threading.Thread(target=lambda: core.free_memory(only=mine), daemon=True)
            t.start()
            t.join(3.0)
        self.stop()
        self.root.destroy()


class ImportDialog(tk.Toplevel):
    """Choose an export, say which name is you, check it against the saved people, save it."""

    def __init__(self, app: App, path: Optional[Path] = None):
        super().__init__(app.root)
        self.app = app
        px = app.px
        self.title("Import a chat export")
        self.transient(app.root)
        self.path: Optional[Path] = None
        self.sniffed = None
        self.used_names: Optional[List[str]] = None       # full names typed by the owner (names cut at a space)
        self.used_order: Optional[str] = None             # the date order chosen by the owner (WhatsApp)
        self.order_var = tk.StringVar(value="dmy")
        self.names: List[str] = []
        self.done = False
        self.group_var = tk.BooleanVar(value=False)       # a group chat (D37): set when the file looks like one
        self.me_var = tk.StringVar()
        self.pid_var = tk.StringVar()
        self.mask_var = tk.BooleanVar(value=True)
        self.merge_var = tk.BooleanVar(value=False)
        self.index_var = tk.BooleanVar(value=True)
        self.name_vars = [tk.StringVar(), tk.StringVar()]
        self._auto_pid = ""
        body = ttk.Frame(self, padding=px(16))
        body.pack(fill="both", expand=True)
        wrap = px(560)
        ttk.Label(body, text="1. The chat export", style="Bold.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(body, text="LINE for PC: open the chat, use the menu at the top right and choose “Save chat” "
                             "(scroll up first, so older messages are included). LINE on a phone: the chat's menu > "
                             "Settings > Export chat history. Telegram Desktop: the chat's menu > Export chat history, "
                             "format “Machine-readable JSON” (choose result.json). WhatsApp: the chat's menu > More > "
                             "Export chat (unzip it if it comes as a zip).", style="Small.TLabel",
                  wraplength=wrap, justify="left").grid(row=1, column=0, columnspan=2, sticky="w")
        ttk.Button(body, text="Choose file…", command=self.choose).grid(row=2, column=0, sticky="w", pady=px(6))
        self.file_label = ttk.Label(body, text="No file chosen", style="Muted.TLabel")
        self.file_label.grid(row=2, column=1, sticky="w", padx=px(8))
        self.detect_label = ttk.Label(body, text="", wraplength=wrap, justify="left")
        self.detect_label.grid(row=3, column=0, columnspan=2, sticky="w")

        ttk.Label(body, text="2. Which name is you?", style="Bold.TLabel").grid(row=4, column=0, columnspan=2,
                                                                               sticky="w", pady=(px(12), 0))
        self.me_frame = ttk.Frame(body)
        self.me_frame.grid(row=5, column=0, columnspan=2, sticky="w", pady=(px(2), 0))
        self.names_frame = ttk.Frame(body)
        ttk.Label(self.names_frame, text="A name may be cut at a space. Type both full names exactly as LINE shows them:",
                  wraplength=wrap, justify="left").grid(row=0, column=0, columnspan=3, sticky="w")
        for i, var in enumerate(self.name_vars):
            ttk.Entry(self.names_frame, textvariable=var, width=22).grid(row=1, column=i, sticky="w", padx=(0, px(6)))
        ttk.Button(self.names_frame, text="Read again", command=self.read_again).grid(row=1, column=2, sticky="w")
        self.order_frame = ttk.Frame(body)
        ttk.Label(self.order_frame, text="The dates in this file can be read two ways. How does your phone write "
                                         "31 January 2026?", wraplength=wrap, justify="left").grid(
            row=0, column=0, columnspan=3, sticky="w")
        ttk.Radiobutton(self.order_frame, text="31/1/26 (day first)", value="dmy", variable=self.order_var).grid(
            row=1, column=0, sticky="w", padx=(0, px(14)))
        ttk.Radiobutton(self.order_frame, text="1/31/26 (month first)", value="mdy", variable=self.order_var).grid(
            row=1, column=1, sticky="w", padx=(0, px(14)))
        ttk.Button(self.order_frame, text="Read again", command=self.read_with_order).grid(row=1, column=2, sticky="w")

        ttk.Label(body, text="3. Save it", style="Bold.TLabel").grid(row=7, column=0, columnspan=2, sticky="w",
                                                                    pady=(px(12), 0))
        idrow = ttk.Frame(body)
        idrow.grid(row=8, column=0, columnspan=2, sticky="w", pady=(px(2), 0))
        ttk.Label(idrow, text="Person id:").pack(side="left")
        ttk.Entry(idrow, textvariable=self.pid_var, width=26).pack(side="left", padx=px(6))
        ttk.Label(idrow, text="(a short name for the folder; the same id adds to a saved person)",
                  style="Small.TLabel").pack(side="left")
        self.group_check = ttk.Checkbutton(body, text="A group chat (more than two people): in the chat you choose "
                                                      "the member to simulate", variable=self.group_var,
                                           command=self._me_changed)
        self.group_check.grid(row=6, column=0, columnspan=2, sticky="w")
        self.group_check.grid_remove()
        ttk.Checkbutton(body, text="Mask links, e-mail addresses and long numbers before saving (recommended)",
                        variable=self.mask_var).grid(row=9, column=0, columnspan=2, sticky="w", pady=(px(4), 0))
        self.index_check = ttk.Checkbutton(body, text="Build the example index after the import (recommended)",
                                           variable=self.index_var)
        self.index_check.grid(row=10, column=0, columnspan=2, sticky="w")
        self.result = ttk.Label(body, text="", wraplength=wrap, justify="left")
        self.result.grid(row=11, column=0, columnspan=2, sticky="w", pady=(px(10), 0))
        self.merge_check = ttk.Checkbutton(body, text="It is the same chat: add it to the saved person anyway",
                                           variable=self.merge_var)
        buttons = ttk.Frame(body)
        buttons.grid(row=13, column=0, columnspan=2, sticky="e", pady=(px(12), 0))
        self.b_import = ttk.Button(buttons, text="Import", command=self.do_import)
        self.b_import.pack(side="left", padx=(0, px(6)))
        ttk.Button(buttons, text="Close", command=self.destroy).pack(side="left")
        self.b_import.state(["disabled"])
        body.columnconfigure(1, weight=1)
        if path is not None:
            self.load(Path(path))

    def alive(self) -> bool:
        try:
            return bool(self.winfo_exists())
        except tk.TclError:
            return False

    def choose(self) -> None:
        name = filedialog.askopenfilename(parent=self, title="Choose the chat export",
                                          filetypes=[("Chat exports", "*.txt *.json"), ("All files", "*.*")])
        if name:
            self.load(Path(name))

    def load(self, path: Path, names: Optional[Sequence[str]] = None, date_order: Optional[str] = None) -> None:
        self.path = path
        self.used_names = list(names) if names else None
        self.used_order = date_order
        self.file_label.configure(text=str(path))
        self.detect_label.configure(text="Reading the file…", style="TLabel")
        self.result.configure(text="")
        self.b_import.state(["disabled"])
        core = self.app.core
        self.app.run_bg(lambda: core.sniff(path, names=names, date_order=date_order), done=self._sniffed,
                        fail=self._failed)

    def read_again(self) -> None:
        names = [v.get().strip() for v in self.name_vars]
        if self.path is not None and all(names):
            self.load(self.path, names=names, date_order=self.used_order)

    def read_with_order(self) -> None:
        if self.path is not None:
            self.load(self.path, names=self.used_names, date_order=self.order_var.get())

    def _sniffed(self, s: Any) -> None:
        if not self.alive():
            return
        self.sniffed = s
        for w in self.me_frame.winfo_children():
            w.destroy()
        if s.error:
            self.detect_label.configure(text=f"chatsim does not know this file: {s.error}", style="Error.TLabel")
            return
        self.names = list(s.participants)
        parts = ", ".join(f"{n} ({c:,} messages)" for n, c in s.participants.items())
        kind = FORMAT_NAMES.get(s.format, s.format)
        self.detect_label.configure(text=f"Found a {kind} chat with {s.messages:,} messages: {parts}.", style="TLabel")
        if s.uncertain_names:
            for var, n in zip(self.name_vars, self.names + ["", ""]):
                var.set(n)
            self.group_check.grid_remove()
            self.names_frame.grid(row=6, column=0, columnspan=2, sticky="w", pady=(self.app.px(6), 0))
            return
        self.names_frame.grid_forget()
        if s.uncertain_date_order:
            self.group_check.grid_remove()
            self.order_frame.grid(row=6, column=0, columnspan=2, sticky="w", pady=(self.app.px(6), 0))
            return
        self.order_frame.grid_forget()
        if len(self.names) < 2:
            self.result.configure(text=f"Found {len(self.names)} people who wrote. A chat needs at least two.",
                                  style="Error.TLabel")
            return
        self.group_var.set(s.looks_like_group)
        self.group_check.grid()
        if self.me_var.get() not in self.names:
            known = {p.get("me_name") for p in self.app.core.vault.list_persons()}
            self.me_var.set(next((n for n in self.names if n in known), s.suggested_me or ""))
        for i, n in enumerate(self.names):                       # a group may have many members: rows of four
            ttk.Radiobutton(self.me_frame, text=n, value=n, variable=self.me_var, command=self._me_changed).grid(
                row=i // 4, column=i % 4, sticky="w", padx=(0, self.app.px(14)))
        self._me_changed()

    def _me_changed(self) -> None:
        me = self.me_var.get()
        if me not in self.names:
            self.b_import.state(["disabled"])
            return
        if self.group_var.get():
            title = (getattr(self.sniffed, "partner", None) or "").strip()      # the group's name in the header
            try:
                auto = slugify(title) if title else ""
            except StoreError:
                auto = ""
        elif len(self.names) == 2:
            auto = slugify(next(n for n in self.names if n != me))
        else:
            auto = ""
        if self.pid_var.get() in ("", self._auto_pid):
            self._auto_pid = auto
            self.pid_var.set(auto)
        if len(self.names) > 2 and not self.group_var.get():
            self.result.configure(text=f"Found {len(self.names)} people: tick “A group chat”, or, if this is a chat "
                                       "between two people, a name was read wrongly.", style="Error.TLabel")
            self.b_import.state(["disabled"])
            return
        if self.result.cget("style") == "Error.TLabel" and not self.done:
            self.result.configure(text="", style="TLabel")
        self.b_import.state(["!disabled"])

    def do_import(self) -> None:
        if self.path is None or self.me_var.get() not in self.names:
            return
        names, order = self.used_names, self.used_order
        me, pid = self.me_var.get(), self.pid_var.get().strip() or None
        redact = "standard" if self.mask_var.get() else "off"
        merge, path, core, group = self.merge_var.get(), self.path, self.app.core, self.group_var.get()
        if group and not pid and not (getattr(self.sniffed, "partner", None) or "").strip():
            self.result.configure(text="Type an id for the group in “Person id” (letters, digits, - or _), "
                                       "for example family.", style="Error.TLabel")
            return
        self.b_import.state(["disabled"])
        self.result.configure(text="Checking and saving…", style="TLabel")

        def work() -> tuple:
            plan = core.prepare_import(path, me, person=pid, names=names, redact=redact, group=group, date_order=order)
            if plan.another_chat and not merge:
                return ("another", plan, None)
            return ("saved", plan, core.save_import(plan))
        self.app.run_bg(work, done=self._done, fail=self._failed)

    def _done(self, r: tuple) -> None:
        if not self.alive():
            return
        kind, plan, res = r
        if kind == "another":
            self.result.configure(text=plan.another_chat_text() + " Change the person id to save it as another person, "
                                  "or tick the box below if it really is the same chat.", style="Error.TLabel")
            self.merge_check.grid(row=12, column=0, columnspan=2, sticky="w")
            self.b_import.state(["!disabled"])
            return
        text = (f"Saved for “{plan.pid}”: {res['added']:,} new messages, {res['duplicates']:,} already saved; "
                f"{res['total']:,} in total.")
        if res["already_imported"]:
            text += " This exact file was imported before."
        self.result.configure(text=text, style="TLabel")
        self.done = True
        self.b_import.configure(text="Done", command=self.destroy)
        self.b_import.state(["!disabled"])
        self.app.after_import(plan.pid, build_index=self.index_var.get() and res["added"] > 0)

    def _failed(self, exc: BaseException) -> None:
        if not self.alive():
            return
        text = str(exc) if isinstance(exc, SAFE_ERRORS) else f"Something went wrong ({type(exc).__name__}): {exc}"
        self.result.configure(text=text, style="Error.TLabel")
        self.b_import.state(["!disabled"] if self.me_var.get() in self.names else ["disabled"])


class ModelsDialog(tk.Toplevel):
    """Installed and suggested models: use one now, make it the default, download or remove it."""

    def __init__(self, app: App):
        super().__init__(app.root)
        self.app = app
        px = app.px
        self.title("Models")
        self.transient(app.root)
        self.geometry(f"{px(1010)}x{px(470)}")
        body = ttk.Frame(self, padding=px(12))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Bigger chat models write better replies but are slower; smaller ones are faster. "
                             "“For this PC” says what this PC's memory and GPU run well. Downloads come from the internet "
                             "(ollama.com) and need disk space; removing a model frees it again.",
                  wraplength=px(970), justify="left").pack(anchor="w")
        self.tree = ttk.Treeview(body, columns=("size", "status", "fits", "speed", "note"), show="tree headings",
                                 selectmode="browse")
        for col, text, width, anchor in (("#0", "Model", 260, "w"), ("size", "Size", 70, "e"),
                                         ("status", "On this PC", 90, "center"), ("fits", "For this PC", 90, "center"),
                                         ("speed", "Measured", 95, "e"), ("note", "Note", 330, "w")):
            self.tree.heading(col, text=text, anchor=anchor if col == "#0" else "center")
            self.tree.column(col, width=px(width), anchor=anchor, stretch=col in ("#0", "note"))
        self.tree.pack(fill="both", expand=True, pady=px(8))
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.update_buttons())
        self.tree.bind("<Double-1>", lambda e: self.use())
        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        self.b_use = ttk.Button(buttons, text="Use now", command=self.use)
        self.b_default = ttk.Button(buttons, text="Make default", command=self.make_default)
        self.b_download = ttk.Button(buttons, text="Download…", command=self.download)
        self.b_remove = ttk.Button(buttons, text="Remove from PC…", command=self.remove)
        self.b_free = ttk.Button(buttons, text="Free memory", command=app.free_memory)
        for b in (self.b_use, self.b_default, self.b_download, self.b_remove, self.b_free):
            b.pack(side="left", padx=(0, px(6)))
        ttk.Button(buttons, text="Close", command=self.destroy).pack(side="right")
        self.info = ttk.Label(body, text="", style="Small.TLabel")
        self.info.pack(anchor="w", pady=(px(6), 0))
        self.entries: Dict[str, ModelEntry] = {}
        self.update_buttons()
        self.refresh()

    def alive(self) -> bool:
        try:
            return bool(self.winfo_exists())
        except tk.TclError:
            return False

    def refresh(self) -> None:
        if not self.alive():
            return
        self.info.configure(text="Asking Ollama…")
        self.app.run_bg(self.app.core.models, done=self.fill, fail=self._failed)

    def fill(self, entries: List[ModelEntry]) -> None:
        if not self.alive():
            return
        self.tree.delete(*self.tree.get_children())
        self.entries = {}
        groups = {"chat": self.tree.insert("", "end", text="Chat models (write the replies)", open=True),
                  "embedding": self.tree.insert("", "end", text="Example search models", open=True)}
        for e in entries:
            if e.kind not in groups:
                continue
            status = ("in use" if e.current else "installed") if e.installed else "-"
            fits = "" if e.fits is None else ("yes" if e.fits else "too big")
            speed = self.app.speeds.get(e.tag)
            iid = self.tree.insert(groups[e.kind], "end", text=e.tag + ("  (default)" if e.default else ""),
                                   values=(f"{e.size_gb:g} GB" if e.size_gb else "", status, fits,
                                           f"{speed:.0f} tokens/s" if speed else "", e.note))
            self.entries[iid] = e
        free = disk_free_gb(models_dir().parent if not models_dir().exists() else models_dir())
        self.info.configure(text=(f"Free disk space where Ollama keeps models: {free:g} GB. " if free is not None else "")
                            + "“Use now” changes the model only while the window is open; “Make default” keeps it.")
        self.update_buttons()

    def _failed(self, exc: BaseException) -> None:
        if self.alive():
            self.info.configure(text=str(exc) if isinstance(exc, SAFE_ERRORS) else f"Error: {exc}", style="Error.TLabel")

    def selected(self) -> Optional[ModelEntry]:
        sel = self.tree.selection()
        return self.entries.get(sel[0]) if sel else None

    def update_buttons(self) -> None:
        e, idle = self.selected(), not self.app.busy

        def state(w: Any, on: bool) -> None:
            w.state(["!disabled"] if on else ["disabled"])
        state(self.b_use, bool(e and e.kind == "chat" and e.installed and not e.current and idle))
        state(self.b_default, bool(e and e.installed and not e.default))
        state(self.b_download, bool(e and not e.installed and idle))
        state(self.b_remove, bool(e and e.installed and idle))

    def use(self) -> None:
        e = self.selected()
        if e and e.kind == "chat" and e.installed:
            self.app.choose_model(e.tag)
            self.refresh()

    def make_default(self) -> None:
        e = self.selected()
        if e and e.installed:
            self.app.make_default(e)
            self.refresh()

    def download(self) -> None:
        e = self.selected()
        if e and not e.installed:
            self.app.download_model(e.tag, e.size_gb, then=self.refresh, parent=self)

    def remove(self) -> None:
        e = self.selected()
        if not e or not e.installed:
            return
        warn = "\n\nchatsim uses it now: choose another model afterwards." if (e.current or e.default) else ""
        frees = f"This frees about {e.size_gb:g} GB; " if e.size_gb else ""
        if not messagebox.askyesno("Remove model", f"Remove {e.tag} from this PC? {frees}"
                                   f"you can download it again later.{warn}", icon="warning", parent=self):
            return
        core = self.app.core

        def done(_r: Any) -> None:
            self.app.set_activity(f"Removed {e.tag}")
            self.app.refresh_overview()
            self.refresh()
        self.app.run_bg(lambda: core.delete_model(e.tag), done=done, fail=lambda exc: self.app.show_error(exc, parent=self))


class NoteDialog(tk.Toplevel):
    """The owner's note about a saved chat (D40): who they are, how they talk. It goes into every prompt."""

    def __init__(self, app: App, pid: str):
        super().__init__(app.root)
        self.app, self.pid = app, pid
        px = app.px
        name = next((p["label"] for p in app.persons if p["id"] == pid), pid)
        self.title(f"Note about {name}")
        self.transient(app.root)
        body = ttk.Frame(self, padding=px(14))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="A few words about this chat: who they are to you, their age, how they usually talk. chatsim "
                             "puts it into every prompt (and into the fine-tuning data), so the replies fit better. "
                             f"At most {NOTE_MAX} characters. It stays on this PC and travels only inside packs.",
                  wraplength=px(520), justify="left").pack(anchor="w", pady=(0, px(8)))
        self.text = tk.Text(body, width=60, height=6, wrap="word", undo=True, font=app.f_chat)
        self.text.pack(fill="both", expand=True)
        self.text.insert("1.0", app.core.note(pid))
        self.text.bind("<KeyRelease>", self._count)
        self.count = ttk.Label(body, text="", style="Small.TLabel")
        self.count.pack(anchor="e")
        buttons = ttk.Frame(body)
        buttons.pack(anchor="e", pady=(px(8), 0))
        ttk.Button(buttons, text="Save", command=self.save).pack(side="left", padx=(0, px(6)))
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="left")
        self._count()
        self.text.focus_set()

    def _count(self, event: Any = None) -> None:
        n = len(self.text.get("1.0", "end").strip())
        self.count.configure(text=f"{n} / {NOTE_MAX}", style="Error.TLabel" if n > NOTE_MAX else "Small.TLabel")

    def save(self) -> None:
        text = self.text.get("1.0", "end").strip()
        try:
            self.app.core.set_note(self.pid, text, self.app.person)
        except StoreError as exc:
            self.app.show_error(exc)
            return
        self.app.set_activity("Note saved: it is in the prompt from the next reply on" if text else "Note removed")
        self.destroy()


class AskDialog(tk.Toplevel):
    """A question about a saved chat (P8-5, D42): the answer comes from the parts of the chat shown below it."""

    def __init__(self, app: App, pid: str):
        super().__init__(app.root)
        self.app, self.pid = app, pid
        self.busy = False
        self.answered: Any = None
        px = app.px
        name = next((p["label"] for p in app.persons if p["id"] == pid), pid)
        self.title(f"Ask about the chat with {name}")
        self.transient(app.root)
        self.geometry(f"{px(720)}x{px(560)}")
        body = ttk.Frame(self, padding=px(14))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Ask something about this chat, for example “When did we go to Tainan?”. The chat model "
                             "answers only from the parts of the chat that match the question; they are shown below the "
                             "answer. Nothing is saved, and nothing leaves this PC.",
                  wraplength=px(680), justify="left").pack(anchor="w")
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(px(8), 0))
        self.question = ttk.Entry(row, font=app.f_chat)
        self.question.pack(side="left", fill="x", expand=True)
        self.question.bind("<Return>", lambda event: self.ask())
        self.b_ask = ttk.Button(row, text="Ask", command=self.ask)
        self.b_ask.pack(side="left", padx=(px(6), 0))
        self.status = ttk.Label(body, text="", style="Small.TLabel", wraplength=px(680), justify="left")
        self.status.pack(anchor="w", pady=(px(6), px(2)))
        self.answer = tk.Text(body, height=5, wrap="word", font=app.f_chat, state="disabled")
        self.answer.pack(fill="x")
        ttk.Label(body, text="From these parts of the chat:", style="Bold.TLabel").pack(anchor="w", pady=(px(8), px(2)))
        self.parts = tk.Text(body, height=12, wrap="word", font=app.f_chat, state="disabled")
        self.parts.pack(fill="both", expand=True)
        ttk.Button(body, text="Close", command=self.destroy).pack(anchor="e", pady=(px(8), 0))
        self.question.focus_set()

    def alive(self) -> bool:
        try:
            return bool(self.winfo_exists())
        except tk.TclError:
            return False

    @staticmethod
    def _set(widget: tk.Text, text: str, append: bool = False) -> None:
        widget.configure(state="normal")
        if not append:
            widget.delete("1.0", "end")
        widget.insert("end", text)
        widget.configure(state="disabled")

    def ask(self) -> None:
        question = self.question.get().strip()
        if not question or self.busy:
            return
        self.busy = True
        self.b_ask.state(["disabled"])
        self._set(self.answer, "")
        self._set(self.parts, "")
        app, core, pid = self.app, self.app.core, self.pid
        model = core.rt.chat_model
        wait = (" It loads the model first: on a PC without an NVIDIA GPU that takes about half a minute."
                if model not in app.loaded else "")
        self.status.configure(text=f"Searching the chat; then {model} writes the answer.{wait}", style="Small.TLabel")

        def on_text(piece: str) -> None:              # background thread
            app.post(lambda: self._piece(piece))
        app.run_bg(lambda: core.ask(pid, question, on_text=on_text), done=lambda a: self._done(a, model),
                   fail=self._failed)

    def _piece(self, piece: str) -> None:
        if self.alive():
            self._set(self.answer, piece, append=True)

    def _done(self, answer: Any, model: str) -> None:
        if answer.result is not None:
            self.app.loaded.add(model)                 # freed when the window closes, like the chat's models
        if not self.alive():
            return
        self.busy = False
        self.answered = answer
        self.b_ask.state(["!disabled"])
        self._set(self.answer, answer.text)
        self._set(self.parts, "\n\n".join(answer.texts))
        by = f"Answer by {model}; " if answer.result is not None else ""
        self.status.configure(text=f"{by}{answer.note}.", style="Small.TLabel")

    def _failed(self, exc: BaseException) -> None:
        if not self.alive():
            return
        self.busy = False
        self.b_ask.state(["!disabled"])
        text = str(exc) if isinstance(exc, SAFE_ERRORS) else f"Something went wrong ({type(exc).__name__}): {exc}"
        self.status.configure(text=text, style="Error.TLabel")


class StatsDialog(tk.Toplevel):
    """The numbers of a saved chat (`chatsim stats`): messages, months, busiest hours, reply delays."""

    def __init__(self, app: App, pid: str):
        super().__init__(app.root)
        self.app, self.pid = app, pid
        px = app.px
        name = next((p["label"] for p in app.persons if p["id"] == pid), pid)
        self.title(f"Statistics: {name}")
        self.transient(app.root)
        body = ttk.Frame(self, padding=px(14))
        body.pack(fill="both", expand=True)
        self.text = tk.Text(body, width=96, height=20, wrap="word", state="disabled")
        self.text.pack(fill="both", expand=True)
        ttk.Button(body, text="Close", command=self.destroy).pack(anchor="e", pady=(px(8), 0))
        self.shown = ""
        self._show("Counting…")
        app.run_bg(lambda: app.core.stats_text(pid), done=self._show, fail=lambda e: self._show(str(e)))

    def _show(self, text: str) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self.shown = text
        AskDialog._set(self.text, text)


class SettingsDialog(tk.Toplevel):
    """This PC's settings with plain labels, on two tabs; an empty field means automatic."""

    CHOICES = SETTING_CHOICES           # shared with the web page (app.py)
    TABS = SETTING_GROUPS

    def __init__(self, app: App):
        super().__init__(app.root)
        self.app = app
        px = app.px
        self.title("Settings for this PC")
        self.transient(app.root)
        body = ttk.Frame(self, padding=px(14))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="An empty field means automatic. Changes apply from the next reply on. The settings stay "
                             "on this PC (data folder), never in git or in packs.", wraplength=px(620),
                  justify="left").pack(anchor="w", pady=(0, px(8)))
        self.vars: Dict[str, tk.StringVar] = {}
        self.original: Dict[str, str] = {}
        models = app.overview.get("models", []) if app.overview else []
        self.lists = {"chat_model": [""] + [m.tag for m in models if m.kind == "chat" and m.installed],
                      "embedding_model": [""] + [m.tag for m in models if m.kind == "embedding" and m.installed],
                      "tier": [""] + [t["name"] for t in app.core.tiers.get("tiers", [])]}
        rows = {r["key"]: r for r in app.core.settings_rows()}
        self.tabs = ttk.Notebook(body)
        self.tabs.pack(fill="both", expand=True)
        for n, (title, keys) in enumerate(self.TABS):
            page = ttk.Frame(self.tabs, padding=px(10))
            self.tabs.add(page, text=title)
            keys = [k for k in keys if k in rows]
            if n == len(self.TABS) - 1:                  # a setting added later still shows up
                keys += [k for k in rows if not any(k in ks for _, ks in self.TABS)]
            for i, key in enumerate(keys):
                self._row(page, 2 * i, rows[key])
        buttons = ttk.Frame(body)
        buttons.pack(anchor="e", pady=(px(12), 0))
        ttk.Button(buttons, text="Save", command=self.save).pack(side="left", padx=(0, px(6)))
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="left")

    def _row(self, page: ttk.Frame, row: int, r: Dict[str, Any]) -> None:
        px, key = self.app.px, r["key"]
        var = tk.StringVar(value=r["value"])
        self.vars[key], self.original[key] = var, r["value"]
        ttk.Label(page, text=r["label"]).grid(row=row, column=0, sticky="w", padx=(0, px(10)), pady=(px(3), 0))
        if key in ("chat_model", "embedding_model"):
            w: Any = ttk.Combobox(page, textvariable=var, values=self.lists[key], width=30)
        elif key == "tier":
            w = ttk.Combobox(page, textvariable=var, values=self.lists["tier"], state="readonly", width=30)
        elif key in self.CHOICES:
            w = ttk.Combobox(page, textvariable=var, values=self.CHOICES[key], state="readonly", width=30)
        else:
            w = ttk.Entry(page, textvariable=var, width=32)
        w.grid(row=row, column=1, sticky="w", pady=(px(3), 0))
        ttk.Label(page, text=f"automatic: {r['automatic']} · {r['help']}", style="Small.TLabel", wraplength=px(430),
                  justify="left").grid(row=row + 1, column=1, sticky="w")

    def changes(self) -> Dict[str, str]:
        return {k: v.get().strip() for k, v in self.vars.items() if v.get().strip() != self.original[k]}

    def save(self) -> None:
        changes = self.changes()
        if changes:
            try:
                self.app.core.save_settings(changes)
            except SettingsError as exc:
                messagebox.showerror("Settings", str(exc), parent=self)
                return
        self.destroy()
        if changes:
            self.app.after_settings()


class PassphraseDialog(tk.Toplevel):
    def __init__(self, app: App, title: str, text: str, confirm: bool):
        super().__init__(app.root)
        px = app.px
        self.title(title)
        self.transient(app.root)
        self.resizable(False, False)
        self.result: Optional[str] = None
        self.confirm = confirm
        body = ttk.Frame(self, padding=px(14))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=text, wraplength=px(380), justify="left").grid(row=0, column=0, columnspan=2, sticky="w")
        self.first, self.second = tk.StringVar(), tk.StringVar()
        ttk.Label(body, text="Passphrase:").grid(row=1, column=0, sticky="w", pady=(px(8), 0))
        e1 = ttk.Entry(body, textvariable=self.first, show="•", width=32)
        e1.grid(row=1, column=1, sticky="w", pady=(px(8), 0))
        if confirm:
            ttk.Label(body, text="Again:").grid(row=2, column=0, sticky="w", pady=(px(4), 0))
            ttk.Entry(body, textvariable=self.second, show="•", width=32).grid(row=2, column=1, sticky="w", pady=(px(4), 0))
        self.error = ttk.Label(body, text="", style="Error.TLabel")
        self.error.grid(row=3, column=0, columnspan=2, sticky="w")
        buttons = ttk.Frame(body)
        buttons.grid(row=4, column=0, columnspan=2, sticky="e", pady=(px(10), 0))
        ttk.Button(buttons, text="OK", command=self.ok).pack(side="left", padx=(0, px(6)))
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="left")
        self.bind("<Return>", lambda e: self.ok())
        self.bind("<Escape>", lambda e: self.destroy())
        e1.focus_set()

    def ok(self) -> None:
        first = self.first.get()
        if self.confirm and len(first) < MIN_PASSPHRASE:
            self.error.configure(text=f"Use at least {MIN_PASSPHRASE} characters.")
            return
        if self.confirm and first != self.second.get():
            self.error.configure(text="The two passphrases differ.")
            return
        if not first:
            return
        self.result = first
        self.destroy()


def ask_passphrase(app: App, title: str, text: str, confirm: bool) -> Optional[str]:
    dialog = PassphraseDialog(app, title, text, confirm)
    dialog.grab_set()
    dialog.wait_window()
    return dialog.result


def run_gui(vault: Vault, model: Optional[str] = None, examples: Optional[int] = None, retrieval: str = "auto",
            import_file: Optional[Path] = None) -> int:
    set_dpi_awareness()
    root = tk.Tk()
    _OPEN_WINDOWS.append(App(root, vault, model=model, examples=examples, retrieval=retrieval, import_file=import_file))
    root.mainloop()
    return 0
