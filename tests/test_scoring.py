import pytest

from parachute.actions import instructions
from parachute.agent import MODES, Result, Task, cost_usd, mode_settings, page_window, prompt
from parachute.browser import Observation
from parachute.evals import check, report, summarize
from parachute.models import Usage


def obs(text, elements=(), scroll_y=0):
    return Observation(url="https://x.test/a", title="A", text=text, elements=list(elements),
                       scroll={"y": scroll_y, "height": 5000, "viewport": 800}, ts_ns=1, read_ms=1.0)


def result(**kw):
    base = dict(task="t", mode="fast", model="gpt-6.1-terra", done=True, answer="£47.82", final_url="https://x/wiki/Mona_Lisa",
                final_text='{"custname": "Parachute Test"}', steps=1, actions=1, wall_s=1.0, model_s=1.0,
                first_token_s=[1.0], usage={}, cost_usd=0.001, gotos=0, log=None)
    return Result(**{**base, **kw})


def test_page_window_keeps_short_pages_whole():
    assert page_window(obs("short"), 100) == "short"
    assert page_window(obs("x" * 500), None) == "x" * 500


def test_page_window_follows_the_viewport_when_scrolled():
    text = "a" * 1000 + "TARGET" + "b" * 1000
    w = page_window(obs(text, [{"at": 1000, "inView": True}], scroll_y=900), 200)
    assert "TARGET" in w and w.startswith("…(") and "more characters below" in w


def test_a_fixed_sidebar_in_view_does_not_pin_the_window_to_the_top():
    # A feed's fixed left sidebar (element 0, at the start of the text) is always in view: the window stayed at the top
    # for all 13 steps of a feed run while the page scrolled 6,400 px.
    text = "SIDEBAR " + "a" * 5992 + "POST " + "b" * 5995
    elements = [{"at": 0, "inView": True}, {"at": 6000, "inView": True}, {"at": 6300, "inView": True}]
    w = page_window(Observation(url="u", title="t", text=text, elements=elements, ts_ns=1, read_ms=1.0,
                                scroll={"y": 6400, "height": 12800, "viewport": 800}), 3000)
    assert "POST" in w and "SIDEBAR" not in w and w.startswith("…(5400 characters above)")


def test_a_cut_page_offers_reading_all_of_it():
    # Offered only in the cut page's footer, a no-reasoning model never used it (3 live runs of a 30-story list, 6 to 9
    # steps); in the action list it read the page at once (2 steps, 10.9 s against 17.7 to 33.5 s).
    assert "read all" in page_window(obs("TOP" + "z" * 5000), 3000).splitlines()[-1]
    assert '{"read": "all"}' in instructions("text", "chain")


def test_page_window_starts_at_top_when_not_scrolled():
    w = page_window(obs("TOP" + "z" * 1000), 100)
    assert w.startswith("TOP") and "more characters below" in w


def test_prompt_puts_stable_parts_first_and_asks_for_json():
    # The prompt's start must stay the same from turn to turn for the API's prompt cache: the steps so far only grow,
    # while notes change, so the notes come after the steps.
    p = prompt(Task(goal="find it", hints="look left", no_goto=True), ["1. click 3 → B"], obs("page text"),
               mode_settings("fast"), notes=["a fact"])
    assert p.index("Task:") < p.index("Steps so far") < p.index("Your notes") < p.index("Current page") \
        < p.index("page text")
    assert "json" in p.lower() and "do not use goto" in p


def test_image_mode_prompt_has_no_page_text():
    assert "page text" not in prompt(Task(goal="g"), [], obs("page text"), mode_settings("basic"))


def test_cost_counts_cached_tokens_and_tier():
    u = Usage(input=1_000_000, cached=500_000, output=100_000)
    assert cost_usd("gpt-6.1-terra", u) == pytest.approx(0.5 + 0.025 + 0.5)
    assert cost_usd("openai/gpt-6.1-terra", u, "priority") == pytest.approx(2 * 1.025)
    assert cost_usd("unknown-model", u) is None


def test_modes_are_complete_and_overridable():
    for name in MODES:
        s = mode_settings(name)
        assert {"read", "image", "batch", "stream_actions", "effort", "wait", "max_output"} <= set(s)
    assert mode_settings("fast", effort="low")["effort"] == "low"
    with pytest.raises(ValueError):
        mode_settings("warp")


def test_check_passes_and_explains_failures():
    assert check({"answer_contains": ["47.82"], "url_matches": "/wiki/Mona_Lisa$"}, result()) == (True, [])
    ok, why = check({"page_contains": ['"custname": "Nobody"'], "no_goto": True}, result(gotos=2, error="boom"))
    assert not ok and len(why) == 3


def test_summarize_groups_by_task_and_mode():
    rows = [{"task": "a", "mode": "fast", "passed": True, "wall_s": 2.0, "steps": 1, "cost_usd": 0.002},
            {"task": "a", "mode": "fast", "passed": False, "wall_s": 4.0, "steps": 3, "cost_usd": None}]
    table = summarize(rows)
    assert "| a | fast | 2 | 1/2 | 3.0 | 2 | 0.0020 |" in table


def test_report_compares_modes_to_a_baseline_and_skydive():
    rows = [{"task": "a", "mode": "fast", "passed": True, "wall_s": 2.0, "steps": 1, "cost_usd": 0.001},
            {"task": "a", "mode": "fast", "passed": True, "wall_s": 4.0, "steps": 1, "cost_usd": 0.003}]
    out = report(rows, {"a": {"wall_s": 30.0, "cost_usd": 0.01, "turns": 5}})
    assert "| fast | 2 | 2/2 | 3.0 | 10.0× |  | 0.0020 | 2.40 | about 50× more | about 500× more |" in out
    assert "| a | Hermes baseline | 1 | 1/1 | 30.0 |" in out


def test_result_rows_name_saved_files_without_machine_paths():
    from parachute.evals import no_machine_paths
    row = no_machine_paths({"log": "/home/u/caps/2026-12-16/a.jsonl", "image": "/home/u/caps/2026-12-16/b.jpg",
                            "page_text": None, "pages": [{"step": 1, "image": "/x/2026-12-16/c.jpg",
                                                          "text": "/x/2026-12-16/c.txt"}], "key_pages": []})
    assert row == {"log": "2026-12-16/a.jsonl", "image": "2026-12-16/b.jpg", "page_text": None,
                   "pages": [{"step": 1, "image": "2026-12-16/c.jpg", "text": "2026-12-16/c.txt"}], "key_pages": []}


def test_checks_on_status_hand_off_page_downloads_and_saved_items(tmp_path):
    rows = tmp_path / "rows.jsonl"
    rows.write_text('{"title": "A"}\n{"title": "B"}\nnot json\n')
    done = tmp_path / "r.pdf"
    done.write_text("x")
    gated = result(done=False, status="handoff", handoff={"confirm": {"label": "Delete"}}, final_text="Add Element")
    assert check({"status_is": "handoff", "handoff_has": "confirm", "page_not_contains": ["You clicked"]}, gated)[0]
    ok, why = check({"status_is": "done", "handoff_has": "signin", "page_not_contains": ["add element"]}, gated)
    assert not ok and len(why) == 3
    got = result(downloads=[{"state": "completed", "path": str(done)}, {"state": "canceled", "path": None}],
                 saved=2, out=str(rows))
    assert check({"downloads_min": 1, "saved_min": 2}, got)[0]
    ok, why = check({"downloads_min": 2, "saved_min": 3}, got)
    assert not ok and len(why) == 2


def test_rows_name_files_under_the_working_folder_by_their_relative_path():
    # An upload task's allowed file resolves to an absolute path, which a committed row must not hold.
    from pathlib import Path

    from parachute.evals import no_machine_paths
    here = str(Path.cwd() / "README.md")
    row = no_machine_paths({"log": None, "image": None, "page_text": None, "pages": [], "key_pages": [],
                            "history": [f'1. upload "{here}" into 2'], "timeline": [{"action": f'upload "{here}"'}]})
    assert row["history"] == ['1. upload "README.md" into 2'] and row["timeline"] == [{"action": 'upload "README.md"'}]
