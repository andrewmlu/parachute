"""Plugins: optional modules in this folder that change what a run does on particular pages.

A plugin is any module in this package whose name does not start with "_". It may define either function:

    async def on_page(tab, obs) -> str | None
        Called on each page read, before the model sees it. It may act on the page, for example to clear an
        interstitial, and return a line telling the model what it did; Parachute then reads the page again.
        Raise Handoff(reason, details) to stop the run so a person or another agent can take the next step. The
        tab stays open, and details (a JSON-able dict, say what the page shows) come back in the result's
        `handoff` field.

    def before_click(label: str, url: str) -> str | None
        Called before every click. Return a reason to refuse the click, whatever --read-only says.

Parachute ships no plugins. It loads every module it finds here, once, when a run starts.
"""

from __future__ import annotations

import importlib
import pkgutil


class Handoff(Exception):
    """A plugin stopped the run so a person or another agent can take the next step; the message says which."""

    def __init__(self, reason: str, details: dict | None = None):
        super().__init__(reason)
        self.details = details


def load() -> list:
    return [importlib.import_module(f"{__name__}.{m.name}") for m in pkgutil.iter_modules(__path__)
            if not m.name.startswith("_")]
