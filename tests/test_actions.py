from parachute.actions import StreamParser, by_text, describe, instructions


def feed_all(chunks):
    p = StreamParser()
    out = []
    for c in chunks:
        out += p.feed(c)
    return out


def test_actions_object_split_across_chunks():
    text = '{"actions":[{"click":"Italy"},{"type":3,"text":"a } b","enter":true},{"done":"ok"}]}'
    for size in (1, 3, 7, len(text)):
        chunks = [text[i:i + size] for i in range(0, len(text), size)]
        assert feed_all(chunks) == [{"click": "Italy"}, {"type": 3, "text": "a } b", "enter": True}, {"done": "ok"}]


def test_each_action_arrives_when_its_object_closes():
    p = StreamParser()
    assert p.feed('{"actions":[{"click":1}') == [{"click": 1}]
    assert p.feed(',{"click":[10,20]') == []
    assert p.feed('}]}') == [{"click": [10, 20]}]


def test_bare_objects_and_prose_are_handled():
    text = 'Sure! {"click": 4}\n{"done": "price is £47.82"}\nI hope "that helps'
    assert feed_all([text]) == [{"click": 4}, {"done": "price is £47.82"}]


def test_objects_without_a_verb_are_ignored():
    assert feed_all(['{"actions":[{"why":"x"},{"scroll":"down"}]}']) == [{"scroll": "down"}]


def test_by_text_tells_which_targets_survive_a_page_load():
    assert by_text({"click": "Mona Lisa"})
    assert not by_text({"click": 12})
    assert not by_text({"click": "12"})
    assert by_text({"done": "x"})


def test_describe_reports_failures_and_labels():
    assert describe({"click": 5}, {"label": "Italy"}) == 'click 5 (Italy)'
    assert describe({"click": "X"}, {"error": "no element"}) == 'click "X" -> failed: no element'
    assert describe({"type": 2, "text": "hi", "enter": True}) == 'type "hi" into 2 + Enter'


def test_instructions_differ_by_read_and_batch():
    assert "screenshot" in instructions("image", "one")
    assert "visible text" in instructions("text", "chain")
    assert instructions("text", "page") != instructions("text", "chain")


def test_rows_inside_an_action_are_never_taken_for_actions():
    # A saved row can have keys that are verbs ("type", "done"): only objects at the action level are actions.
    text = '{"actions":[{"save":[{"title":"A","type":"hardcover"},{"title":"B","done":true}]},{"done":"2 saved"}]}'
    for size in (1, 4, len(text)):
        chunks = [text[i:i + size] for i in range(0, len(text), size)]
        assert feed_all(chunks) == [{"save": [{"title": "A", "type": "hardcover"}, {"title": "B", "done": True}]},
                                    {"done": "2 saved"}]
