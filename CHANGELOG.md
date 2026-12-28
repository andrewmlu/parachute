# Changelog

This file lists the changes a user would notice. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/). Nothing has been released yet; the version in `pyproject.toml` is 0.1.0.

## Unreleased

### Changed

- Fast mode shows a page's whole text when it is at most 20,000 characters (mode setting `text_whole`), so a run no longer spends a turn asking for the rest of an order list, a cart or a feed; longer pages keep the 3,000-character window.
- A `find` that matches nothing tries the phrase's longest word, and the next turn's window is around the first hit, so a page that writes "∪-shaped" or "December 16, 2021" no longer sends a run to a search engine.
- What a scroll drops from a page that keeps only the items near the viewport (an X feed) stays in the model's view, under "Earlier on this page, scrolled out of it", until the page changes, and the note help says a feed drops what it scrolls past; runs on an X home feed had scrolled up and down for 18 to 23 steps looking for posts they had read.
- Answers come as plain short lines, and a value the page does not show is answered as not shown instead of being looked for on other pages; a shop's order list took one step instead of five.
- `save` takes `{"cols": [...], "rows": [[...], ...]}`, naming the fields once instead of in every item.
- A frame kept only for the run's record gives up after 1 s, so a background tab slow to draw (its window out of sight) no longer holds up the next click for 5 s.
- The full-page picture of where a run ended gives up after 2 s, when a long page in a tab slow to draw would take about 9 s, and the result then points to the last picture of that page instead of to none.

### Fixed

- On Windows, bundled JavaScript is read as UTF-8 and background runs use the platform's file-locking API, so the CLI no longer fails at startup or when starting a background run.

- A picture with alt text that no link holds is numbered in the page read (`[N img "User Avatar"]`), so one of several identical pictures can be hovered; a click by name still prefers a link, and a click on a picture is checked by its alt text.
- A hover's line in the step history says what the hover showed, so a plan that hovers and clicks the revealed link at once still knows what the caption or menu said.

- `{"wait": "text"}` also finds the text inside a same-origin frame; `scroll` with `at`, and a hover by name, reach into shadow roots and frames; and a download with no name, or an older file of its name, is not given a path.
- The read of the page a run ended on runs no plugin, so a plugin's hand-off there no longer replaces a finished run's answer or a gate's confirm. A resumed `--out` run counts the items already in its file, and a task's `files` given as one string is one file.
- A page's `window.print()` does nothing in a run, since a print sheet would bring Chrome to the front, and the next page read says the page asked to print.
- Under read-only, Control or Meta+Enter in a field with no form (a post box, a chat) is refused like a send unless approved by the key's name (`--approve Meta+Enter`), and Enter is checked against the focused element inside frames and shadow roots and against a submit button tied to the form from outside it.
- A field whose `autocomplete` names a card number, CVC, expiry or one-time code is a secret whatever its label says ("gift card" included); typing into the focused field is checked inside frames and shadow roots too; and every screenshot draws secret fields masked, also one filled after the last page read.
- An address over 100 characters is cut to its first 100 in what the model reads (the step history, the page line, find results), since a checkout address can run to 1,500 characters in every prompt; results and logs keep it whole.
- A hand-off from `parachute run` can be resumed: `run` keeps the same run folder as `start`, and its result gives the run's `id`.
- A run saving items with `--out` sees the whole page every turn and skips an item it already saved, so a list read twice is not saved twice and no item on a page is left for later; a run collecting a multi-page order list had saved some orders twice and missed others.
- A page the run already read says so ("you were here before, at step 2"), so a run stops going back to a page for something it does not show, as when one run opened the same order's details three times.
- The page text a fast run sees now follows the scroll position past a fixed header or sidebar, which had kept it at the top of a scrolling feed or order list. The steps so far come before the notes in the prompt, so its start stays the same from turn to turn for the API's prompt cache.
- A run no longer brings Chrome to the front: the native file picker a file input opens is never shown, and links, forms and `window.open` that would open a new window or tab load in the run's own tab. Frames from other sites get the same guards, and a click on a file input is refused.

### Added

- `evals/compare.py` runs fast mode against Hermes Agent's browser tools on a task file, both sides timed from the command to its exit and scored by the same check, and renders the table; public rows of signed-in tasks keep only time, pass, steps and cost. Benchmarks re-run as label `v0.4`, with a new section on thirteen everyday tasks, where fast mode's median is at or under Hermes's on every one.
- `evals/capabilities.json` (13 tasks on public test pages) runs with the new task keys (`approve`, `gate`, `files`, `out`), and eval checks gain `status_is`, `handoff_has`, `page_not_contains`, `downloads_min` and `saved_min`. An eval's output file goes under the save dir, and a tab a hand-off leaves open is closed.
- `{"scroll": "down", "at": N}` scrolls inside the box under N (a chat pane, a drawer, a picker) by most of that box's height, and the page read marks a control `disabled`, `expanded` or `collapsed`.
- `{"hover": N}` moves the mouse over an element, for menus that open on hover (a picture can be named by its alt text), and `{"key": "Control+A"}`, `"Meta+Enter"` or `"Shift+Tab"` press key combos; Enter with any modifier goes through the read-only guard like Enter.
- `{"wait": "text"}` waits up to 15 s for the text to show on the page, watching the page's changes rather than polling, and fails the plan if it never does; a number still waits that many seconds.
- Popups load in the run's own tab, and a page that closes itself there, as a finished sign-in popup does, is reported in the next page read so the model goes back.
- `--out FILE` (task key `out`): the `save` action appends items to FILE as JSON lines, and the result gives `out` and `saved`, so a run can collect more than fits in its answer.
- Downloads: the result's `downloads` lists each file the run downloaded (url, name, state, and the path where Chrome saved it), and the page read says when one starts and ends. Chrome's download folder is never changed.
- `{"read": "all"}` shows the whole page text (up to 20,000 characters) on the next turn, so a long list is read in one step instead of by scrolling and finding.
- Uploads: `--file PATH` (task key `files`) allows one file, and the `upload` action puts it into a file input or the file chooser a button opens. Other paths are refused, and the prompt mentions uploads only when a task has files.
- Same-origin iframes are read inline, with their elements numbered, clickable and typeable at their true place on the page; a cross-origin frame shows as `[frame: URL]`. Typing into a rich-text editor replaces its text instead of adding to it.
- The model cannot type into a password, card number, CVC, card expiry or one-time-code field; the run tells it the caller's credential store fills it, and those fields read as `(filled)` and are drawn masked, so no page text or screenshot shows their values.
- A confirm dialog is accepted when an approved click raises it, or in a `--no-read-only` run; elsewhere it is still cancelled, a prompt always is, and every dialog is reported in the next page read.
- Approvals: `--approve TEXT` (task key `approve`) lets one risky click through by its label, once, and `--gate` (task key `gate`) stops the run at an unapproved risky click with status `handoff` and `handoff.confirm`, so `parachute resume ID --approve TEXT` can carry on in the same tab.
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

- Benchmarks re-run on the current build (label `v0.3`): short tasks in all four modes, the fifteen long tasks, and a new Capabilities section of thirteen tasks. Fast mode now takes 18.3 s in sum on the short tasks (17.1 s before) at $0.0023 a run ($0.0031), and the long tasks 176.7 s against 399.5 s for standard browser tools.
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
