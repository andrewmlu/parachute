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
        self.keys: list[str] = []
        self.uploads: list[tuple] = []
        self.waited_for: list[str] = []
        self.hovered: list[str] = []
        self.scrolls: list[tuple] = []
        self.armed: list[bool] = []          # whether a dialog answer was armed at each mouse click
        self.form_button = ""
        self.editable_focus = False         # the focus is in a text field or editable area with no form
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

    async def screenshot(self, scale=1.0, full_page=False, timeout=5):
        self.full_pages = getattr(self, "full_pages", 0) + full_page
        self.shot_limits = [*getattr(self, "shot_limits", []), (full_page, scale, timeout)]
        return b"\xff\xd8jpeg-" + self.page.encode() + (b"-full" if full_page else b"")

    async def resolve(self, target, fields_only=False, anywhere=False):
        links = self.pages[self.page]
        if isinstance(target, int):
            return target
        if target in links:
            return links.index(target)
        raise ActionError(f"no element matching {target!r}")

    async def point(self, i):
        name = self.pages[self.page][i]
        return {"x": 10 * i, "y": 5, "label": name, "hit": True, "goes": name in self.pages,
                "tag": "INPUT" if name.startswith(("Search", "Card", "Name", "Choose")) else "A", "editable": False,
                "secret": "card-number" if name == "Card number" else "",
                "type": "file" if name == "Choose File" else ""}

    async def dom_click(self, i):
        self.dom_clicks += 1
        name = self.pages[self.page][i]
        self.clicks.append(name)
        if name in self.pages:
            self.page = name
            self.nav_count += 1

    async def mouse_click(self, x, y):
        self.armed.append(getattr(self, "accept_next", False))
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

    async def scroll(self, direction, x=None, y=None):
        self.scrolls.append((direction, x))

    async def hover(self, x, y):
        self.hovered.append(self.pages[self.page][int(x // 10)])

    async def wait_text(self, text, timeout=15):
        self.waited_for.append(text)
        return text.lower() in " ".join(self.pages[self.page]).lower()

    async def finish_downloads(self, wait=5):
        return getattr(self, "downloads", [])

    async def upload(self, i, path):
        self.uploads.append((self.pages[self.page][i], path))

    async def type_text(self, text):
        self.typed.append(text)

    async def key(self, name):
        self.keys.append(name)

    async def pressed(self, i=None):
        return {"label": self.form_button, "editable": self.editable_focus, "form": bool(self.form_button)}

    async def evaluate(self, expression, *args, **kw):
        return {"url": f"https://wiki.test/{self.page}", "title": self.page}


class ScriptedDecider:
    model = "gpt-6.1-terra"

    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []

    async def stream(self, instructions, parts, reply: Reply, **kw):
        self.prompts.append(parts[0])
        self.instructions = instructions
        text = self.replies.pop(0)
        for i in range(0, len(text), 5):
            await asyncio.sleep(0)
            reply.text += text[i:i + 5]
            yield text[i:i + 5]
        reply.usage = Usage(input=1000, output=20)
        reply.first_token_s, reply.total_s = 0.5, 0.6


PAGES = {"Pizza": ["Italy", "Cheese", "Search Wikipedia"], "Italy": ["Rome", "Leonardo da Vinci"], "Leonardo da Vinci": ["Mona Lisa"],
         "Mona Lisa": ["Louvre"], "Cheese": ["Milk"]}


def run(mode, replies, tmp_path=None, deaf_once=False, task=None, pages=PAGES, start="Pizza", form_button="",
        **runner_args):
    tab = FakeTab(pages, start)
    tab.deaf_once, tab.form_button = deaf_once, form_button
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


def test_frames_kept_for_the_record_never_hold_up_the_run_for_long(tmp_path):
    # A background tab of a window out of sight took 5 s to draw a frame, and the click after it waited all that time.
    _, tab, _, _ = run("fast", [json.dumps({"actions": [{"click": "Italy"}, {"done": "ok"}]})], tmp_path)
    assert {t for full, scale, t in tab.shot_limits if not full and scale == 1.0} == {1.0}
    assert {t for full, scale, t in tab.shot_limits if scale != 1.0} == {5}           # the model's picture
    assert {t for full, scale, t in tab.shot_limits if full} == {2.0}                 # the result's full page


def test_a_full_page_picture_too_slow_to_draw_falls_back_to_the_last_picture_of_that_page(tmp_path):
    # A long article's full-page capture took 9 s in a tab whose window was out of sight; the run waited 5 s for nothing.
    class SlowTab(FakeTab):
        async def screenshot(self, scale=1.0, full_page=False, timeout=5):
            if full_page:
                self.full_limit = timeout
                raise TimeoutError
            return await super().screenshot(scale, full_page, timeout)
    tab = SlowTab(PAGES, "Pizza")
    rec = Recorder(tmp_path, "wiki", "run1")
    result = asyncio.run(Runner(Task(goal="g"), ScriptedDecider([json.dumps({"actions": [{"done": "ok"}]})]),
                                mode_settings("fast"), tab, rec).run())
    rec.close()
    assert tab.full_limit == 2.0 and result.image and Path(result.image).read_bytes().endswith(b"Pizza")
    assert result.pages[-1]["image"] == result.image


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


def test_a_page_short_enough_to_read_at_once_is_shown_whole_on_the_first_turn():
    # A shop's order list (about 9,000 characters) took a turn just to ask for the rest of it.
    pages = {"Orders": [f"order {k:03d} " + "x" * 50 for k in range(150)], "Wiki": ["y" * 60] * 400}
    _, _, decider, _ = run("fast", [json.dumps({"actions": [{"done": "150"}]})], pages=pages, start="Orders")
    assert "order 149" in decider.prompts[0]
    _, _, decider, _ = run("fast", [json.dumps({"actions": [{"done": "x"}]})], pages=pages, start="Wiki")
    assert "more characters below" in decider.prompts[0]              # a long article still gets a window


def test_a_find_that_misses_falls_back_to_its_longest_word_and_the_next_turn_reads_around_the_hit():
    # The article wrote "∪-shaped" (a union sign) and "December 16, 2021": both finds missed, and the run left for a
    # search engine though the answer was on the page, past the part it was shown.
    pages = {"Bridge": ["intro " * 4000, "the district approved 12,000 ∪-shaped clips", "tail " * 4000]}
    replies = [json.dumps({"actions": [{"find": "U-shaped"}]}), json.dumps({"actions": [{"done": "12,000"}]})]
    _, _, decider, _ = run("fast", replies, pages=pages, start="Bridge")
    assert 'Found "U-shaped" 0 times on this page; its word "shaped" 1 time:' in decider.prompts[1]
    window = decider.prompts[1].split("Current page")[1].split("On Bridge")[0]
    assert "characters above" in window and "approved 12,000" in window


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


CART = {"Item": ["Add to Cart", "Buy Now"], "Add to Cart": ["Add to Cart", "Buy Now"], "Buy Now": []}


def test_an_approved_risky_click_goes_through_once_and_the_log_says_so(tmp_path):
    replies = [json.dumps({"actions": [{"click": "Add to Cart"}]}), json.dumps({"actions": [{"click": "Add to Cart"}]}),
               json.dumps({"actions": [{"done": "added once"}]})]
    task = Task(goal="add it to the cart", approve=["add to cart"])
    result, tab, decider, rec = run("fast", replies, tmp_path, task=task, pages=CART, start="Item")
    assert tab.clicks == ["Add to Cart"] and result.done             # the second press was refused
    assert 'approved by the caller, once each: "add to cart"' in decider.prompts[0]
    assert "approved by the caller" not in decider.prompts[1]
    assert "read-only: refused to click 'Add to Cart'" in decider.prompts[2]
    [used] = [r for r in load(rec.path) if r.get("approved")]
    assert used["approved"] == "add to cart" and used["label"] == "Add to Cart"


def test_the_gate_stops_at_an_unapproved_risky_click_and_hands_it_to_the_caller():
    reply = json.dumps({"actions": [{"click": "Add to Cart"}, {"click": "Buy Now"}, {"done": "bought"}]})
    task = Task(goal="buy it", approve=["Add to Cart"], gate=True)
    result, tab, decider, _ = run("fast", [reply], task=task, pages=CART, start="Item")
    assert tab.clicks == ["Add to Cart"] and not result.done and result.status == "handoff"
    assert result.handoff == {"confirm": {"label": "Buy Now", "url": "https://wiki.test/Add to Cart",
                                          "tab": "TAB12345678", "step": 1}}
    assert "--approve 'Buy Now'" in result.reason and "stopped for the caller's approval" in result.history[0]
    assert result.usage["input"] == 1000                     # the reply the gate stopped is still counted
    assert "stop the run until the caller approves" in decider.prompts[0]


def test_an_approval_never_overrides_a_plugin_that_refuses_the_click(monkeypatch):
    # A plugin's refusal (such as a shop's Place Your Order) is a person's own step, whatever the caller approved.
    from parachute import plugins
    monkeypatch.setattr(plugins, "load", lambda: [Plugin()])
    replies = [json.dumps({"actions": [{"click": "Buy Now"}]}), json.dumps({"actions": [{"done": "ok"}]})]
    result, tab, decider, _ = run("fast", replies, task=Task(goal="x", approve=["buy now"], gate=True), pages=SHOP,
                                  start="Item")
    assert tab.clicks == [] and "failed: refused by a plugin" in decider.prompts[1] and result.status == "done"


def test_an_approval_must_match_the_whole_label():
    replies = [json.dumps({"actions": [{"click": "Add to Cart"}]}), json.dumps({"actions": [{"done": "no"}]})]
    _, tab, decider, _ = run("fast", replies, task=Task(goal="x", approve=["Add"]), pages=CART, start="Item")
    assert tab.clicks == [] and "read-only: refused to click 'Add to Cart'" in decider.prompts[1]
    _, tab, _, _ = run("fast", [json.dumps({"actions": [{"click": "Add to Cart"}, {"done": "ok"}]})],
                       task=Task(goal="x", approve=["  add   TO cart "]), pages=CART, start="Item")
    assert tab.clicks == ["Add to Cart"]


def test_enter_that_would_submit_a_risky_form_is_held_to_the_same_rule():
    # Pressing Enter in a field submits its form, a way round a refused "Place order" button.
    pages = {"Checkout": ["Search orders", "Place order"]}
    replies = [json.dumps({"actions": [{"type": "Search orders", "text": "x", "enter": True}]}),
               json.dumps({"actions": [{"key": "Enter"}]}), json.dumps({"actions": [{"done": "ok"}]})]
    _, tab, decider, _ = run("fast", replies, pages=pages, start="Checkout", form_button="Place order")
    assert tab.keys == [] and tab.typed == ["x"]
    assert "read-only: refused to press 'Place order'" in decider.prompts[1]
    assert "read-only: refused to press 'Place order'" in decider.prompts[2]
    _, tab, _, _ = run("fast", replies[:1] + replies[2:], pages=pages, start="Checkout", form_button="Search")
    assert tab.keys == ["Enter"]


def test_a_click_by_pixel_is_checked_by_the_label_under_it_even_when_the_run_may_act(monkeypatch):
    from parachute import plugins
    monkeypatch.setattr(plugins, "load", lambda: [Plugin()])
    replies = [json.dumps({"actions": [{"click": [10, 5]}]}), json.dumps({"actions": [{"done": "x"}]})]
    _, tab, decider, _ = run("basic", replies, task=Task(goal="x", read_only=False), pages=SHOP, start="Item")
    assert tab.clicks == [] and "refused by a plugin" in decider.prompts[1]


def test_an_approved_click_arms_one_dialog_answer_until_the_page_settles():
    reply = json.dumps({"actions": [{"click": "Add to Cart"}, {"click": "Add to Cart"}, {"done": "ok"}]})
    task = Task(goal="x", approve=["Add to Cart"], read_only=True)
    _, tab, _, _ = run("fast", [reply, json.dumps({"actions": [{"done": "ok"}]})], task=task, pages=CART,
                       start="Item")
    assert tab.armed == [True] and not tab.accept_next and not tab.accept_dialogs   # disarmed after the settle
    _, tab, _, _ = run("fast", [json.dumps({"actions": [{"done": "ok"}]})], task=Task(goal="x", read_only=False))
    assert tab.accept_dialogs


def test_the_model_never_types_into_a_secret_field():
    replies = [json.dumps({"actions": [{"type": "Card number", "text": "4111 1111 1111 1111"}]}),
               json.dumps({"actions": [{"type": "Name on card", "text": "A Person"}, {"done": "ok"}]})]
    _, tab, decider, _ = run("fast", replies, task=Task(goal="pay", read_only=False),
                             pages={"Pay": ["Card number", "Name on card"]}, start="Pay")
    assert tab.typed == ["A Person"] and tab.clicks == ["Name on card"]     # the card field was never touched
    assert "refused to type into a card-number field (Card number)" in decider.prompts[1]
    assert "credential store" in decider.prompts[1]


def test_a_click_on_a_file_input_is_refused_so_no_file_picker_opens():
    replies = [json.dumps({"actions": [{"click": "Choose File"}]}), json.dumps({"actions": [{"done": "no"}]})]
    _, tab, decider, _ = run("fast", replies, pages={"Upload": ["Choose File"]}, start="Upload")
    assert tab.clicks == [] and "is a file input" in decider.prompts[1]


def test_only_a_file_the_caller_allowed_is_uploaded(tmp_path):
    allowed = tmp_path / "cv.pdf"
    allowed.write_text("cv")
    replies = [json.dumps({"actions": [{"upload": "Choose File", "file": "/etc/passwd"}]}),
               json.dumps({"actions": [{"upload": "Choose File", "file": str(tmp_path / "." / "cv.pdf")},
                                       {"upload": "Choose File"}, {"done": "ok"}]})]
    _, tab, decider, _ = run("fast", replies, task=Task(goal="upload it", files=[str(allowed)]),
                             pages={"Upload": ["Choose File"]}, start="Upload")
    assert tab.uploads == [("Choose File", str(allowed.resolve()))] * 2     # by its path, or alone without one
    assert "'/etc/passwd' is not a file the caller allowed" in decider.prompts[1]
    assert f'Files you may upload: "{allowed.resolve()}"' in decider.prompts[0] and '{"upload"' in decider.instructions


def test_upload_and_its_help_stay_out_of_a_task_without_files():
    replies = [json.dumps({"actions": [{"upload": "Choose File", "file": "/tmp/x"}]}),
               json.dumps({"actions": [{"done": "no"}]})]
    _, tab, decider, _ = run("fast", replies, pages={"Upload": ["Choose File"]}, start="Upload")
    assert tab.uploads == [] and "this task has no files to upload" in decider.prompts[1]
    assert '"upload"' not in decider.instructions and "Files you may upload" not in decider.prompts[0]


def test_read_all_shows_the_whole_page_for_one_turn():
    pages = {"Orders": [f"order {k:03d} " + "x" * 50 for k in range(400)]}      # about 25,000 characters
    replies = [json.dumps({"actions": [{"read": "all"}]}), json.dumps({"actions": [{"note": "all 80 seen"}]}),
               json.dumps({"actions": [{"done": "80 orders"}]})]
    _, _, decider, _ = run("fast", replies, pages=pages, start="Orders")
    assert "order 079" not in decider.prompts[0] and "order 079" in decider.prompts[1]
    assert "order 079" not in decider.prompts[2]                 # one turn only


def test_the_result_lists_what_the_run_downloaded():
    tab_downloads = [{"url": "https://a.test/r.pdf", "name": "r.pdf", "state": "completed", "path": "/d/r.pdf",
                      "folder": "/d"}]
    tab = FakeTab(PAGES, "Pizza")
    tab.downloads = tab_downloads
    runner = Runner(Task(goal="x"), ScriptedDecider([json.dumps({"actions": [{"done": "ok"}]})]), mode_settings("fast"),
                    tab, None)
    assert asyncio.run(runner.run()).downloads == tab_downloads


def test_saved_items_go_to_the_callers_file_as_json_lines(tmp_path):
    out = tmp_path / "rows" / "books.jsonl"
    caps = []

    class Capped(ScriptedDecider):
        async def stream(self, instructions, parts, reply, max_output=None, **kw):
            caps.append(max_output)
            async for d in super().stream(instructions, parts, reply, **kw):
                yield d
    replies = [json.dumps({"actions": [{"save": {"title": "A", "price": 1}}, {"click": "Italy"}]}),
               json.dumps({"actions": [{"save": [{"title": "B", "type": "hardcover"}, {"title": "C"}]},
                                       {"save": "not an object"}]}),
               json.dumps({"actions": [{"done": "3 books saved"}]})]
    decider = Capped(replies)
    async def no_wait(seconds):
        await asyncio.sleep(0)
    result = asyncio.run(Runner(Task(goal="save every book", out=str(out)), decider, mode_settings("fast"),
                                FakeTab(PAGES, "Pizza"), None, sleep=no_wait).run())
    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert rows == [{"title": "A", "price": 1}, {"title": "B", "type": "hardcover"}, {"title": "C"}]
    assert result.saved == 3 and result.out == str(out.resolve()) and result.done and caps == [None, None, None]
    assert '{"save"' in decider.instructions and "save" in decider.prompts[0].split("Current page")[0]
    assert "save 1 item" in decider.prompts[1] and "save takes an object or a list of objects" in result.history[1]


def test_saved_rows_can_name_their_fields_once(tmp_path):
    out = tmp_path / "orders.jsonl"
    replies = [json.dumps({"actions": [{"save": {"cols": ["date", "total"], "rows": [["May 2", "$9"], ["May 1", "$5"]]}},
                                       {"save": {"cols": ["date", "total"], "rows": [["May 3"]]}}]}),
               json.dumps({"actions": [{"done": "2 saved"}]})]
    result, _, decider, _ = run("fast", replies, task=Task(goal="save orders", out=str(out)))
    assert [json.loads(line) for line in out.read_text().splitlines()] == [{"date": "May 2", "total": "$9"},
                                                                         {"date": "May 1", "total": "$5"}]
    assert result.saved == 2 and "one value per column" in result.history[0] and '"cols"' in decider.instructions


def test_save_stays_out_of_a_task_without_an_output_file():
    replies = [json.dumps({"actions": [{"save": {"a": 1}}]}), json.dumps({"actions": [{"done": "no"}]})]
    result, _, decider, _ = run("fast", replies)
    assert '"save"' not in decider.instructions and "this task has no output file" in decider.prompts[1]
    assert result.saved == 0 and result.out is None


def test_a_page_seen_before_says_so_so_the_model_does_not_go_round_in_a_loop():
    # On a shop's order list a run opened the same order's details three times, each time returning to the list, looking
    # for a total the page does not show: nothing told it that it had been there.
    pages = {"Orders": ["Order details"], "Order details": ["Return to orders"]}
    pages["Return to orders"] = pages["Orders"]
    replies = [json.dumps({"actions": [{"click": "Order details"}]}),
               json.dumps({"actions": [{"click": "Return to orders"}]}),
               json.dumps({"actions": [{"click": "Order details"}]}),
               json.dumps({"actions": [{"done": "no total shown"}]})]
    _, _, decider, _ = run("fast", replies, pages={**pages, "Return to orders": ["Order details"]}, start="Orders")
    assert "you were here before" not in decider.prompts[1]
    assert "Current page: Order details — https://wiki.test/Order details (you were here before, at step 2)" \
        in decider.prompts[3]


def test_wait_for_text_goes_on_when_it_shows_and_fails_the_plan_when_it_does_not():
    slept = []
    replies = [json.dumps({"actions": [{"wait": "rome"}, {"wait": "Atlantis"}, {"click": "Rome"}]}),
               json.dumps({"actions": [{"wait": 2}, {"wait": "3"}, {"done": "ok"}]})]
    tab = FakeTab(PAGES, "Italy")
    decider = ScriptedDecider(replies)
    async def sleep(seconds):
        slept.append(seconds)
    asyncio.run(Runner(Task(goal="x"), decider, mode_settings("fast"), tab, None, sleep=sleep).run())
    assert tab.waited_for == ["rome", "Atlantis"] and tab.clicks == []      # the plan stopped at the missing text
    assert "failed: 'Atlantis' did not appear within 15 s" in decider.prompts[1]
    assert slept == [2.0, 3.0]                                             # numbers still wait seconds


def test_hover_points_at_an_element_and_a_combo_with_enter_is_guarded_like_enter():
    replies = [json.dumps({"actions": [{"hover": "Cheese"}, {"key": "Meta+Enter"}]}),
               json.dumps({"actions": [{"key": "Control+A"}, {"done": "ok"}]})]
    _, tab, decider, _ = run("fast", replies, form_button="Post")
    assert tab.hovered == ["Cheese"] and tab.clicks == []
    assert "read-only: refused to press 'Post'" in decider.prompts[1] and tab.keys == ["Control+A"]


def test_what_a_hover_shows_stays_in_the_history_after_the_page_is_left():
    # A plan that hovered a picture and clicked the link it revealed never read the caption, so it went back for it.
    class HoverTab(FakeTab):
        async def observe(self):
            obs = await super().observe()
            if self.hovered and self.page == "Pizza":
                obs.text += "\nname: user2"
            return obs
    replies = [json.dumps({"actions": [{"hover": "Cheese"}, {"click": "Italy"}]}), json.dumps({"actions": [{"done": "x"}]})]
    result = asyncio.run(Runner(Task(goal="g"), ScriptedDecider(replies), mode_settings("fast"), HoverTab(PAGES, "Pizza"),
                                None).run())
    assert result.history[0].startswith('1. {"hover": "Cheese"} (shows: "name: user2"); click "Italy"')


def test_what_a_feed_drops_as_it_scrolls_stays_in_view_until_the_page_changes():
    # An X home feed keeps only a few posts in the page; runs that had not noted the first ones scrolled back up for
    # them, up to 23 steps.
    class FeedTab(FakeTab):
        async def observe(self):
            obs = await super().observe()
            if self.page == "Pizza":
                top = 3 * sum(d == "down" for d, _ in self.scrolls)
                obs.text = "\n".join(f"post {k} by author {k}" for k in range(top, top + 3)) + "\n[0]Italy"
            return obs
    replies = [json.dumps({"actions": [{"scroll": "down"}]}), json.dumps({"actions": [{"scroll": "down"}]}),
               json.dumps({"actions": [{"click": "Italy"}]}), json.dumps({"actions": [{"done": "x"}]})]
    decider = ScriptedDecider(replies)
    asyncio.run(Runner(Task(goal="summarise the feed"), decider, mode_settings("fast"), FeedTab(PAGES, "Pizza"), None).run())
    assert "scrolled out of it" not in decider.prompts[0]
    earlier = decider.prompts[1].split("scrolled out of it")[1].split("post 3")[0]
    assert "post 0 by author 0" in earlier and "post 2 by author 2" in earlier
    earlier = decider.prompts[2].split("scrolled out of it")[1].split("post 6")[0]
    assert "post 0 by author 0" in earlier and "post 5 by author 5" in earlier
    assert "[0]" not in earlier and "Italy" not in earlier      # what is still on the page is not repeated
    assert "scrolled out of it" not in decider.prompts[3]           # another page
    # A click in the same plan may have changed the view (a tab in a one-page app): nothing is called scrolled past.
    replies = [json.dumps({"actions": [{"scroll": "down"}, {"click": "Search Wikipedia"}]}), json.dumps({"actions": [{"done": "x"}]})]
    decider = ScriptedDecider(replies)
    asyncio.run(Runner(Task(goal="g"), decider, mode_settings("fast"), FeedTab(PAGES, "Pizza"), None).run())
    assert "scrolled out of it" not in decider.prompts[1]
    from parachute.agent import plain_lines
    assert plain_lines("[12→Italian cuisine]Italian [3 input text \"Name\"] [4]Go") == ['[→Italian cuisine]Italian [input text "Name"] Go']


def test_more_steps_on_the_same_page_are_not_a_visit_before():
    # On a feed every step read the same address, and "you were here before, at steps 1, 2, ... 9" read as a page that
    # had not changed: the run asked to read it again six times.
    replies = [json.dumps({"actions": [{"scroll": "down"}]}), json.dumps({"actions": [{"scroll": "down"}]}),
               json.dumps({"actions": [{"done": "x"}]})]
    _, _, decider, _ = run("fast", replies)
    assert not any("you were here before" in p for p in decider.prompts)


def test_scroll_at_an_element_scrolls_inside_it():
    # A chat pane, a drawer or a slot picker scrolls on its own; a wheel at the middle of the page misses it.
    reply = json.dumps({"actions": [{"scroll": "down", "at": "Cheese"}, {"scroll": "up"}, {"done": "ok"}]})
    _, tab, _, _ = run("fast", [reply])
    assert tab.scrolls == [("down", 10), ("up", None)]


def test_an_item_saved_twice_is_written_once_and_the_history_says_so(tmp_path):
    # On a shop's order list a run saved 7 orders, opened one, came back and saved 3 again: the history said "save 7
    # items" but not which, so it could not tell. An exact repeat is now skipped, and the count says so.
    out = tmp_path / "orders.jsonl"
    a, b, c = {"date": "Dec 9", "total": "$65.18"}, {"date": "Dec 8", "total": "$74.29"}, {"total": "$1", "date": "Dec 7"}
    replies = [json.dumps({"actions": [{"save": [a, b, c]}, {"click": "Italy"}]}),
               json.dumps({"actions": [{"save": [{"total": "$74.29", "date": "Dec 8"}, c, {"date": "Dec 6"}]}]}),
               json.dumps({"actions": [{"done": "4 saved"}]})]
    result, _, decider, _ = run("fast", replies, task=Task(goal="save orders", out=str(out)))
    assert [json.loads(line) for line in out.read_text().splitlines()] == [a, b, c, {"date": "Dec 6"}]
    assert result.saved == 4
    assert "save 3 items (3 saved so far)" in decider.prompts[1]
    assert "save 1 item (2 already saved, skipped; 4 saved so far)" in decider.prompts[2]


def test_a_run_that_saves_items_sees_the_whole_page_every_turn(tmp_path):
    pages = {"Orders": [f"order {k:03d} " + "x" * 50 for k in range(80)]}       # about 5,000 characters
    replies = [json.dumps({"actions": [{"done": "ok"}]})]
    _, _, decider, _ = run("fast", replies, pages=pages, start="Orders", task=Task(goal="g", out=str(tmp_path / "o")))
    assert "order 079" in decider.prompts[0] and "more characters below" not in decider.prompts[0]
    assert "every item the page shows, in page order" in decider.prompts[0]


def test_long_addresses_are_cut_short_in_what_the_model_reads_but_kept_whole_in_the_result():
    # Checkout addresses can run to 1,500 characters, and each one was repeated in every later prompt.
    long = "Review?" + "token=" + "x" * 600
    pages = {"Cart": [long], long: ["Place"]}
    replies = [json.dumps({"actions": [{"click": 0}]}), json.dumps({"actions": [{"find": "Place"}]}),
               json.dumps({"actions": [{"done": "ok"}]})]
    result, _, decider, _ = run("fast", replies, pages=pages, start="Cart")
    cut = ("https://wiki.test/" + long)[:100] + "…"
    assert f"→ {long} ({cut})" in decider.prompts[1] and f"Current page: {long} — {cut}" in decider.prompts[1]
    assert all("https://wiki.test/" + long not in p for p in decider.prompts)
    assert result.final_url == "https://wiki.test/" + long


def test_an_upload_onto_a_control_goes_through_the_same_guard_as_a_click(tmp_path, monkeypatch):
    # An upload onto something that is not a file input clicks it: an upload "into" Place your order was a click
    # nothing checked.
    from parachute import plugins
    monkeypatch.setattr(plugins, "load", lambda: [Plugin()])
    f = tmp_path / "cv.pdf"
    f.write_text("cv")
    pages = {"Shop": ["Place your order", "Buy Now", "Choose File"]}
    replies = [json.dumps({"actions": [{"upload": "Place your order"}]}), json.dumps({"actions": [{"upload": "Buy Now"}]}),
               json.dumps({"actions": [{"upload": "Choose File"}, {"done": "ok"}]})]
    _, tab, decider, _ = run("fast", replies, pages=pages, start="Shop", task=Task(goal="x", files=[str(f)]))
    assert tab.uploads == [("Choose File", str(f.resolve()))]
    assert "read-only: refused to click 'Place your order'" in decider.prompts[1]
    assert "refused by a plugin" in decider.prompts[2]


def test_control_or_meta_enter_in_a_field_with_no_form_is_held_to_the_rule_for_sending():
    # A post box or a support chat sends on Meta+Enter with no form and no button to read.
    replies = [json.dumps({"actions": [{"key": "Meta+Enter"}]}), json.dumps({"actions": [{"key": "Control+Enter"}]}),
               json.dumps({"actions": [{"key": "Enter"}, {"done": "ok"}]})]
    tab = FakeTab(PAGES, "Pizza")
    tab.editable_focus = True
    decider = ScriptedDecider(replies)
    async def no_wait(seconds):
        await asyncio.sleep(0)
    asyncio.run(Runner(Task(goal="x", approve=["control+enter"]), decider, mode_settings("fast"), tab, None,
                       sleep=no_wait).run())
    assert "read-only: refused to press 'Meta+Enter'" in decider.prompts[1]
    assert tab.keys == ["Control+Enter", "Enter"]        # approved by name; a plain Enter is no send here


def test_the_read_after_a_run_ends_runs_no_plugin_so_its_outcome_stands(monkeypatch):
    # A plugin that hands off on the last page turned a finished run into a hand-off, or replaced a gate's confirm.
    from parachute import plugins
    plugin = Plugin(handoff_on="Italy")
    plugin.cleared = True
    monkeypatch.setattr(plugins, "load", lambda: [plugin])
    result, *_ = run("fast", [json.dumps({"actions": [{"click": "Italy"}, {"done": "reached Italy"}]})])
    assert result.status == "done" and result.answer == "reached Italy" and result.handoff is None
    gated, *_ = run("fast", [json.dumps({"actions": [{"click": "Italy"}, {"click": "Delete"}]})],
                    task=Task(goal="x", gate=True), pages={"Item": ["Italy"], "Italy": ["Delete"]}, start="Item")
    assert gated.status == "handoff" and gated.handoff == {"confirm": {"label": "Delete", "step": 1,
                                                                       "tab": "TAB12345678", "url": "https://wiki.test/Italy"}}


def test_a_resumed_run_counts_the_items_already_in_its_file(tmp_path):
    out = tmp_path / "rows.jsonl"
    out.write_text('{"n": 1}\n{"n": 2}\n')
    replies = [json.dumps({"actions": [{"save": [{"n": 2}, {"n": 3}]}]}), json.dumps({"actions": [{"done": "ok"}]})]
    result, _, decider, _ = run("fast", replies, task=Task(goal="g", out=str(out)))
    assert result.saved == 3 and "save 1 item (1 already saved, skipped; 3 saved so far)" in decider.prompts[1]
