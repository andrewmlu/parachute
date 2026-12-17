import json
from itertools import pairwise

from PIL import Image

from parachute import replay
from parachute.replay import HOLD_END_S, MIN_SHOW_S, Replay, cursor_at, describe, latest, timeline

T0 = 10**18


def at(seconds: float) -> int:
    return T0 + round(seconds * 10**9)


def rows(image="a.jpg"):
    """A page read, a click, a second read, then three actions from one reply that ran 20 ms apart, and a click."""
    return [{"trigger": "start", "ts_ns": T0, "goal": "g", "mode": {"name": "fast"}, "model": "m", "viewport": [320, 200]},
            {"trigger": "observe", "ts_ns": at(0.5), "image": image, "title": "Game", "text": "Start\n# Pizza\nPizza is"},
            {"trigger": "action", "ts_ns": at(2.0), "x": 40, "y": 20, "w": 30, "h": 10, "action": {"click": 4},
             "label": "Italy"},
            {"trigger": "action", "ts_ns": at(2.5), "image_same_as": image},
            {"trigger": "observe", "ts_ns": at(2.9), "image_same_as": image, "title": "Game", "text": "# Italy\nItaly"},
            {"trigger": "action", "ts_ns": at(4.0), "action": {"find": "Rome"},
             "label": 'Found "Rome" 14 times on this page'},
            {"trigger": "action", "ts_ns": at(4.02), "action": {"find": "Milan"},
             "label": 'Found "Milan" 0 times on this page.'},
            {"trigger": "action", "ts_ns": at(4.04), "action": {"type": 3, "text": "pizza"}, "label": "Search",
             "error": "element 3 is gone"},
            {"trigger": "action", "ts_ns": at(6.0), "x": 60, "y": 30, "action": {"click": "Leonardo da Vinci"},
             "label": "Leonardo da Vinci"},
            {"trigger": "end", "ts_ns": at(7.0), "done": True, "wall_s": 7.0, "answer": "Rome"}]


def actions(tl):
    return [e for e in tl["events"] if e["kind"] == "action"]


def test_each_action_is_said_in_plain_words():
    assert describe({"click": 4}, "Mahjong") == 'Clicking "Mahjong"'
    assert describe({"find": "tiles"}, 'Found "tiles" 1 time on this page') == \
        'Searching the page for "tiles": found once'
    assert describe({"find": "x"}, 'Found "x" 0 times on this page.') == 'Searching the page for "x": not found'
    assert describe({"type": 3, "text": "pizza"}, "Search") == 'Typing "pizza" into Search'
    assert describe({"goto": "https://example.com/a/"}, None) == "Going to example.com/a"
    assert describe({"back": True}, None) == "Going back"
    assert describe({"scroll": "down"}, None) == "Scrolling down"
    assert describe({"key": "Enter"}, None) == "Pressing Enter"
    assert describe({"select": 2, "option": "Large"}, "Size") == 'Choosing "Large" in Size'
    assert describe({"keep": "the total"}, None) == "Keeping this page: the total"
    assert describe({"note": "x" * 200}, None).endswith("…")


def test_the_clock_is_the_run_s_own_time_at_every_moment():
    tl = timeline(rows())
    r = Replay(rows(), ".", width=320)
    assert tl["length"] == tl["end_s"] + HOLD_END_S == 7.0 + HOLD_END_S
    for p in (0.0, 1.0, 2.0, 4.01, 4.03, 5.5, 6.99):
        assert r.clock(p) == p                         # never slowed, stretched or caught up
    assert r.clock(tl["length"]) == 7.0                # it stops at the finish, like a stopwatch
    assert [round(r.clock(i / 12), 6) for i in range(13)] == [round(i / 12, 6) for i in range(13)]


def test_actions_sent_together_share_one_caption_and_each_caption_stays_readable():
    tl = timeline(rows())
    texts = [c["text"] for c in tl["captions"]]
    assert 'Searching the page for "Rome" and "Milan", then typing "pizza" into Search (failed)' in texts
    shown = [c["shown"] for c in tl["captions"]]
    assert all(b - a >= MIN_SHOW_S - 1e-9 for a, b in pairwise(shown))
    batch = next(c for c in tl["captions"] if c["text"].startswith("Searching"))
    assert batch["shown"] == 4.0                       # at its real moment
    assert [e["t"] for e in actions(tl)][1:4] == [4.0, 4.02, 4.04]     # the events keep their real times


def test_what_the_viewer_reads_at_each_moment():
    r = Replay(rows(), ".", width=320)
    assert r.caption(0.2) == "Opening the page…"
    assert r.caption(1.0) == "Thinking…"               # the page was read; the model is deciding
    assert r.caption(2.1) == 'Clicking "Italy"'
    assert r.caption(3.0) == "Thinking…"
    assert r.caption(4.3).startswith('Searching the page for "Rome"')
    assert r.caption(6.1) == 'Clicking "Leonardo da Vinci"'
    assert r.caption(r.tl["length"] - 0.1) == "Done in 7.0 s: Rome"


def test_the_note_says_what_the_video_is_and_nothing_about_slowing_down():
    assert "not a screen recording" in replay.NOTE and "slow" not in replay.NOTE


def test_the_route_fills_in_from_page_headings_and_clicked_links():
    r = Replay(rows(), ".", width=320)
    assert r.route(1.0) == ["Pizza"]
    assert r.route(2.1) == ["Pizza", "Italy"]           # the clicked link, until the next page names itself
    assert r.route(6.01) == ["Pizza", "Italy", "Leonardo da Vinci"]


def test_cursor_glides_to_each_click_and_pulses():
    clicks = [(2.0, 40, 20)]
    assert cursor_at(0.0, clicks, (50, 25)) == (50, 25, 0.0)
    x, _, pulse = cursor_at(1.8, clicks, (50, 25))
    assert 40 < x < 50 and pulse == 0.0
    assert cursor_at(2.1, clicks, (50, 25))[2] > 0
    assert cursor_at(2.9, clicks, (50, 25)) == (40, 20, 0.0)


def test_a_frame_highlights_what_was_clicked(tmp_path):
    Image.new("RGB", (320, 200), (255, 255, 255)).save(tmp_path / "a.jpg")
    r = Replay(rows(), tmp_path, width=320)
    just_after = r.frame(2.05)
    assert just_after.size[0] == 320 and just_after.size[1] > 200
    row = [just_after.getpixel((x, r.y(20))) for x in range(r.x(18), r.x(30))]     # across the box's left edge
    assert any(p[0] > 200 and p[2] < 120 for p in row)                              # the accent colour
    assert r.frame(1.0).getpixel((r.x(25), r.y(20))) == (255, 255, 255)   # nothing highlighted before the click


def test_render_writes_an_animated_webp_without_ffmpeg(tmp_path, monkeypatch):
    Image.new("RGB", (320, 200), (255, 255, 255)).save(tmp_path / "a.jpg")
    log = tmp_path / "run.jsonl"
    log.write_text("\n".join(json.dumps(x) for x in rows()))
    monkeypatch.setattr(replay.shutil, "which", lambda name: None)
    out = replay.render(str(log), str(tmp_path / "run.webp"), fps=4)
    im = Image.open(out)
    assert im.format == "WEBP" and im.n_frames > 3 and im.size[0] == 320


def test_start_at_and_end_at_trim_the_replay_and_rezero_the_clock():
    tl = timeline(rows(), start_at="Italy", end_at="Leonardo")
    acts = actions(tl)
    assert acts[0]["text"] == 'Clicking "Italy"' and acts[0]["t"] == 0.0     # the clock is 0.0 at the start click
    assert acts[-1]["text"] == 'Clicking "Leonardo da Vinci"'
    assert all(e["t"] >= 0 for e in tl["events"])                             # the lead-in is gone
    assert tl["end_s"] == 4.0                                                  # start click to the end match
    r = Replay(rows(), ".", width=320, start_at="Italy", end_at="Leonardo")
    assert r.caption(0.01) == 'Clicking "Italy"'
    assert latest(r.tl["frames"], r.clock(0.0))[1] == "a.jpg"                  # the screen as it was at the click
    assert r.caption(r.tl["length"] - 0.1) == "Done in 4.0 s: Rome"


def test_end_at_can_name_a_page_by_its_url_and_a_verb_names_the_first_such_action():
    rs = rows()
    rs.insert(-1, {"trigger": "action", "ts_ns": at(6.5), "image": "b.jpg", "url": "https://example.com/finish?run=1"})
    tl = timeline(rs, start_at="click", end_at="/finish")
    assert tl["end_s"] == 4.5 and tl["frames"][-1] == (4.5, "b.jpg")


def test_a_start_at_that_matches_nothing_is_an_error():
    import pytest
    with pytest.raises(ValueError, match="nowhere"):
        timeline(rows(), start_at="Mona Lisa")
