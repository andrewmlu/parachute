"""The loop: read the page, stream one decision, run each action the moment its line arrives, repeat until done."""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from dataclasses import asdict, dataclass, field, replace
from importlib.resources import files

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


# What a read-only run never clicks. Matching the label is crude on purpose: a refused harmless link costs a step,
# a pressed "Buy Now" can't be undone.
RISKY = re.compile(r"\b(buy|add to (cart|basket|bag|list|registry|wish ?list)|place (your )?order|check ?out|proceed to"
                   r"|purchase|pay|subscribe|send|post|publish|tweet|reply|delete|remove|follow|like|sign ?(in|up)"
                   r"|log ?in|register|confirm|1-click|one-click)\b", re.I)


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
    history: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    timeline: list[dict] = field(default_factory=list)


def page_name(obs: Observation) -> str:
    """How a page is named in the history and in find results: the title alone can't tell apart pages that share one."""
    return f"{obs.title} ({obs.url})" if obs.title else obs.url


def page_window(obs: Observation, budget: int | None) -> str:
    """The part of the page text the model sees: all of it within budget, else a window around the viewport."""
    text = obs.text
    if not budget or len(text) <= budget:
        return text
    in_view = [e["at"] for e in obs.elements if e.get("inView")]
    anchor = in_view[0] if in_view and obs.scroll.get("y", 0) > 0 else 0
    start = max(0, min(anchor - budget // 5, len(text) - budget))
    end = start + budget
    head = f"…({start} characters above)\n" if start else ""
    tail = (f"\n…({len(text) - end} more characters below: find, scroll, or click by visible text)"
            if end < len(text) else "")
    return head + text[start:end] + tail


def find_in(text: str, phrase: str, limit: int = 6, around: int = 160) -> str:
    """Every place a phrase appears in the page text, with the text around it (element marks included)."""
    low, key = text.lower(), phrase.lower().strip()
    hits, i = [], low.find(key) if key else -1
    while i >= 0:
        hits.append(i)
        i = low.find(key, i + max(1, len(key)))
    shown = []
    for i in hits[:limit]:
        a, b = max(0, i - around), min(len(text), i + len(key) + around)
        shown.append(("…" if a else "") + text[a:b].replace("\n", " ") + ("…" if b < len(text) else ""))
    head = f'Found "{phrase}" {len(hits)} time{"" if len(hits) == 1 else "s"} on this page'
    more = f" (first {limit} shown)" if len(hits) > limit else ""
    return head + (":\n" + "\n".join(f"- {x}" for x in shown) + more if hits else ".")


def prompt(task: Task, history: list[str], obs: Observation, settings: dict, notes: list[str] = (),
           found: list[str] = (), closing: str = "") -> str:
    lines = [f"Task: {task.goal}"]
    if task.hints:
        lines.append(f"Hints: {task.hints}")
    if task.no_goto:
        lines.append("Rule: do not use goto; reach pages by clicking.")
    if task.read_only:
        lines.append("Rule: read only. Never buy, add to a cart or list, send, post, delete or sign in; "
                     "such clicks are refused.")
    if notes:
        lines.append("Your notes:\n" + "\n".join(f"- {n}" for n in notes))
    if history:
        lines.append("Steps so far:\n" + "\n".join(history))
    where = f"Current page: {obs.title} — {obs.url}"
    if obs.scroll.get("height", 0) > obs.scroll.get("viewport", 0) * 1.2:
        where += f" (scrolled to {obs.scroll['y']} of {obs.scroll['height']} px)"
    lines.append(where)
    if settings["read"] == "text":
        lines.append(page_window(obs, settings.get("text_budget")))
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
        self.uncapped = False       # the last reply hit the reply-length limit, so this one has none
        self.found: list[str] = []                    # find results, shown on the next turn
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

    def mark(self, kind: str, **info):
        self.timeline.append({"t": round(time.perf_counter() - self.t0, 3), "kind": kind, **info})

    async def save_frame(self, obs: Observation, step: int, trigger: str, shot: asyncio.Task | None,
                         read_text: str | None, full_page: bool = False) -> dict | None:
        if not self.rec:
            return None
        jpeg, err = None, None
        try:
            jpeg = await shot if shot else await self.tab.screenshot(full_page=full_page)
        except Exception as e:  # a frame that fails to capture is noted, never fatal
            err = str(e)[:200]
        row = self.rec.frame(jpeg, tab=self.tab.target_id, url=obs.url, title=obs.title, trigger=trigger, step=step,
                             text=obs.text, read_text=read_text, ts_ns=obs.ts_ns, shot_error=err,
                             read_ms=obs.read_ms, text_file=True)
        image = row.get("image") or row.get("image_same_as")
        page = {"step": step, "title": obs.title, "url": obs.url, "image": str(self.rec.dir / image) if image else None,
                "text": str(self.rec.dir / row["text_file"])}
        if self.pages and self.pages[-1]["url"] == obs.url:   # still on that page: its latest picture and text
            self.pages[-1] = {**page, "step": self.pages[-1]["step"]}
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
                    if self.task.read_only:
                        info["label"] = await self.tab.label_at(x, y)
                else:
                    i = await self.tab.resolve(target)
                    p = await self.tab.point(i)
                    x, y, info["label"] = p["x"], p["y"], p["label"]
                    info.update(w=round(p.get("w", 0)), h=round(p.get("h", 0)))   # the element's box, for replays
                    if p.get("moved") and self.rec:   # the page scrolled to it: keep a frame that shows where it is
                        await self.frame_after(step)
                if self.task.read_only and RISKY.search(info.get("label") or ""):
                    raise ActionError(f"read-only: refused to click {info['label']!r}")
                for plugin in self.plugins:
                    if hasattr(plugin, "before_click") and (no := plugin.before_click(info.get("label") or "", self.url)):
                        raise ActionError(no)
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
                    info.update(x=round(p["x"]), y=round(p["y"]), label=p["label"])
                    await self.tab.mouse_click(p["x"], p["y"])
                    await self.tab.focus_clear(i)
                else:
                    await self.tab.send("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "a", "code": "KeyA",
                                                                   "commands": ["selectAll"]})
                await self.tab.type_text(str(a.get("text", "")))
                if a.get("enter"):
                    await self.tab.key("Enter")
            elif v == "select":
                i = await self.tab.resolve(target, fields_only=not isinstance(target, int))
                p = await self.tab.point(i)
                info.update(x=round(p["x"]), y=round(p["y"]), label=p["label"])
                await self.tab.select(i, str(a.get("option", "")))
            elif v == "key":
                await self.tab.key(str(target))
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
                await self.sleep(min(float(target or 1), 5))
            elif v == "look":
                self.want_image = True
                return info
            elif v == "keep":
                here = await self.tab.observe()
                await self.save_frame(here, step, "keep", None, None, full_page=True)
                page = self.pages[-1] if self.rec else {"step": step, "title": here.title, "url": here.url}
                self.key_pages.append({**page, "why": str(target)[:200]})
            elif v == "find":
                page = await self.tab.observe()
                self.found.append(f"On {page_name(page)}: " + find_in(page.text, str(target)))
                key = str(target).strip()
                i = page.text.lower().find(key.lower()) if key else -1   # the first hit stays in the history
                info.update(page=page.url, kept=" ".join(page.text[max(0, i - 40):i + len(key) + 80].split())
                            if i >= 0 else None)
                info["label"] = self.found[-1].split(":")[1].strip()
        except (ActionError, CDPError) as e:
            info["error"] = str(e)[:200]
        self.actions_run += 1
        if self.rec:
            self.rec.event("action", step=step, **info)
        self.mark("action", step=step, action=A.describe(a, info))
        if v in ("click", "key", "select", "back", "scroll") or (v == "type" and a.get("enter")):
            if self.s["wait"] == "fixed":
                await self.sleep(self.s.get("fixed_wait_ms", 1000) / 1000)
            else:
                await self.tab.settle(quiet_ms=self.s.get("quiet_ms", 150))
        if self.rec:                          # what the action led to, kept off the critical path
            self.pending.append(asyncio.ensure_future(self.frame_after(step)))
        return info

    async def frame_after(self, step: int):
        ts = time.time_ns()
        try:
            jpeg = await self.tab.screenshot()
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
        frame_shot = asyncio.ensure_future(self.tab.screenshot(scale=1.0))
        parts: list = [prompt(self.task, self.history, obs, s, self.notes, self.found, self.closing(n))]
        self.found = []
        if image_needed:
            scale = s.get("image_scale") or 1.0
            parts.append(await frame_shot if scale == 1.0 else await self.tab.screenshot(scale=scale))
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
            return bool(r.get("error")) and s["batch"] == "chain"

        self.mark("decide", step=n, image=image_needed, prompt_chars=len(parts[0]))
        cap = None if self.uncapped else s.get("max_output")
        stream = self.decider.stream(A.instructions(s["read"], s["batch"]), parts, reply, effort=s.get("effort"),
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
            if self.done or self.failed:
                break
        else:
            self.stopped = ("max_steps", f"used all {self.max_steps} steps without finishing")
        return await self.observe(arrow=True)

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

    async def observe(self, arrow: bool) -> Observation:
        """Read the page, note where the last step led, and report progress (for a run that may be resumed)."""
        obs = await self.tab.observe()
        if arrow and self.history:
            self.history[-1] += f" → {page_name(obs)}"
        self.report(obs)               # before the plugins, so a run they hand off still says where it got to
        for plugin in self.plugins:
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
        return Result(handoff=getattr(self, "handoff", None), pages=self.pages, key_pages=self.key_pages, image=str(folder / image) if folder and image else None,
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
                  viewport=[width, height])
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
