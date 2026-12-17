"""The agent loop against a stand-in tab and a scripted model: batching, skipping after a page load, done."""

import asyncio
import json
from pathlib import Path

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

    async def screenshot(self, scale=1.0, full_page=False):
        self.full_pages = getattr(self, "full_pages", 0) + full_page
        return b"\xff\xd8jpeg-" + self.page.encode() + (b"-full" if full_page else b"")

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

    async def history_index(self):
        return self.nav_count

    async def label_at(self, x, y):
        return self.pages[self.page][int(x // 10)]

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


def run(mode, replies, tmp_path=None, deaf_once=False, task=None, pages=PAGES, start="Pizza", **runner_args):
    tab = FakeTab(pages, start)
    tab.deaf_once = deaf_once
    decider = ScriptedDecider(replies)
    rec = Recorder(tmp_path, "wiki", "run1", clock=iter(range(10**18, 10**18 + 10**6, 1000)).__next__) if tmp_path else None
    async def no_wait(seconds):
        await asyncio.sleep(0)

    runner = Runner(task or Task(goal="reach Mona Lisa"), decider, mode_settings(mode), tab, rec, sleep=no_wait,
                    **runner_args)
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
    assert result.steps == 2 and "Steps so far:\n1. click 0 (Italy) → Italy (https://wiki.test/Italy)" in decider.prompts[1]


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


def test_a_click_that_scrolls_the_page_keeps_a_frame_of_where_it_clicked(tmp_path, monkeypatch):
    point = FakeTab.point

    async def scrolled(self, i):
        return {**await point(self, i), "moved": True}
    monkeypatch.setattr(FakeTab, "point", scrolled)
    reply = json.dumps({"actions": [{"click": "Italy"}, {"done": "ok"}]})
    _, _, _, rec = run("fast", [reply], tmp_path)
    rows = load(rec.path)
    click = next(k for k, r in enumerate(rows) if r["trigger"] == "action" and r.get("action"))
    assert any(r["trigger"] == "action" and (r.get("image") or r.get("image_same_as")) for r in rows[:click]), "a frame between scroll and click"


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


SHOP = {"Item": ["Add to Cart", "Buy Now", "See all reviews", "Reviews"], "Reviews": ["Item"], "Add to Cart": [], "Buy Now": []}


def test_read_only_refuses_buying_controls_and_keeps_reading():
    replies = [json.dumps({"actions": [{"click": "Add to Cart"}]}), json.dumps({"actions": [{"click": 1}]}),
               json.dumps({"actions": [{"click": "See all reviews"}, {"done": "read"}]})]
    result, tab, decider, _ = run("fast", replies, task=Task(goal="read the reviews"), pages=SHOP, start="Item")
    assert tab.clicks == ["See all reviews"]                    # neither Add to Cart nor Buy Now was pressed
    assert "read-only: refused to click 'Add to Cart'" in decider.prompts[1]
    assert "read-only: refused to click 'Buy Now'" in decider.prompts[2]
    assert "Rule: read only" in decider.prompts[0] and result.done


def test_without_read_only_the_same_click_goes_through():
    reply = json.dumps({"actions": [{"click": "Add to Cart"}, {"done": "ok"}]})
    _, tab, _, _ = run("fast", [reply], task=Task(goal="add it", read_only=False), pages=SHOP, start="Item")
    assert tab.clicks == ["Add to Cart"]


def test_a_finished_run_has_status_done():
    result, *_ = run("fast", [json.dumps({"actions": [{"click": "Italy"}, {"done": "ok"}]})])
    assert result.status == "done" and result.reason is None


def test_the_model_can_fail_a_task_with_a_reason():
    result, *_ = run("fast", [json.dumps({"actions": [{"fail": "a robot check blocks the page"}]})])
    assert not result.done and result.status == "failed" and result.reason == "a robot check blocks the page"


def test_running_out_of_steps_is_its_own_status():
    replies = [json.dumps({"actions": [{"click": "Italy"}]}), json.dumps({"actions": [{"click": "Rome"}]})]
    result, *_ = run("fast", replies, max_steps=2)
    assert result.status == "max_steps" and "2 steps" in result.reason


def test_a_cost_budget_stops_the_run_before_the_next_step():
    replies = [json.dumps({"actions": [{"click": "Italy"}]})] * 5
    result, _, decider, _ = run("fast", replies, max_cost=0.0005)    # one scripted reply costs about $0.0011
    assert result.status == "over_budget" and len(decider.prompts) == 1


def test_a_wall_clock_timeout_ends_the_run():
    class SlowDecider(ScriptedDecider):
        async def stream(self, instructions, parts, reply, **kw):
            await asyncio.sleep(5)
            yield ""
    tab = FakeTab(PAGES, "Pizza")
    runner = Runner(Task(goal="x"), SlowDecider([]), mode_settings("fast"), tab, None, timeout_s=0.05)
    result = asyncio.run(runner.run())
    assert result.status == "timeout" and result.wall_s < 2


def test_a_resumed_run_sees_the_earlier_steps_and_reports_progress():
    seen = []
    reply = json.dumps({"actions": [{"click": "Leonardo da Vinci"}, {"done": "ok"}]})
    _, _, decider, _ = run("fast", [reply], start="Italy", history=["1. click \"Italy\" → Italy"],
                           progress=seen.append)
    assert "1. click \"Italy\" → Italy" in decider.prompts[0]
    assert seen[-1]["history"][-1].startswith("2. click") and seen[-1]["url"].endswith("/Leonardo da Vinci")


def test_notes_are_kept_and_shown_on_every_later_turn():
    replies = [json.dumps({"actions": [{"note": "Pizza page: 3 links"}, {"click": "Italy"}]}),
               json.dumps({"actions": [{"note": "Italy page: 2 links"}, {"click": "Leonardo da Vinci"}]}),
               json.dumps({"actions": [{"done": "5 links"}]})]
    seen = []
    result, tab, decider, _ = run("fast", replies, progress=seen.append)
    assert tab.clicks == ["Italy", "Leonardo da Vinci"] and result.answer == "5 links"
    assert "Your notes:\n- Pizza page: 3 links" in decider.prompts[1]
    assert "- Pizza page: 3 links\n- Italy page: 2 links" in decider.prompts[2]
    assert result.notes == ["Pizza page: 3 links", "Italy page: 2 links"] and seen[-1]["notes"] == result.notes


def test_a_note_does_not_use_up_the_one_action_of_basic_mode():
    replies = [json.dumps({"actions": [{"note": "seen"}, {"click": [0, 5]}]}), json.dumps({"actions": [{"done": "x"}]})]
    _, tab, _, _ = run("basic", replies)
    assert tab.clicks == ["Italy"]


def test_every_page_is_listed_and_kept_pages_get_a_full_page_picture(tmp_path):
    # The page that matters is not always the last one: here the answer is on Italy, and the run ends on Leonardo.
    replies = [json.dumps({"actions": [{"click": "Italy"}]}),
               json.dumps({"actions": [{"keep": "the capital"}, {"click": "Leonardo da Vinci"}]}),
               json.dumps({"actions": [{"done": "Rome"}]})]
    result, tab, _, _ = run("fast", replies, tmp_path)
    assert [(p["step"], p["title"]) for p in result.pages] == [(1, "Pizza"), (2, "Italy"), (3, "Leonardo da Vinci")]
    assert all(Path(p["image"]).exists() and Path(p["text"]).read_text().startswith(p["title"]) for p in result.pages)
    [key] = result.key_pages
    assert (key["step"], key["title"], key["why"]) == (2, "Italy", "the capital")
    assert Path(key["image"]).read_bytes().endswith(b"Italy-full") and tab.full_pages == 2   # kept page and end


def test_near_the_step_limit_the_model_is_told_to_hand_in_what_it_has():
    # Runs that read for 60 steps and then stopped returned nothing, though their notes held most of the answer.
    replies = [json.dumps({"actions": [{"click": t}]}) for t in ("Italy", "Leonardo da Vinci")]
    replies.append(json.dumps({"actions": [{"done": "partial: Leonardo"}]}))
    result, _, decider, _ = run("fast", replies, max_steps=5)
    assert "left" not in decider.prompts[0] and "3 steps left" in decider.prompts[2]
    assert result.status == "done" and result.answer == "partial: Leonardo"


def test_a_resumed_run_keeps_its_notes():
    reply = json.dumps({"actions": [{"done": "ok"}]})
    _, _, decider, _ = run("fast", [reply], notes=["page 1: 10 quotes"])
    assert "Your notes:\n- page 1: 10 quotes" in decider.prompts[0]


def test_a_browser_timeout_is_an_error_not_the_run_time_limit():
    class StuckDecider(ScriptedDecider):
        async def stream(self, instructions, parts, reply, **kw):
            raise TimeoutError("the page did not answer")
            yield ""
    runner = Runner(Task(goal="x"), StuckDecider([]), mode_settings("fast"), FakeTab(PAGES, "Pizza"), None)
    result = asyncio.run(runner.run())
    assert result.status == "error" and "did not answer" in result.reason


def test_going_back_past_the_runs_first_page_is_refused():
    replies = [json.dumps({"actions": [{"back": True}]}), json.dumps({"actions": [{"done": "ok"}]})]
    _, tab, decider, _ = run("fast", replies)
    assert "failed: there is no earlier page in this run" in decider.prompts[1] and tab.page == "Pizza"


def test_history_lines_keep_non_ascii_text_readable():
    replies = [json.dumps({"actions": [{"click": "Next →"}]}, ensure_ascii=True), json.dumps({"actions": [{"done": "x"}]})]
    _, _, decider, _ = run("fast", replies, pages={"Pizza": ["Next →"], "Next →": []})
    assert 'click "Next →"' in decider.prompts[1]


def test_finds_run_across_pages_in_one_plan_and_their_results_show_next_turn():
    replies = [json.dumps({"actions": [{"find": "cheese"}, {"click": "Italy"}, {"find": "Rome"}]}),
               json.dumps({"actions": [{"done": "ok"}]})]
    _, tab, decider, _ = run("fast", replies, pages={"Pizza": ["Cheese", "Italy"], "Italy": ["Rome"]})
    assert tab.clicks == ["Italy"]                      # the plan carried on after each find
    assert len(decider.prompts) == 2
    assert 'On Pizza (https://wiki.test/Pizza): Found "cheese" 1 time on this page:' in decider.prompts[1]
    assert 'On Italy (https://wiki.test/Italy): Found "Rome" 1 time on this page:' in decider.prompts[1]


def test_a_find_result_stays_in_the_history_after_its_turn():
    replies = [json.dumps({"actions": [{"find": "Rome"}]}), json.dumps({"actions": [{"note": "next"}]}),
               json.dumps({"actions": [{"done": "ok"}]})]
    _, _, decider, _ = run("fast", replies, start="Italy", pages={"Italy": ["Rome"]})
    steps = decider.prompts[2].split("Steps so far:")[1]
    assert '{"find": "Rome"} on https://wiki.test/Italy: "[0]Rome"' in steps


def test_done_in_the_same_plan_as_a_find_waits_for_its_results():
    replies = [json.dumps({"actions": [{"find": "cheese"}, {"done": "from memory"}]}),
               json.dumps({"actions": [{"done": "from the page"}]})]
    result, _, decider, _ = run("fast", replies)
    assert result.answer == "from the page" and len(decider.prompts) == 2


def test_an_answer_cut_off_at_the_output_limit_is_asked_again_without_the_limit():
    long, caps = "x" * 900, []
    class Capped(ScriptedDecider):
        async def stream(self, instructions, parts, reply, max_output=None, **kw):
            caps.append(max_output)
            self.replies[0] = self.replies[0][:max_output] if max_output else self.replies[0]
            async for d in super().stream(instructions, parts, reply, **kw):
                yield d
            reply.usage = Usage(input=1000, output=min(len(reply.text), max_output or 10**6))
    tab = FakeTab(PAGES, "Pizza")
    decider = Capped([json.dumps({"actions": [{"done": long}]})] * 2)
    async def no_wait(seconds):
        await asyncio.sleep(0)
    result = asyncio.run(Runner(Task(goal="g"), decider, mode_settings("fast"), tab, None, sleep=no_wait).run())
    assert caps == [600, None] and result.answer == long
    assert "cut off at the 600-token reply limit" in decider.prompts[1]


def test_a_steer_reaches_the_next_prompt_and_a_stop_ends_the_run_cleanly():
    inbox = [[], [{"say": "use the Italy page"}], [{"stop": "enough"}]]
    replies = [json.dumps({"actions": [{"click": "Cheese"}]}), json.dumps({"actions": [{"click": "Milk"}]})]
    result, _, decider, _ = run("fast", replies, inbox=lambda: inbox.pop(0) if inbox else [])
    assert "use the Italy page" not in decider.prompts[0] and "use the Italy page" in decider.prompts[1]
    assert len(decider.prompts) == 2 and result.status == "stopped" and result.reason == "enough"
    assert any("steered: use the Italy page" in h for h in result.history)


def test_the_result_points_to_a_full_page_picture_and_the_text_of_where_the_run_ended(tmp_path):
    replies = [json.dumps({"actions": [{"click": "Cheese"}]}), json.dumps({"actions": [{"done": "found it"}]})]
    result, tab, _, _ = run("fast", replies, tmp_path=tmp_path)
    assert tab.full_pages == 1 and Path(result.image).read_bytes().endswith(b"Cheese-full")
    assert Path(result.page_text).read_text().startswith("Cheese\nhttps://wiki.test/Cheese\n\n")


def test_find_says_when_nothing_matches():
    replies = [json.dumps({"actions": [{"find": "Atlantis"}]}), json.dumps({"actions": [{"done": "no"}]})]
    _, _, decider, _ = run("fast", replies)
    assert 'Found "Atlantis" 0 times on this page.' in decider.prompts[1]


class Plugin:
    """A stand-in plugin module: clears a page once, refuses one label, or hands off."""
    def __init__(self, handoff_on=None):
        self.cleared, self.handoff_on = False, handoff_on

    async def on_page(self, tab, obs):
        from parachute.plugins import Handoff
        if self.handoff_on and obs.title == self.handoff_on:
            raise Handoff(f"reached {obs.title}: a person's step", {"page": obs.title})
        if not self.cleared:
            self.cleared = True
            return "a plugin cleared an interstitial"

    def before_click(self, label, url):
        return "refused by a plugin" if label == "Buy Now" else None


def test_plugins_can_clear_a_page_refuse_a_click_and_hand_off(monkeypatch, tmp_path):
    from parachute import plugins
    plugin = Plugin(handoff_on="Reviews")
    monkeypatch.setattr(plugins, "load", lambda: [plugin])
    replies = [json.dumps({"actions": [{"click": "Buy Now"}]}), json.dumps({"actions": [{"click": "Reviews"}]}),
               json.dumps({"actions": [{"done": "never reached"}]})]
    result, tab, decider, _ = run("fast", replies, tmp_path, task=Task(goal="x", read_only=False), pages=SHOP,
                                  start="Item")
    assert "a plugin cleared an interstitial" in decider.prompts[0]
    assert "failed: refused by a plugin" in decider.prompts[1] and "Buy Now" not in tab.clicks
    assert result.status == "handoff" and result.reason == "reached Reviews: a person's step"
    assert result.handoff == {"page": "Reviews"} and Path(result.image).read_bytes().endswith(b"Reviews-full")
    assert [(k["title"], k["image"]) for k in result.key_pages] == [("Reviews", result.image)]
