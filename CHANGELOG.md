# Changelog

This file lists the changes a user would notice. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/). Nothing has been released yet; the version in `pyproject.toml` is 0.1.0.

## Unreleased

### Added

- `parachute replay --start-at` and `--end-at` trim a replay to the part between two moments of the run and start the clock at 0.0 at the first.
- Replays show what the run is doing in plain words (for example: Thinking…, Clicking "Mahjong", Searching the page for "tiles": found once), with the route of pages so far. They play at the run's real speed with a clock that ticks steadily from 0.0, ten frames a second. Actions sent together share one caption, and each caption stays up at least 0.6 s. The README demo is re-rendered this way from the same run, from the start click to the finish.
- The `parachute` CLI with `run`, `start`, `status`, `wait`, `resume`, `steer`, `stop`, `page`, `runs`, `doctor`, `eval`, `report`, `replay` and `modes`.
- Background runs: `start` returns a handle at once, `wait` blocks until the run ends, and `resume` carries on a stopped run from its last page.
- Steering a running run: `steer ID TEXT` gives it a correction it follows from its next step, and `stop ID` ends it there.
- `status` reads at a glance (goal, state, page, last five steps, notes, time and cost so far), with `--json` for programs and `--follow` to keep watching; `runs` shows which runs are live.
- Every result carries `image`, a full-page screenshot of where the run ended taken as it ended, `page_text`, and `tab` when the tab was left open. `page ID` takes a fresh one.
- Every result lists the pages the run read (`pages`: step, title, URL, picture and text), and `key_pages`: pages the model marked with the new `keep` action, each with a full-page picture and a reason. A hand-off's page is always one. `page ID --step N` returns any of them.
- The model is told when its steps or time are nearly used, so a long run hands in what it found instead of nothing.
- `evals/bubench.py` runs BU Bench V2.1 tasks and scores them with the benchmark's own judge.
- A status and reason on every result (`done`, `failed`, `max_steps`, `timeout`, `over_budget`, `stopped`, `handoff`, `error`), with matching exit codes.
- `--timeout` and `--max-cost` limits, and several tasks at once from a JSON file or stdin, each in its own tab.
- `parachute doctor`, which checks Chrome and the model sign-in without spending anything.
- Four throughput modes: basic, standard, fast and unlimited.
- Decision APIs for a ChatGPT sign-in through Codex, the OpenAI API, OpenRouter and any Chat Completions server.
- `note` and `find` actions: the model keeps facts across pages and searches a long page without a model call.
- Plugins: modules in `src/parachute/plugins/` can act on a page, refuse a click or hand a run off with details for the caller.
- Captures of every page read, frame, action and decision, and a 1x replay renderer that shows each action on the frame. A click that scrolls the page first saves a frame showing where it clicked.
- Short and long eval tasks, a Hermes Agent baseline and the recorded runs, with tables in `BENCHMARKS.md`.
- A Wikispeedruns task that plays the real Wikipedia game, and a demo replay of it.
- A Hermes Agent skill in `integrations/hermes/`.

### Changed

- The README opens with a centred title, the measured speed-up, and install and a first run in two lines, followed by the demo, the speed and cost table, Get started, Features, the Roadmap, and a diagram of the steps of a run.
- Runs are read-only by default. Pass `--no-read-only` to let a run press buy, send, delete and similar controls.
- Reports price Skydive at API-equivalent rates (about $120 an hour at Default) instead of a plan's price per hour.

### Fixed

- Chrome, sign-in and usage-limit problems print one line saying what to do, with exit code 4, instead of a traceback.
- The page read includes `display: contents` content, keeps words and table cells apart, and shows values drawn as icons, such as star ratings.
- Going back never leaves the run's first page, and a browser timeout is no longer reported as the run's time limit.
- A model request that fails before any text arrives is retried once.
- Clicks no longer get lost when a screenshot or a page load lands at the same moment.
- A page restored from the back/forward cache counts as loaded, so actions after going back no longer wait 10 s each.
- Typing into something that is not a text field fails instead of clicking it.
- Pages that share a title are told apart by URL in the step history, and each find's first hit stays in the history, so long runs no longer re-read pages they have already read.
- An answer cut off at the reply-length limit is asked for again without the limit, instead of failing to parse until the run runs out of steps.
- A page whose timers never run (a raw text file, for one) no longer ends the run with an error.
- Page dialogs are closed as they open (confirm and prompt cancelled), so an alert can no longer freeze a run.
- A page read while the page has no document element reads as empty instead of failing the run.
- A filled password field reads as `value="(filled)"`, so a password never reaches the model or the saved page reads.
