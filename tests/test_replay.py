from parachute.replay import cursor_at, latest, timeline


def test_timeline_and_cursor_from_rows():
    t0 = 10**18
    rows = [{"trigger": "start", "ts_ns": t0, "goal": "g", "mode": {"name": "fast"}, "model": "m", "viewport": [100, 50]},
            {"trigger": "observe", "ts_ns": t0 + 5 * 10**8, "image": "a.jpg"},
            {"trigger": "action", "ts_ns": t0 + 2 * 10**9, "x": 40, "y": 20, "action": {"click": "Italy"}},
            {"trigger": "action", "ts_ns": t0 + 25 * 10**8, "image_same_as": "a.jpg"},
            {"trigger": "end", "ts_ns": t0 + 3 * 10**9, "done": True, "wall_s": 3.0}]
    tl = timeline(rows)
    assert tl["frames"] == [(0.5, "a.jpg"), (2.5, "a.jpg")] and tl["clicks"] == [(2.0, 40, 20)]
    assert tl["end_s"] == 3.0 and latest(tl["captions"], 2.1)[1] == "click 'Italy'"
    assert cursor_at(0.0, tl["clicks"], (50, 25)) == (50, 25, 0.0)
    x, _, pulse = cursor_at(1.8, tl["clicks"], (50, 25))
    assert 40 < x < 50 and pulse == 0.0
    assert cursor_at(2.1, tl["clicks"], (50, 25))[2] > 0
    assert cursor_at(2.9, tl["clicks"], (50, 25)) == (40, 20, 0.0)
