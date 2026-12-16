"""The agent loop against a stand-in tab and a scripted model: batching, skipping after a page load, done."""

import asyncio
import json

from parachute.agent import Runner, Task, mode_settings
from parachute.browser import ActionError, Observation
from parachute.capture import Recorder, load
from parachute.models import Reply, Usage


class FakeTab:
    """Pages are names; a click on a link named like a page goes there. Element numbers index the page's links."""

    def __init__(self, pages: dict[str, list[str]], start: str):
        self.pages, self.page = pages, start
        self.nav_count = 0
        self.target_id = "TAB12345678"
        self.clicks: list[str] = []
        self.typed: list[str] = []
        self.dom_clicks = 0
        self.deaf_once = False              # the next mouse click lands on nothing, as when the page shifts

    async def goto(self, url):
        self.page = url
        self.nav_count += 1

    async def settle(self, **kw):
        pass

    async def ready(self):
        pass

    async def observe(self):
        links = self.pages[self.page]
        text = " ".join(f"[{i}]{name}" for i, name in enumerate(links))
        return Observation(url=f"https://wiki.test/{self.page}", title=self.page, text=text,
                           elements=[{"i": i, "at": 0, "inView": True} for i in range(len(links))],
                           scroll={"y": 0, "height": 800, "viewport": 800}, ts_ns=1, read_ms=0.1)

    async def screenshot(self, scale=1.0):
        return b"\xff\xd8jpeg-" + self.page.encode()

    async def resolve(self, target, fields_only=False):
        links = self.pages[self.page]
        if isinstance(target, int):
            return target
        if target in links:
            return links.index(target)
        raise ActionError(f"no element matching {target!r}")

    async def point(self, i):
        name = self.pages[self.page][i]
        return {"x": 10 * i, "y": 5, "label": name, "hit": True, "goes": name in self.pages,
                "tag": "INPUT" if name.startswith("Search") else "A", "editable": False}

    async def dom_click(self, i):
        self.dom_clicks += 1
        name = self.pages[self.page][i]
        self.clicks.append(name)
        if name in self.pages:
            self.page = name
            self.nav_count += 1

    async def mouse_click(self, x, y):
        if self.deaf_once:
            self.deaf_once = False
            return
        name = self.pages[self.page][int(x // 10)]
        self.clicks.append(name)
        if name in self.pages:
            self.page = name
            self.nav_count += 1

    async def focus_clear(self, i):
        pass

    async def type_text(self, text):
        self.typed.append(text)

    async def key(self, name):
        pass

    async def evaluate(self, expression, *args, **kw):
        return {"url": f"https://wiki.test/{self.page}", "title": self.page}


class ScriptedDecider:
    model = "gpt-6.1-terra"

    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []

    async def stream(self, instructions, parts, reply: Reply, **kw):
        self.prompts.append(parts[0])
        text = self.replies.pop(0)
        for i in range(0, len(text), 5):
            await asyncio.sleep(0)
            reply.text += text[i:i + 5]
            yield text[i:i + 5]
        reply.usage = Usage(input=1000, output=20)
        reply.first_token_s, reply.total_s = 0.5, 0.6


PAGES = {"Pizza": ["Italy", "Cheese", "Search Wikipedia"], "Italy": ["Rome", "Leonardo da Vinci"], "Leonardo da Vinci": ["Mona Lisa"],
         "Mona Lisa": ["Louvre"], "Cheese": ["Milk"]}


def run(mode, replies, tmp_path=None, deaf_once=False):
    tab = FakeTab(PAGES, "Pizza")
    tab.deaf_once = deaf_once
    decider = ScriptedDecider(replies)
    rec = Recorder(tmp_path, "wiki", "run1", clock=iter(range(10**18, 10**18 + 10**6, 1000)).__next__) if tmp_path else None
    async def no_wait(seconds):
        await asyncio.sleep(0)

    runner = Runner(Task(goal="reach Mona Lisa"), decider, mode_settings(mode), tab, rec, sleep=no_wait)
    result = asyncio.run(runner.run())
    if rec:
        rec.close()
    return result, tab, decider, rec


def test_chain_mode_follows_a_route_by_text_in_one_decision():
    reply = json.dumps({"actions": [{"click": 0}, {"click": "Leonardo da Vinci"}, {"click": "Mona Lisa"},
                                    {"done": "reached"}]})
    result, tab, _, _ = run("fast", [reply])
    assert tab.clicks == ["Italy", "Leonardo da Vinci", "Mona Lisa"]
    assert result.done and result.answer == "reached" and result.steps == 1
    assert result.final_url.endswith("/Mona Lisa") and result.usage["input"] == 1000


def test_page_mode_drops_actions_after_a_page_load_but_keeps_done():
    first = json.dumps({"actions": [{"click": 0}, {"click": 1}]})
    second = json.dumps({"actions": [{"click": 1}, {"done": "ok"}]})
    result, tab, decider, _ = run("standard", [first, second])
    assert tab.clicks == ["Italy", "Leonardo da Vinci"]     # the stale click 1 after the first load was skipped
    assert result.steps == 2 and "Steps so far:\n1. click 0 (Italy) → Italy" in decider.prompts[1]


def test_a_failed_text_target_ends_the_plan_and_shows_the_new_page():
    first = json.dumps({"actions": [{"click": "Italy"}, {"click": "Atlantis"}, {"click": "Mona Lisa"}]})
    second = json.dumps({"actions": [{"click": "Leonardo da Vinci"}, {"click": "Mona Lisa"}, {"done": "ok"}]})
    _, tab, decider, _ = run("fast", [first, second])
    assert tab.clicks == ["Italy", "Leonardo da Vinci", "Mona Lisa"]
    assert "failed: no element matching 'Atlantis'" in decider.prompts[1]


def test_one_action_per_turn_in_basic_mode():
    replies = [json.dumps({"actions": [{"click": [0, 5]}, {"click": [10, 5]}]}), json.dumps({"actions": [{"done": "x"}]})]
    result, tab, _, _ = run("basic", replies)
    assert tab.clicks == ["Italy"] and result.steps == 2


def test_every_read_and_action_is_recorded(tmp_path):
    reply = json.dumps({"actions": [{"click": "Italy"}, {"done": "ok"}]})
    _, _, _, rec = run("fast", [reply], tmp_path)
    rows = load(rec.path)
    triggers = [r["trigger"] for r in rows]
    assert triggers.count("observe") == 1 and "action" in triggers and "decision" in triggers and "final" in triggers
    action = next(r for r in rows if r["trigger"] == "action")
    assert action["x"] == 0 and action["label"] == "Italy"
    frames = [r for r in rows if r.get("image")]
    assert all((rec.dir / r["image"]).exists() for r in frames)


def test_a_link_click_that_goes_nowhere_is_retried_on_the_element():
    reply = json.dumps({"actions": [{"click": "Italy"}, {"click": "Leonardo da Vinci"}, {"done": "ok"}]})
    _, tab, _, _ = run("fast", [reply], deaf_once=True)
    assert tab.page == "Leonardo da Vinci" and tab.dom_clicks == 1


def test_typing_into_something_that_is_not_a_text_field_fails_without_clicking_it():
    first = json.dumps({"actions": [{"type": 0, "text": "Mona Lisa"}]})
    second = json.dumps({"actions": [{"type": "Search Wikipedia", "text": "Mona Lisa"}, {"done": "ok"}]})
    _, tab, decider, _ = run("fast", [first, second])
    assert tab.clicks == ["Search Wikipedia"] and tab.typed == ["Mona Lisa"]   # the link at 0 was never clicked
    assert "failed: element 0 (Italy) is not a text field" in decider.prompts[1]
