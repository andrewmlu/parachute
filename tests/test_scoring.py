import pytest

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


def test_page_window_starts_at_top_when_not_scrolled():
    w = page_window(obs("TOP" + "z" * 1000), 100)
    assert w.startswith("TOP") and "more characters below" in w


def test_prompt_puts_stable_parts_first_and_asks_for_json():
    p = prompt(Task(goal="find it", hints="look left", no_goto=True), ["1. click 3 → B"], obs("page text"),
               mode_settings("fast"))
    assert p.index("Task:") < p.index("Steps so far") < p.index("Current page") < p.index("page text")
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
