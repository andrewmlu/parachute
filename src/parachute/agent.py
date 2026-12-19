"""The loop: read the page, stream one decision, run each action the moment its line arrives, repeat until done."""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from dataclasses import asdict, dataclass, field, replace
from importlib.resources import files
from pathlib import Path

from . import actions as A
from . import plugins
from .browser import ActionError, Observation, Tab
from .capture import Recorder
from .cdp import CDP, CDPError
from .models import Decider, Reply, Usage
from .plugins import Handoff

MODES = json.loads(files("parachute").joinpath("modes.json").read_text())["modes"]
PRICES = json.loads(files("parachute").joinpath("prices.json").read_text())


def mode_settings(name: str, **overrides) -> dict:
    if name not in MODES:
        raise ValueError(f"unknown mode {name!r}; choose from {', '.join(MODES)}")
    return {**MODES[name], **{k: v for k, v in overrides.items() if v is not None}, "name": name}


def cost_usd(model: str, usage: Usage, tier: str | None = None) -> float | None:
    """API-equivalent dollars for usage, from prices.json; None for a model it doesn't list."""
    p = PRICES["models"].get(model.split("/")[-1])
    if not p:
        return None
    dollars = ((usage.input - usage.cached) * p["input"] + usage.cached * p["cached"] + usage.output * p["output"]) / 1e6
    return round(dollars * PRICES["tier_multiplier"].get(tier or "", 1.0), 6)


@dataclass
class Task:
    goal: str
    start: str | None = None
    hints: str = ""
    id: str = "task"
    no_goto: bool = False
    read_only: bool = True           # refuse clicks on controls that buy, send, post, delete or sign in
    approve: list[str] = field(default_factory=list)   # risky clicks the caller allows, each once (label match)
    gate: bool = False               # an unapproved risky click stops the run for the caller instead of being refused
    files: list[str] = field(default_factory=list)     # files the run may upload, and no others
    out: str | None = None           # a JSON-lines file the save action appends items to


# What a read-only run never clicks. Matching the label is crude on purpose: a refused harmless link costs a step,
# a pressed "Buy Now" can't be undone.
RISKY = re.compile(r"\b(buy|add to (cart|basket|bag|list|registry|wish ?list)|place (your )?order|check ?out|proceed to"
                   r"|purchase|pay|subscribe|send|post|publish|tweet|reply|delete|remove|follow|like|sign ?(in|up)"
                   r"|log ?in|register|confirm|1-click|one-click)\b", re.I)

# The model never types a secret: a password, card number, CVC, card expiry or one-time code.
SECRET = "refused to type into a {kind} field ({label}): the caller's credential store fills it, not the model"


@dataclass
class Result:
    task: str
    mode: str
    model: str
    done: bool
    answer: str | None
    final_url: str
    final_text: str
    steps: int
    actions: int
    wall_s: float
    model_s: float
    first_token_s: list[float]
    usage: dict
    cost_usd: float | None
    gotos: int
    log: str | None
    error: str | None = None
    status: str = "done"             # done | failed | max_steps | timeout | over_budget | stopped | handoff | error
    reason: str | None = None        # why it did not finish, in words
    image: str | None = None         # a full-page screenshot of where the run ended, taken as it ended
    page_text: str | None = None     # that page's text, saved beside the image
    tab: str | None = None           # the tab's target id, when the tab was left open (a hand-off, or --keep-tab)
    handoff: dict | None = None      # what the plugin that handed off says the page shows
    pages: list[dict] = field(default_factory=list)      # each page read: step, title, url, image and text paths
    key_pages: list[dict] = field(default_factory=list)  # the pages that hold what was asked for, and why
    downloads: list[dict] = field(default_factory=list)  # files the run downloaded: url, name, state, path, folder
    out: str | None = None           # the file saved items went to
    saved: int = 0                   # how many items the run saved there
    history: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    timeline: list[dict] = field(default_factory=list)


def allowed(task: Task) -> list[str]:
    """The files a run may upload, as absolute paths."""
    return [str(Path(f).expanduser().resolve()) for f in task.files]


def short_url(url: str, limit: int = 100) -> str:
    """An address as the model reads it: a checkout's can run to 1,500 characters and would be repeated in every later
    prompt, and its start names the page. Results and logs keep it whole."""
    return url if len(url) <= limit else url[:limit] + "…"


def page_name(obs: Observation) -> str:
    """How a page is named in the history and in find results: the title alone can't tell apart pages that share one."""
    return f"{obs.title} ({short_url(obs.url)})" if obs.title else short_url(obs.url)


READ_ALL = 20000          # characters of page text a {"read": "all"} shows on the next turn
RECORD_SHOT_S = 1.0       # longest a frame kept only for the record may hold up the run's input (a capture takes 0.1 s)
FULL_SHOT_S = 2.0         # longest a full-page picture may take (0.2-0.5 s, or about 9 s when the tab is slow to draw)
SCROLLED_PAST = 8000      # characters of text a scroll dropped from the page that stay in view, the earliest kept


def plain_lines(text: str) -> list[str]:
    """A page read's lines without element numbers, which shift whenever elements come or go."""
    return [" ".join(re.sub(r"\[\d+\]|(?<=\[)\d+ ?", "", t).split()) for t in text.splitlines()]


def page_window(obs: Observation, budget: int | None, whole: int = 0, at: int | None = None) -> str:
    """The part of the page text the model sees: all of it within budget or within whole (a page short enough to read
    at once, so no turn goes to asking for the rest), else a window around the viewport, or around at (a find's first
    hit) when given."""
    text = obs.text
    if not budget or len(text) <= max(budget, whole):
        return text
    anchor, y = 0, obs.scroll.get("y", 0)
    if at is not None:
        anchor = at
    elif y > 0:
        # Where the scroll position puts the viewport in the text. A fixed header or sidebar is always in view and
        # sits at the start of the text, so the in-view element nearest that guess is what is on screen.
        guess = len(text) * y / max(obs.scroll.get("height", 0), 1)
        in_view = [e["at"] for e in obs.elements if e.get("inView")]
        anchor = min(in_view, key=lambda at: abs(at - guess)) if in_view else int(guess)
    start = max(0, min(anchor - budget // 5, len(text) - budget))
    end = start + budget
    head = f"…({start} characters above)\n" if start else ""
    tail = (f"\n…({len(text) - end} more characters below: read all, find, scroll, or click by visible text)"
            if end < len(text) else "")
    return head + text[start:end] + tail


def find_in(text: str, phrase: str, limit: int = 6, around: int = 160) -> tuple[str, list[int], str]:
    """Every place a phrase appears in the page text, with the text around it (element marks included). A phrase
    found nowhere, as when the page writes it another way ("∪-shaped", "December 16, 2021"), falls back to its longest
    word that is there. Returns what the model reads, where the hits are, and the text they match."""
    low = text.lower()

    def places(key: str) -> list[int]:
        hits, i = [], low.find(key) if key else -1
        while i >= 0:
            hits.append(i)
            i = low.find(key, i + max(1, len(key)))
        return hits
    key = phrase.lower().strip()
    hits, used = places(key), key
    head = f'Found "{phrase}" {len(hits)} time{"" if len(hits) == 1 else "s"} on this page'
    if not hits:
        words = [w for w in dict.fromkeys(w.lower() for w in re.findall(r"\w{4,}", phrase)) if w != key]
        for word in sorted(words, key=len, reverse=True):              # longest first; ties in phrase order
            if hits := places(word):
                used = word
                head += f'; its word "{word}" {len(hits)} time{"" if len(hits) == 1 else "s"}'
                break
    shown = []
    for i in hits[:limit]:
        a, b = max(0, i - around), min(len(text), i + len(used) + around)
        shown.append(("…" if a else "") + text[a:b].replace("\n", " ") + ("…" if b < len(text) else ""))
    more = f" (first {limit} shown)" if len(hits) > limit else ""
    return head + (":\n" + "\n".join(f"- {x}" for x in shown) + more if hits else "."), hits, used


def prompt(task: Task, history: list[str], obs: Observation, settings: dict, notes: list[str] = (),
           found: list[str] = (), closing: str = "", seen: list[int] = (), at: int | None = None,
           past: list[str] = ()) -> str:
    lines = [f"Task: {task.goal}"]
    if task.hints:
        lines.append(f"Hints: {task.hints}")
    if task.no_goto:
        lines.append("Rule: do not use goto; reach pages by clicking.")
    approved = ", ".join(json.dumps(a, ensure_ascii=False) for a in task.approve)
    if task.read_only and task.gate:
        lines.append("Rule: clicks that buy, add to a cart or list, send, post, delete or sign in stop the run until "
                     "the caller approves them, so make one only when the task needs it."
                     + (f" Approved by the caller, once each: {approved}." if approved else ""))
    elif task.read_only:
        lines.append("Rule: read only. Never buy, add to a cart or list, send, post, delete or sign in; such clicks "
                     + (f"are refused, except these, approved by the caller, once each: {approved}." if approved
                        else "are refused."))
    if task.files:
        lines.append("Files you may upload: " + ", ".join(json.dumps(f, ensure_ascii=False) for f in allowed(task)))
    if task.out:
        lines.append("Save every item the page shows, in page order, with save, before leaving the page; an item "
                     "saved again is skipped. They go to the caller's file, so done only needs a short summary.")
    if history:            # before the notes: the steps only grow, so the prompt's start stays cacheable
        lines.append("Steps so far:\n" + "\n".join(history))
    if notes:
        lines.append("Your notes:\n" + "\n".join(f"- {n}" for n in notes))
    where = f"Current page: {obs.title} — {short_url(obs.url)}"
    if obs.scroll.get("height", 0) > obs.scroll.get("viewport", 0) * 1.2:
        where += f" (scrolled to {obs.scroll['y']} of {obs.scroll['height']} px)"
    if seen:               # a page shows the same on a second visit: what it lacked then, it lacks now
        where += f" (you were here before, at step{'s' * (len(seen) > 1)} {', '.join(map(str, seen))})"
    lines.append(where)
    if settings["read"] == "text":
        if past:
            lines.append("Earlier on this page, scrolled out of it (a feed drops what it scrolls past):\n" + "\n".join(past))
        lines.append(page_window(obs, settings.get("text_budget"), settings.get("text_whole", 0), at))
    lines += found
    if closing:
        lines.append(f"Only {closing} left. If the task cannot be finished in that, end with done now, giving "
                     "everything found so far and saying what is missing.")
    lines.append("Reply with the JSON object of actions.")
    return "\n".join(lines)


class Runner:
    def __init__(self, task: Task, decider: Decider, settings: dict, tab: Tab, recorder: Recorder | None,
                 max_steps: int = 25, log=None, sleep=asyncio.sleep, timeout_s: float | None = None,
                 max_cost: float | None = None, history: list[str] | None = None, notes: list[str] | None = None,
                 progress=None, inbox=None):
        self.sleep = sleep
        self.inbox = inbox or (lambda: [])          # messages from whoever started the run: steer or stop
        self.task, self.decider, self.s, self.tab, self.rec = task, decider, settings, tab, recorder
        self.max_steps, self.log = max_steps, log or (lambda msg: None)
        self.timeout_s, self.max_cost, self.progress = timeout_s, max_cost, progress
        self.history: list[str] = list(history or [])   # earlier steps, when resuming a run
        self.notes: list[str] = list(notes or [])       # what the model chose to keep from pages it has left
        self.failed: str | None = None
        self.deciding: list[asyncio.Future] = []      # replies whose usage is not counted yet
        self.usage = Usage()
        self.model_s = 0.0
        self.first_tokens: list[float] = []
        self.answer: str | None = None
        self.done = False
        self.want_image = False
        self.read_all = False       # the model asked for the whole page text on its next turn
        self.uncapped = False       # the last reply hit the reply-length limit, so this one has none
        self.found: list[str] = []                    # find results, shown on the next turn
        self.found_at: tuple[str, int] | None = None   # a find's first hit (page, place): the next window goes there
        self.visits: dict[str, list[int]] = {}        # each page's address (no #part): the steps that read it
        self.last_read: tuple[str, list[str]] | None = None   # the page last read (address, lines), to see what a scroll drops
        self.scrolled = self.changed = False          # since that read: a scroll; anything else that changes the page
        self.scrolled_past: list[str] = []            # lines a scroll dropped from this page, shown until the page changes
        self.plugins = plugins.load()
        self.url = ""
        self.actions_run = 0
        self.gotos = 0
        self.timeline: list[dict] = []
        self.t0 = time.perf_counter()
        self.pages: list[dict] = []
        self.key_pages: list[dict] = []
        self.cache_key = f"parachute-{uuid.uuid4().hex[:12]}"
        self.pending: list[asyncio.Future] = []
        self.confirm: dict | None = None              # the risky click the gate stopped at, for the caller
        self.out = Path(task.out).expanduser().resolve() if task.out else None
        # Every item in the output file, to skip exact repeats; a resumed run's file already holds some.
        self.saved_keys = {self.item_key(line) for line in self.out.read_text().splitlines() if line.strip()} \
            if self.out and self.out.is_file() else set()
        self.saved = len(self.saved_keys)             # items in the file, this run's and any before it

    def mark(self, kind: str, **info):
        self.timeline.append({"t": round(time.perf_counter() - self.t0, 3), "kind": kind, **info})

    async def save_frame(self, obs: Observation, step: int, trigger: str, shot: asyncio.Task | None,
                         read_text: str | None, full_page: bool = False) -> dict | None:
        if not self.rec:
            return None
        jpeg, err = None, None
        try:
            jpeg = await shot if shot else await self.tab.screenshot(full_page=full_page,
                                                                    timeout=FULL_SHOT_S if full_page else 5)
        except Exception as e:  # a frame that fails to capture is noted, never fatal
            err = str(e)[:200]
        row = self.rec.frame(jpeg, tab=self.tab.target_id, url=obs.url, title=obs.title, trigger=trigger, step=step,
                             text=obs.text, read_text=read_text, ts_ns=obs.ts_ns, shot_error=err,
                             read_ms=obs.read_ms, text_file=True)
        image = row.get("image") or row.get("image_same_as")
        page = {"step": step, "title": obs.title, "url": obs.url, "image": str(self.rec.dir / image) if image else None,
                "text": str(self.rec.dir / row["text_file"])}
        if self.pages and self.pages[-1]["url"] == obs.url:   # still on that page: its latest picture and text
            self.pages[-1] = {**page, "step": self.pages[-1]["step"], "image": page["image"] or self.pages[-1]["image"]}
        else:
            self.pages.append(page)
        return row

    async def act(self, a: dict, step: int, page_nav: int) -> dict:
        """Run one action. Returns what happened; raises nothing for an action that merely fails."""
        v = A.verb(a)
        target = a.get(v)
        info: dict = {"action": a}
        await self.tab.ready()
        if self.tab.nav_count != page_nav and not (self.s["batch"] == "chain" and A.by_text(a)):
            return {**info, "skipped": "page changed"}
        try:
            if v == "click":
                if isinstance(target, list):
                    scale = self.s.get("image_scale") or 1.0
                    x, y = target[0] / scale, target[1] / scale
                    info["label"] = await self.tab.label_at(x, y)    # for the guard and the plugins alike
                else:
                    i = await self.tab.resolve(target)
                    p = await self.tab.point(i)
                    if p.get("tag") == "INPUT" and p.get("type") == "file":
                        raise ActionError(f"element {i} ({p['label']}) is a file input: " +
                                          ("give it a file with upload" if self.task.files else
                                           "this task has no files to upload"))
                    x, y, info["label"] = p["x"], p["y"], p["label"]
                    info.update(w=round(p.get("w", 0)), h=round(p.get("h", 0)))   # the element's box, for replays
                    if p.get("moved") and self.rec:   # the page scrolled to it: keep a frame that shows where it is
                        await self.frame_after(step)
                await self.guard(info.get("label") or "", "click", step, info)
                info.update(x=round(x), y=round(y))
                if isinstance(target, list) or p.get("hit", True):
                    before = self.tab.nav_count
                    await self.tab.mouse_click(x, y)
                    if not isinstance(target, list) and p.get("goes"):
                        await self.tab.settle(quiet_ms=self.s.get("quiet_ms", 150))
                        if self.tab.nav_count == before:   # a link click that went nowhere (the page shifted)
                            info["dom_click"] = True
                            await self.tab.dom_click(i)
                else:                         # something covers it or it moved: click the element itself
                    info["dom_click"] = True
                    await self.tab.dom_click(i)
            elif v == "type":
                if target != "focused":
                    i = await self.tab.resolve(target, fields_only=not isinstance(target, int))
                    p = await self.tab.point(i)
                    if p.get("tag") not in ("INPUT", "TEXTAREA", "SELECT") and not p.get("editable"):
                        raise ActionError(f"element {i} ({p['label']}) is not a text field")
                    if p.get("secret"):
                        raise ActionError(SECRET.format(kind=p["secret"], label=p["label"]))
                    info.update(x=round(p["x"]), y=round(p["y"]), label=p["label"])
                    await self.tab.mouse_click(p["x"], p["y"])
                    await self.tab.focus_clear(i)
                else:
                    if kind := await self.tab.focused_secret():
                        raise ActionError(SECRET.format(kind=kind, label="the focused field"))
                    await self.tab.send("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "a", "code": "KeyA",
                                                                   "commands": ["selectAll"]})
                await self.tab.type_text(str(a.get("text", "")))
                if a.get("enter"):
                    await self.guard_key(None if target == "focused" else i, "Enter", step, info)
                    await self.tab.key("Enter")
            elif v == "upload":
                path = self.upload_path(a.get("file"))
                i = await self.tab.resolve(target)
                info["label"] = (await self.tab.point(i))["label"]
                await self.guard(info["label"], "click", step, info)   # a control that is no file input is clicked
                await self.tab.upload(i, path)
            elif v == "select":
                i = await self.tab.resolve(target, fields_only=not isinstance(target, int))
                p = await self.tab.point(i)
                info.update(x=round(p["x"]), y=round(p["y"]), label=p["label"])
                await self.tab.select(i, str(a.get("option", "")))
            elif v == "key":
                if str(target).rpartition("+")[2] in ("Enter", "Space", " "):   # Meta+Enter posts in many apps
                    await self.guard_key(None, str(target), step, info)
                await self.tab.key(str(target))
            elif v == "hover":
                i = await self.tab.resolve(target, anywhere=True)     # a picture is hovered, though not numbered
                p = await self.tab.point(i)
                info.update(x=round(p["x"]), y=round(p["y"]), label=p["label"])
                # What the hover showed, kept in the history: a plan that clicks on at once never reads it otherwise.
                # Lines are compared without element numbers, which shift when the hover adds elements.
                before = set(plain_lines((await self.tab.observe()).text))
                await self.tab.hover(p["x"], p["y"])
                await self.wait_after_action()
                shown = [t for t in plain_lines((await self.tab.observe()).text) if t and t not in before]
                info["shows"] = " ".join(shown)[:160] or None
            elif v == "scroll" and a.get("at") is not None:      # inside a box that scrolls on its own
                i = await self.tab.resolve(a["at"], anywhere=True)
                p = await self.tab.point(i)
                info.update(x=round(p["x"]), y=round(p["y"]), label=p["label"])
                await self.tab.scroll(str(target), p["x"], p["y"])
            elif v == "scroll":
                await self.tab.scroll(str(target))
            elif v == "goto":
                self.gotos += 1
                await self.tab.goto(str(target))
            elif v == "back":
                if await self.tab.history_index() <= self.first_entry:
                    raise ActionError("there is no earlier page in this run")
                await self.tab.send("Runtime.evaluate", {"expression": "history.back()"})
            elif v == "wait":
                try:
                    seconds = float(target or 1)
                except (TypeError, ValueError):            # a text to wait for, not a number of seconds
                    if not await self.tab.wait_text(str(target)):
                        raise ActionError(f"{str(target)!r} did not appear within 15 s") from None
                else:
                    await self.sleep(min(seconds, 5))
            elif v == "look":
                self.want_image = True
                return info
            elif v == "read":
                self.read_all = True
                return info
            elif v == "save":
                rows = target if isinstance(target, list) else [target]
                if not self.out:
                    raise ActionError("this task has no output file")
                if isinstance(target, dict) and set(target) == {"cols", "rows"}:    # the field names once
                    cols, given = target["cols"], target["rows"]
                    if not isinstance(cols, list) or not cols or not all(isinstance(c, str) for c in cols) or \
                            not isinstance(given, list) or not all(isinstance(r, list) and len(r) == len(cols) for r in given):
                        raise ActionError("save with cols takes rows that each have one value per column")
                    rows = [dict(zip(cols, r, strict=True)) for r in given]
                if not rows or not all(isinstance(r, dict) for r in rows):
                    raise ActionError("save takes an object or a list of objects")
                new = []
                for r in rows:                # an exact repeat, as when a page is read again, is skipped
                    if (key := self.item_key(r)) not in self.saved_keys:
                        self.saved_keys.add(key)
                        new.append(r)
                self.out.parent.mkdir(parents=True, exist_ok=True)
                with self.out.open("a") as f:
                    f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in new))
                self.saved += len(new)
                info.update(saved=len(new), repeats=len(rows) - len(new), total=self.saved)
            elif v == "keep":
                here = await self.tab.observe()
                await self.save_frame(here, step, "keep", None, None, full_page=True)
                page = self.pages[-1] if self.rec else {"step": step, "title": here.title, "url": here.url}
                self.key_pages.append({**page, "why": str(target)[:200]})
            elif v == "find":
                page = await self.tab.observe()
                shown, hits, used = find_in(page.text, str(target))
                self.found.append(f"On {page_name(page)}: " + shown)
                if hits and (not self.found_at or self.found_at[0] != page.url):   # the latest page's first hit
                    self.found_at = (page.url, hits[0])
                i = hits[0] if hits else -1             # the first hit stays in the history
                info.update(page=short_url(page.url), kept=" ".join(page.text[max(0, i - 40):i + len(used) + 80].split())
                            if i >= 0 else None)
                info["label"] = self.found[-1].split(":")[1].strip()
        except (ActionError, CDPError) as e:
            info["error"] = str(e)[:200]
        self.actions_run += 1
        if not info.get("error"):            # what changed the page since its last read: a scroll alone, or more
            self.scrolled = self.scrolled or v == "scroll"
            self.changed = self.changed or v in ("click", "type", "select", "key", "back", "goto", "upload", "hover")
        if self.rec:
            self.rec.event("action", step=step, **info)
        self.mark("action", step=step, action=A.describe(a, info))
        if v in ("click", "key", "select", "back", "scroll", "upload") or (v == "type" and a.get("enter")):
            await self.wait_after_action()      # a hover has waited already, before reading what it showed
        self.tab.accept_next = False
        if self.rec:                          # what the action led to, kept off the critical path
            self.pending.append(asyncio.ensure_future(self.frame_after(step)))
        return info

    async def wait_after_action(self):
        if self.s["wait"] == "fixed":
            await self.sleep(self.s.get("fixed_wait_ms", 1000) / 1000)
        else:
            await self.tab.settle(quiet_ms=self.s.get("quiet_ms", 150))

    async def guard(self, label: str, doing: str, step: int, info: dict, risky: bool = False):
        """Let a risky step through only as the caller allows: a plugin's refusal always stands; a read-only run
        refuses a risky label unless an approval names it, or with the gate stops for the caller to decide."""
        for plugin in self.plugins:
            if hasattr(plugin, "before_click") and (no := plugin.before_click(label, self.url)):
                raise ActionError(no)
        if not (self.task.read_only and (risky or RISKY.search(label))):
            return
        if approved := self.use_approval(label):
            info["approved"] = approved
            self.tab.accept_next = True      # the one confirm this step raises is answered OK (until the settle)
        elif self.task.gate:                  # the caller decides; the model never approves its own step
            here = await self.tab.evaluate("({url: location.href, title: document.title})") or {}
            self.confirm = {"label": label, "url": here.get("url", self.url), "tab": self.tab.target_id, "step": step}
            raise ActionError(f"stopped for the caller's approval to {doing} {label!r}")
        else:
            raise ActionError(f"read-only: refused to {doing} {label!r}")

    async def guard_key(self, i: int | None, key: str, step: int, info: dict):
        """Enter (or Space) presses the focused button or link, and in a field it submits the form: held to the same
        rule as a click on that button. Control or Meta+Enter in a field with no form sends in many apps (a post box,
        a chat), with no button to read, so it is held to the rule as a send, approved by the key's name."""
        pressed = await self.tab.pressed(i)
        mods = key.rpartition("+")[0].lower()
        if pressed.get("label"):
            await self.guard(pressed["label"], "press", step, info)
        elif pressed.get("editable") and not pressed.get("form") and any(m in mods for m in ("control", "ctrl",
                                                                                               "meta", "cmd", "command")):
            await self.guard(key, "press", step, info, risky=True)

    def upload_path(self, given) -> str:
        """The allowed file an upload names (by any path to it), or the only one when it names none."""
        ok = allowed(self.task)
        if not ok:
            raise ActionError("this task has no files to upload")
        if not given and len(ok) == 1:
            return ok[0]
        if given and (path := str(Path(str(given)).expanduser().resolve())) in ok:
            return path
        raise ActionError(f"{given!r} is not a file the caller allowed")

    @staticmethod
    def item_key(item) -> str:
        """One saved item, the same whatever the order of its fields (a line of the file, or an object)."""
        try:
            return json.dumps(json.loads(item) if isinstance(item, str) else item, sort_keys=True, ensure_ascii=False)
        except ValueError:
            return item

    def use_approval(self, label: str) -> str | None:
        """The caller's approval that names this label (case and spacing aside), used up as it is."""
        norm = lambda t: " ".join(str(t).split()).lower()  # noqa: E731
        for k, text in enumerate(self.task.approve):
            if norm(text) and norm(text) == norm(label):
                self.task = replace(self.task, approve=self.task.approve[:k] + self.task.approve[k + 1:])
                return text
        return None

    async def frame_after(self, step: int):
        ts = time.time_ns()
        try:
            jpeg = await self.tab.screenshot(timeout=RECORD_SHOT_S)
            where = await self.tab.evaluate("({url: location.href, title: document.title})") or {}
        except Exception as e:  # a missed frame is noted, never fatal
            self.rec.frame(None, tab=self.tab.target_id, url="", title="", trigger="action", step=step, ts_ns=ts,
                           shot_error=str(e)[:200])
            return
        self.rec.frame(jpeg, tab=self.tab.target_id, url=where.get("url", ""), title=where.get("title", ""),
                       trigger="action", step=step, ts_ns=ts)

    def closing(self, n: int) -> str:
        """What is left of the step or time limit once it is nearly used, so a long run hands in what it found."""
        steps = self.last_step - n + 1
        secs = self.timeout_s - (time.perf_counter() - self.t0) if self.timeout_s else None
        if secs is not None and secs < max(45, 0.15 * self.timeout_s):
            return f"about {max(0, round(secs))} seconds"
        return "" if steps > 3 else f"{steps} step" + "s" * (steps > 1)

    async def step(self, n: int, obs: Observation) -> None:
        s = self.s
        image_needed = s["image"] == "always" or self.want_image or (s["image"] == "auto" and len(obs.text) < 200)
        self.want_image = False
        if (self.read_all or self.out) and s.get("text_budget"):   # saving items needs all of them in view
            s = {**s, "text_budget": max(s["text_budget"], READ_ALL)}
        self.read_all = False
        scale = s.get("image_scale") or 1.0
        model_shot = image_needed and scale == 1.0          # the frame kept for the record is the model's picture
        frame_shot = asyncio.ensure_future(self.tab.screenshot(scale=1.0, timeout=5 if model_shot else RECORD_SHOT_S)) \
            if self.rec or model_shot else None
        key = obs.url.split("#")[0]
        visits = self.visits.setdefault(key, [])
        arrived = not self.last_read or self.last_read[0] != key     # more steps on the same page are no new visit
        at = self.found_at[1] if self.found_at and self.found_at[0] == obs.url else None
        self.keep_scrolled_past(obs)
        parts: list = [prompt(self.task, self.history, obs, s, self.notes, self.found, self.closing(n),
                              visits if arrived else [], at, self.scrolled_past)]
        if arrived:
            visits.append(n)
        self.found, self.found_at = [], None
        if image_needed:
            parts.append(await frame_shot if model_shot else await self.tab.screenshot(scale=scale))
        saving = asyncio.ensure_future(self.save_frame(obs, n, "observe", frame_shot, parts[0]))
        reply = Reply()
        parser = A.StreamParser()
        page_nav = self.tab.nav_count
        results: list[dict] = []
        noted: list[str] = []                         # history marks for notes taken; notes are not actions
        queued: list[dict] = []
        stop = False

        async def handle(a: dict) -> bool:
            if "done" in a and self.found:    # the answer waits for the find results the model has not seen
                return True
            if "done" in a:
                self.done, self.answer = True, str(a["done"])
                return True
            if "fail" in a:
                self.failed = str(a["fail"])
                return True
            if "note" in a:
                self.notes.append(str(a["note"])[:500])
                noted.append("note")
                return False
            if s["batch"] == "one" and results:
                return True
            r = await self.act(a, n, page_nav)
            results.append(r)
            # A broken plan needs a fresh look; stale actions after a page load just drop out (a later done counts).
            return bool(self.confirm) or (bool(r.get("error")) and s["batch"] == "chain")

        self.mark("decide", step=n, image=image_needed, prompt_chars=len(parts[0]))
        cap = None if self.uncapped or self.out else s.get("max_output")   # saving many items needs long replies
        extra = ("upload",) * bool(self.task.files) + ("save",) * bool(self.out)
        stream = self.decider.stream(A.instructions(s["read"], s["batch"], extra), parts, reply, effort=s.get("effort"),
                                     tier=s.get("tier"), cache_key=self.cache_key, max_output=cap)
        async for delta in stream:
            for a in parser.feed(delta):
                if s["stream_actions"]:
                    stop = await handle(a)
                else:
                    queued.append(a)
                if stop:
                    break
            if stop:
                break
        for a in queued:
            if await handle(a):
                break
        # The rest of a reply we stopped acting on still streams in the background, so its usage is counted
        # without holding up the next step.
        deciding = asyncio.ensure_future(self.finish_decision(n, stream, reply, image_needed, len(parts[0])))
        self.pending.append(deciding)
        self.deciding.append(deciding)
        await saving
        done_part = [A.describe(r["action"], r) for r in results if not r.get("skipped")] + noted
        self.uncapped = bool(cap) and not done_part and not self.done and reply.usage.output >= cap
        if self.uncapped:
            done_part = [f"(reply cut off at the {cap}-token reply limit; this reply has no limit)"]
        elif not done_part and not self.done and not self.failed:
            done_part = ["(no action)" if not reply.text.strip() else f"(unparsed reply: {reply.text.strip()[:80]})"]
        self.history.append(f"{n}. " + "; ".join(done_part))
        if self.failed:
            self.history[-1] += f" (gave up: {self.failed})"
        self.log(f"step {n}: {'; '.join(done_part) or 'done'} [first token {reply.first_token_s or 0:.1f}s]")

    def keep_scrolled_past(self, obs: Observation):
        """A feed (X, say) keeps only the posts near the viewport in the page, so what a scroll drops is gone from the
        next read: keep it in view, earliest first, until the page changes, so the run never scrolls back for it."""
        key, now = obs.url.split("#")[0], plain_lines(obs.text)
        if not self.last_read or self.last_read[0] != key:
            self.scrolled_past = []
        elif self.scrolled and not self.changed:      # a click (a tab in a one-page app, say) changes it otherwise
            here = set(now)
            kept = [t for t in self.scrolled_past if t not in here]           # what came back into the page is in it
            dropped = [t for t in dict.fromkeys(self.last_read[1]) if t and t not in here and t not in kept]
            self.scrolled_past, size = [], 0
            for t in kept + dropped:
                if size + len(t) > SCROLLED_PAST:
                    break
                self.scrolled_past.append(t)
                size += len(t) + 1
        self.last_read, self.scrolled, self.changed = (key, now), False, False

    async def finish_decision(self, n: int, stream, reply: Reply, image_sent: bool, prompt_chars: int):
        try:
            async for _ in stream:
                pass
        except asyncio.CancelledError:      # still talking after the run ended: cut it off and estimate its usage
            await stream.aclose()
            reply.usage = Usage(input=prompt_chars // 4 + (1200 if image_sent else 0), output=len(reply.text) // 4,
                                estimated=1)
        except Exception as e:  # the stream broke after we had what we needed; note it, keep going
            reply.text += f"\n(stream error after use: {str(e)[:120]})"
        self.usage.add(reply.usage)
        self.model_s += reply.total_s
        if reply.first_token_s is not None:
            self.first_tokens.append(round(reply.first_token_s, 3))
        self.mark("decided", step=n, first_token_s=reply.first_token_s, total_s=round(reply.total_s, 3),
                  usage=asdict(reply.usage))
        if self.rec:
            self.rec.event("decision", step=n, text=reply.text, usage=asdict(reply.usage), image_sent=image_sent,
                           first_token_s=reply.first_token_s, total_s=reply.total_s, tier=reply.tier)

    async def loop(self) -> Observation | None:
        if self.task.start:
            await self.tab.goto(self.task.start)
            await self.tab.settle(quiet_ms=self.s.get("quiet_ms", 150))
        self.mark("start")
        self.tab.accept_dialogs = not self.task.read_only
        self.tab.file_inputs = bool(self.task.files)
        self.first_entry = await self.tab.history_index()     # back never leaves the run's first page
        first = len(self.history) + 1
        self.last_step = first + self.max_steps - 1
        for n in range(first, first + self.max_steps):
            if self.max_cost is not None:          # count what the replies so far cost (a tail gets 1 s to finish)
                if unfinished := [f for f in self.deciding if not f.done()]:
                    await asyncio.wait(unfinished, timeout=1)
                spent = cost_usd(self.decider.model, self.usage, self.s.get("tier"))
                if spent is not None and spent >= self.max_cost:
                    self.stopped = ("over_budget", f"spent ${spent:.4f} of the ${self.max_cost} budget")
                    break
            if self.read_inbox():
                break
            obs = await self.observe(arrow=n > first)
            await self.step(n, obs)
            if self.confirm:
                label = self.confirm["label"]
                self.stopped = ("handoff", f"the next step clicks {label!r}, which needs the caller's approval: run "
                                           f"parachute resume with this run's id and --approve {label!r}")
                self.handoff = {"confirm": self.confirm}
                break
            if self.done or self.failed:
                break
        else:
            self.stopped = ("max_steps", f"used all {self.max_steps} steps without finishing")
        # Where it ended, for the history; no plugin acts on it, since no step follows and a plugin's hand-off here
        # would replace the outcome (a done, or a gate's confirm).
        return await self.observe(arrow=True, plugins=False)

    def read_inbox(self) -> bool:
        """Take in steers (shown with the task from the next step on) and stops. True means stop now."""
        for m in self.inbox():
            if "stop" in m:
                self.stopped = ("stopped", str(m["stop"] or "stopped by request"))
                return True
            if m.get("say"):
                said = str(m["say"])[:1000]
                hints = f"{self.task.hints}\n" if self.task.hints else ""
                self.task = replace(self.task, hints=f"{hints}From whoever started this run, follow it: {said}")
                self.history.append(f"(steered: {said})")
        return False

    async def observe(self, arrow: bool, plugins: bool = True) -> Observation:
        """Read the page, note where the last step led, and report progress (for a run that may be resumed)."""
        obs = await self.tab.observe()
        if arrow and self.history:
            self.history[-1] += f" → {page_name(obs)}"
        self.report(obs)               # before the plugins, so a run they hand off still says where it got to
        for plugin in self.plugins if plugins else ():
            if hasattr(plugin, "on_page") and (said := await plugin.on_page(self.tab, obs)):
                self.notes.append(said)
                obs = await self.tab.observe()
                self.report(obs)
        return obs

    def report(self, obs: Observation):
        self.url = obs.url
        if self.progress:
            self.progress({"url": obs.url, "title": obs.title, "tab": self.tab.target_id, "history": list(self.history),
                           "notes": list(self.notes), "usage": asdict(self.usage), "pages": self.pages,
                           "key_pages": self.key_pages})

    async def run(self) -> Result:
        error = None
        obs = None
        self.stopped: tuple[str, str] | None = None
        try:
            async with asyncio.timeout(self.timeout_s) as limit:
                obs = await self.loop()
        except Handoff as e:
            self.stopped = ("handoff", str(e))
            self.handoff = e.details
        except Exception as e:  # report, don't crash an unattended run
            if isinstance(e, TimeoutError) and limit.expired():
                self.stopped = ("timeout", f"stopped at the {self.timeout_s} s time limit")
            else:
                error = f"{type(e).__name__}: {e}"[:500]
        self.mark("end")
        if self.pending:                    # replies still streaming after done get 2 s, then are cut off
            _, late = await asyncio.wait(self.pending, timeout=2)
            for task in late:
                task.cancel()
            if late:
                await asyncio.wait(late, timeout=5)
        final: dict = {}
        try:   # where it ended, as a full-page picture and its text, however it ended (a hand-off included)
            obs = obs or await asyncio.wait_for(self.tab.observe(), 5)
            final = await asyncio.wait_for(self.save_frame(obs, len(self.history), "final", None, None,
                                                           full_page=True), 10) or {}
        except Exception:  # the page can't be read; the result still reports
            pass
        try:
            downloads = await self.tab.finish_downloads()
        except Exception:  # the result still reports, without them
            downloads = []
        if self.rec and downloads:
            self.rec.event("downloads", downloads=downloads)
        if self.stopped and self.stopped[0] == "handoff" and final and self.pages:
            self.key_pages.append({**self.pages[-1], "why": self.stopped[1]})   # the page the plugin stopped on
        if error:
            status, reason = "error", error
        elif self.done:
            status, reason = "done", None
        elif self.failed:
            status, reason = "failed", self.failed
        else:
            status, reason = self.stopped or ("max_steps", "stopped without finishing")
        wall = time.perf_counter() - self.t0
        folder = self.rec.dir if self.rec else None
        image = final.get("image") or final.get("image_same_as")
        image = str(folder / image) if folder and image else \
            (self.pages[-1]["image"] if final and self.pages and self.pages[-1]["url"] == obs.url else None)   # too slow to draw: the last picture of that page
        return Result(handoff=getattr(self, "handoff", None), pages=self.pages, downloads=downloads, saved=self.saved,
                      out=str(self.out) if self.out else None, key_pages=self.key_pages, image=image,
                      page_text=str(folder / final["text_file"]) if folder and final.get("text_file") else None,
                      task=self.task.id, mode=self.s["name"], model=self.decider.model, done=self.done,
                      answer=self.answer, final_url=obs.url if obs else "", final_text=obs.text if obs else "",
                      steps=len(self.history), actions=self.actions_run, wall_s=round(wall, 3),
                      model_s=round(self.model_s, 3), first_token_s=self.first_tokens, usage=asdict(self.usage),
                      cost_usd=cost_usd(self.decider.model, self.usage, self.s.get("tier")), gotos=self.gotos,
                      log=str(self.rec.path) if self.rec else None, error=error, status=status, reason=reason,
                      history=self.history, notes=self.notes, timeline=self.timeline)


async def run(task: Task, mode: str = "fast", api: str = "codex", model: str = "gpt-6.1-terra",
              cdp_url: str = "http://127.0.0.1:9222", save_dir: str | None = None, max_steps: int = 25,
              width: int = 1280, height: int = 800, keep_tab: bool = False, log=None, base_url: str | None = None,
              auth_file: str | None = None, timeout_s: float | None = None, max_cost: float | None = None,
              history: list[str] | None = None, notes: list[str] | None = None, progress=None,
              cdp: CDP | None = None, inbox=None, tab: str | None = None, **overrides) -> Result:
    """Run one task in a new background tab of the Chrome at cdp_url and return what happened.

    Pass a connected `cdp` to run several tasks at once over one connection, each in its own tab. Pass `tab` (a
    target id a hand-off left open) to carry on in that tab, on the page where it stopped."""
    settings = mode_settings(mode, **overrides)
    decider = Decider(api=api, model=model, base_url=base_url, auth_file=auth_file)
    own_cdp = cdp is None
    cdp = cdp or await CDP.connect(cdp_url)
    tab = await (Tab.attach(cdp, tab, width, height) if tab else Tab.open(cdp, width, height))
    run_id = uuid.uuid4().hex[:12]
    rec = Recorder(save_dir, task.id, run_id) if save_dir else None
    if rec:
        rec.event("start", goal=task.goal, start=task.start, mode=settings, model=model, api=api,
                  viewport=[width, height], approve=task.approve, gate=task.gate)
    try:
        result = await Runner(task, decider, settings, tab, rec, max_steps, log, timeout_s=timeout_s,
                              max_cost=max_cost, history=history, notes=notes, progress=progress, inbox=inbox).run()
        keep_tab = keep_tab or result.status == "handoff"    # a person's step comes next, on this page
        result.tab = tab.target_id if keep_tab else None
    finally:
        if not keep_tab:
            await tab.close()
        await decider.aclose()
        if own_cdp:
            await cdp.close()
    if rec:
        rec.event("end", done=result.done, status=result.status, reason=result.reason, answer=result.answer,
                  final_url=result.final_url, wall_s=result.wall_s, usage=result.usage, cost_usd=result.cost_usd,
                  error=result.error)
        rec.close()
    return result
