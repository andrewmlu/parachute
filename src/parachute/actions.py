"""The action language: a JSON object {"actions": [...]}, parsed out of a model's stream as each action closes."""

from __future__ import annotations

import json

VERBS = ("click", "type", "select", "key", "scroll", "goto", "back", "look", "wait", "done")


class StreamParser:
    """Feed text deltas; get back each complete action the moment its object closes.

    Accepts {"actions": [{...}, {...}]} (what JSON mode produces) and bare objects one after another. An action is
    any object holding a verb whose parent is an array or nothing; malformed or prose text is skipped."""

    def __init__(self):
        self.buf = ""
        self.pos = 0
        self.stack: list[tuple[str, int]] = []
        self.in_str = self.esc = False

    def feed(self, delta: str) -> list[dict]:
        self.buf += delta
        out = []
        while self.pos < len(self.buf):
            c = self.buf[self.pos]
            if self.in_str:
                if self.esc:
                    self.esc = False
                elif c == "\\":
                    self.esc = True
                elif c == '"' or (c == "\n" and not self.stack):
                    self.in_str = False
            elif c == '"':
                self.in_str = True
            elif c in "{[":
                self.stack.append((c, self.pos))
            elif c in "}]" and self.stack:
                opened, start = self.stack.pop()
                if c == "}" and opened == "{" and (not self.stack or self.stack[-1][0] == "["):
                    try:
                        obj = json.loads(self.buf[start:self.pos + 1])
                    except ValueError:
                        obj = None
                    if isinstance(obj, dict) and any(v in obj for v in VERBS):
                        out.append(obj)
            self.pos += 1
        return out


def verb(action: dict) -> str:
    return next(v for v in VERBS if v in action)


def by_text(action: dict) -> bool:
    """True when the action names its target by visible text, so it still means the same thing on a new page."""
    v = verb(action)
    target = action.get(v)
    if v in ("click", "type", "select"):
        return isinstance(target, str) and not target.isdigit()
    return v in ("key", "scroll", "goto", "back", "wait", "done", "look")


def describe(action: dict, result: dict | None = None) -> str:
    """A short line for the step history the model sees."""
    v = verb(action)
    target = action.get(v)
    label = (result or {}).get("label")
    s = {"click": f"click {json.dumps(target)}", "type": f"type {json.dumps(action.get('text', ''))} into {json.dumps(target)}",
         "select": f"select {json.dumps(action.get('option'))} in {json.dumps(target)}"}.get(v) or json.dumps(action)
    if label and v in ("click", "type", "select") and str(label) != str(target):
        s += f" ({label})"
    if action.get("enter"):
        s += " + Enter"
    if result and result.get("error"):
        s += f" -> failed: {result['error']}"
    return s


ACTIONS_HELP = """Reply with one JSON object and nothing else: {"actions": [action, action, ...]}. The actions:
{"click": N}                                click element N
{"type": N, "text": "...", "enter": true}   replace a field's text ("enter" submits; omit it otherwise)
{"select": N, "option": "..."}              choose a dropdown option
{"key": "Enter"}   {"scroll": "down"}   {"back": true}   {"goto": "https://..."}   {"wait": 1}
{"look": true}                              attach a screenshot to your next turn, when the text is not enough
{"done": "answer"}                          the task is finished: the answer, or "done". Use it only when the task
                                            is complete (or truly impossible), never to give up while options remain"""

BATCH_RULES = {
    "one": "Give exactly one action per turn.",
    "page": "Give every action you can already take on the page as it is now, in order (e.g. fill every field, then "
            "submit). Actions after one that loads a new page are dropped, except done.",
    "chain": "Plan the whole route and give every action you are confident of in one reply, in order, even across "
             "page loads. Name targets by their visible text or label, e.g. {\"click\": \"Italy\"} or "
             "{\"type\": \"Email\", \"text\": \"a@b.c\"}; use N only when the text is missing or ambiguous on the "
             "page you see, because numbers change on every new page. A target named by text is found on whatever page is showing, even if it is outside the text "
             "you were shown. If a step fails, the rest is skipped and you see the new page. When the last action "
             "surely finishes the task, end the same reply with done.",
}

TEXT_INTRO = ("You control one Chrome tab and finish the task as fast as possible. Each turn shows the page as text: "
              "every interactive element appears as [N ...] where it sits in the text, with a field's label and value. ")
IMAGE_INTRO = ("You control one Chrome tab and finish the task as fast as possible. Each turn shows a screenshot of "
               "the tab. Click by pixel position in the screenshot with {\"click\": [x, y]}; to type, click the field "
               "first, then {\"type\": \"focused\", \"text\": \"...\"}. ")


def instructions(read: str, batch: str) -> str:
    intro = IMAGE_INTRO if read == "image" else TEXT_INTRO
    return intro + "\n\n" + ACTIONS_HELP + "\n\n" + BATCH_RULES[batch]
