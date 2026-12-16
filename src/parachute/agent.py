"""The loop: read the page, stream one decision, run each action the moment its line arrives, repeat until done."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from importlib.resources import files

from . import actions as A
from .browser import ActionError, Observation, Tab
from .capture import Recorder
from .cdp import CDP, CDPError
from .models import Decider, Reply, Usage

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
    timeline: list[dict] = field(default_factory=list)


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
    tail = f"\n…({len(text) - end} more characters below: scroll, or click by visible text)" if end < len(text) else ""
    return head + text[start:end] + tail


def prompt(task: Task, history: list[str], obs: Observation, settings: dict) -> str:
    lines = [f"Task: {task.goal}"]
    if task.hints:
        lines.append(f"Hints: {task.hints}")
    if task.no_goto:
        lines.append("Rule: do not use goto; reach pages by clicking.")
    if history:
        lines.append("Steps so far:\n" + "\n".join(history))
    where = f"Current page: {obs.title} — {obs.url}"
    if obs.scroll.get("height", 0) > obs.scroll.get("viewport", 0) * 1.2:
        where += f" (scrolled to {obs.scroll['y']} of {obs.scroll['height']} px)"
    lines.append(where)
    if settings["read"] == "text":
        lines.append(page_window(obs, settings.get("text_budget")))
    lines.append("Reply with the JSON object of actions.")
    return "\n".join(lines)


class Runner:
    def __init__(self, task: Task, decider: Decider, settings: dict, tab: Tab, recorder: Recorder | None,
                 max_steps: int = 25, log=None, sleep=asyncio.sleep):
        self.sleep = sleep
        self.task, self.decider, self.s, self.tab, self.rec = task, decider, settings, tab, recorder
        self.max_steps, self.log = max_steps, log or (lambda msg: None)
        self.history: list[str] = []
        self.usage = Usage()
        self.model_s = 0.0
        self.first_tokens: list[float] = []
        self.answer: str | None = None
        self.done = False
        self.want_image = False
        self.actions_run = 0
        self.gotos = 0
        self.timeline: list[dict] = []
        self.t0 = time.perf_counter()
        self.cache_key = f"parachute-{uuid.uuid4().hex[:12]}"
        self.pending: list[asyncio.Future] = []

    def mark(self, kind: str, **info):
        self.timeline.append({"t": round(time.perf_counter() - self.t0, 3), "kind": kind, **info})

    async def save_frame(self, obs: Observation, step: int, trigger: str, shot: asyncio.Task | None,
                         read_text: str | None):
        if not self.rec:
            return
        jpeg, err = None, None
        try:
            jpeg = await shot if shot else await self.tab.screenshot()
        except Exception as e:  # a frame that fails to capture is noted, never fatal
            err = str(e)[:200]
        self.rec.frame(jpeg, tab=self.tab.target_id, url=obs.url, title=obs.title, trigger=trigger, step=step,
                       text=obs.text, read_text=read_text, ts_ns=obs.ts_ns, shot_error=err, read_ms=obs.read_ms)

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
                else:
                    i = await self.tab.resolve(target)
                    p = await self.tab.point(i)
                    x, y, info["label"] = p["x"], p["y"], p["label"]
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
                await self.tab.send("Runtime.evaluate", {"expression": "history.back()"})
            elif v == "wait":
                await self.sleep(min(float(target or 1), 5))
            elif v == "look":
                self.want_image = True
                return info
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

    async def step(self, n: int, obs: Observation) -> None:
        s = self.s
        image_needed = s["image"] == "always" or self.want_image or (s["image"] == "auto" and len(obs.text) < 200)
        self.want_image = False
        frame_shot = asyncio.ensure_future(self.tab.screenshot(scale=1.0))
        parts: list = [prompt(self.task, self.history, obs, s)]
        if image_needed:
            scale = s.get("image_scale") or 1.0
            parts.append(await frame_shot if scale == 1.0 else await self.tab.screenshot(scale=scale))
        saving = asyncio.ensure_future(self.save_frame(obs, n, "observe", frame_shot, parts[0]))
        reply = Reply()
        parser = A.StreamParser()
        page_nav = self.tab.nav_count
        results: list[dict] = []
        queued: list[dict] = []
        stop = False

        async def handle(a: dict) -> bool:
            if "done" in a:
                self.done, self.answer = True, str(a["done"])
                return True
            if s["batch"] == "one" and results:
                return True
            r = await self.act(a, n, page_nav)
            results.append(r)
            # A broken plan needs a fresh look; stale actions after a page load just drop out (a later done counts).
            return bool(r.get("error")) and s["batch"] == "chain"

        self.mark("decide", step=n, image=image_needed, prompt_chars=len(parts[0]))
        stream = self.decider.stream(A.instructions(s["read"], s["batch"]), parts, reply, effort=s.get("effort"),
                                     tier=s.get("tier"), cache_key=self.cache_key, max_output=s.get("max_output"))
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
        self.pending.append(asyncio.ensure_future(self.finish_decision(n, stream, reply, image_needed, len(parts[0]))))
        await saving
        done_part = [A.describe(r["action"], r) for r in results if not r.get("skipped")]
        if not done_part and not self.done:
            done_part = ["(no action)" if not reply.text.strip() else f"(unparsed reply: {reply.text.strip()[:80]})"]
        self.history.append(f"{n}. " + "; ".join(done_part))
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

    async def run(self) -> Result:
        error = None
        obs = None
        try:
            if self.task.start:
                await self.tab.goto(self.task.start)
                await self.tab.settle(quiet_ms=self.s.get("quiet_ms", 150))
            self.mark("start")
            for n in range(1, self.max_steps + 1):
                obs = await self.tab.observe()
                if self.history:
                    self.history[-1] += f" → {obs.title or obs.url}"
                await self.step(n, obs)
                if self.done:
                    break
            obs = await self.tab.observe()
            await self.save_frame(obs, len(self.history), "final", None, None)
        except Exception as e:  # report, don't crash an unattended run
            error = f"{type(e).__name__}: {e}"[:500]
        self.mark("end")
        if self.pending:                    # replies still streaming after done get 2 s, then are cut off
            _, late = await asyncio.wait(self.pending, timeout=2)
            for task in late:
                task.cancel()
            if late:
                await asyncio.wait(late, timeout=5)
        wall = time.perf_counter() - self.t0
        return Result(task=self.task.id, mode=self.s["name"], model=self.decider.model, done=self.done,
                      answer=self.answer, final_url=obs.url if obs else "", final_text=obs.text if obs else "",
                      steps=len(self.history), actions=self.actions_run, wall_s=round(wall, 3),
                      model_s=round(self.model_s, 3), first_token_s=self.first_tokens, usage=asdict(self.usage),
                      cost_usd=cost_usd(self.decider.model, self.usage, self.s.get("tier")), gotos=self.gotos,
                      log=str(self.rec.path) if self.rec else None, error=error, timeline=self.timeline)


async def run(task: Task, mode: str = "fast", api: str = "codex", model: str = "gpt-6.1-terra",
              cdp_url: str = "http://127.0.0.1:9222", save_dir: str | None = None, max_steps: int = 25,
              width: int = 1280, height: int = 800, keep_tab: bool = False, log=None, base_url: str | None = None,
              auth_file: str | None = None, **overrides) -> Result:
    """Run one task in a new background tab of the Chrome at cdp_url and return what happened."""
    settings = mode_settings(mode, **overrides)
    decider = Decider(api=api, model=model, base_url=base_url, auth_file=auth_file)
    cdp = await CDP.connect(cdp_url)
    tab = await Tab.open(cdp, width, height)
    run_id = uuid.uuid4().hex[:12]
    rec = Recorder(save_dir, task.id, run_id) if save_dir else None
    if rec:
        rec.event("start", goal=task.goal, start=task.start, mode=settings, model=model, api=api,
                  viewport=[width, height])
    try:
        result = await Runner(task, decider, settings, tab, rec, max_steps, log).run()
    finally:
        if not keep_tab:
            await tab.close()
        await decider.aclose()
        await cdp.close()
    if rec:
        rec.event("end", done=result.done, answer=result.answer, final_url=result.final_url, wall_s=result.wall_s,
                  usage=result.usage, cost_usd=result.cost_usd, error=result.error)
        rec.close()
    return result
