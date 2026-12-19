# Using Parachute

## First run

You need Python 3.11 or later and Chrome or Chromium. Install with `uv tool install git+https://github.com/andrewmlu/parachute`.

Parachute drives a Chrome that listens on a debugging port, in background tabs that never come to the front: a link, form or `window.open` that would open a new window loads in the run's own tab instead, and a file input's native file picker is never shown. Start a Chrome with a profile of its own, so it never touches your everyday browser:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --remote-debugging-port=9222 --user-data-dir="$HOME/.parachute/chrome"   # macOS
google-chrome --remote-debugging-port=9222 --user-data-dir="$HOME/.parachute/chrome"                                                 # Linux
```

`parachute doctor` then checks Chrome and the model sign-in without calling the model. A first task:

```bash
parachute run "Open the Mystery category and find the price of 'Sharp Objects'." --start https://books.toscrape.com/
```

```
[task] done in 3.3s, 2 steps, $0.0038 API-equivalent
  answer: 'Sharp Objects' costs £47.82.
```

## From an agent

Any agent that can run a shell command can use Parachute, including Claude Code, Codex and Hermes Agent. With `--json`, Parachute prints one result object per task with these fields: `id` (the run's id, for `status`, `page`, `wait` and `resume`, as from `start`), `status`, `reason`, `answer`, `final_url`, `wall_s`, `steps`, `cost_usd`, `notes`, `log`, `image`, `page_text`, `tab`, `pages`, `key_pages`, `downloads`, `out` and `saved`.

`image` is a full-page screenshot of the page the run ended on, taken as it ended, so a total or a confirmation at the bottom of the page is in it. `page_text` is that page's text in a file beside it. Both go under `--save-dir` (default `$PARACHUTE_SAVE_DIR` or `~/.parachute/captures`). `tab` is set when the tab was left open: after a hand-off, or with `--keep-tab`.

The last page is not always the one that matters, so the result also lists `pages`, every page the run read (step, title, URL, and the paths of its saved picture and text), and `key_pages`, the pages the model marked as holding what was asked for, each with a full-page picture taken when it was marked and a line saying why. A hand-off's page is always a key page. `parachute page ID --step N` gives any of them.

`status` is one of:

- `done`
- `failed`: the model gave up, and `reason` says why
- `max_steps`
- `timeout`
- `over_budget`
- `stopped`: `parachute stop` asked it to
- `handoff`: a plugin or the gate stopped it for a person's step, and left the tab open; `handoff` says why
- `error`

The exit code follows the status:

| Exit code | Meaning |
|---|---|
| 0 | done |
| 1 | failed or out of steps |
| 2 | bad arguments |
| 3 | timeout, over budget or stopped |
| 4 | error, including a problem setup must fix, such as no Chrome, no sign-in or a used-up usage limit |
| 5 | still running (from `wait`) |
| 6 | handed off for a person's step |

```bash
parachute run "GOAL" --start URL --json --timeout 120 --max-cost 0.10
```

To work asynchronously, start a run and collect it later. `wait` blocks until the run ends, without polling.

```bash
parachute start "GOAL" --start URL          # prints {"id": ..., "status": "running"} at once
parachute status ID                         # state, page, last five steps, notes, time and cost so far
parachute status ID --follow                # the same, again each time the run moves, until it ends
parachute steer ID "use the 2024 figures"   # the run reads this at its next step and follows it
parachute stop ID                           # ends the run at its next step (status stopped)
parachute page ID                           # a fresh full-page screenshot and the text of its page, if its tab is open
parachute page ID --step 3                  # the page it read at step 3, as saved then
parachute wait ID --timeout 300             # blocks, then prints the result
parachute resume ID                         # carries on from its steps so far, in the tab a hand-off left open
parachute resume ID --approve "Place order" # the same, with the step a gate stopped at approved
parachute runs                              # recent runs, and which are still running
```

`status`, `page` and `runs` print text for a person; add `--json` for a program. `start` and `wait` always print JSON.

To run several tasks at once, each in its own tab, pass them as JSON, one object per line, from a file or from stdin. The keys are `goal`, `start`, `hints`, `id`, `no_goto`, `read_only`, `approve`, `gate`, `files` and `out`.

```bash
printf '%s\n' '{"goal": "...", "start": "https://..."}' '{"goal": "...", "start": "https://..."}' | parachute run --task - --json
```

For Hermes Agent, copy [`integrations/hermes/SKILL.md`](../integrations/hermes/SKILL.md) into your skills folder. For Claude Code or Codex, paste this prompt:

> Install Parachute with `uv tool install git+https://github.com/andrewmlu/parachute`, read its README, then use `parachute run "<goal>" --start <url> --json` for any browser task I give you, instead of clicking step by step.

## Many items

An answer holds about 600 tokens in fast mode, too few for 50 orders or 100 posts. Give `--out FILE` (or `"out": "FILE"` in a task) and the model saves each item with `{"save": {...}}` or `{"save": [{...}, ...]}`; each item is appended to FILE as one JSON line as it arrives, and a reply has no length limit. Such a run sees the whole page text every turn (up to 20,000 characters), so it saves every item a page shows, and an item it saves again, field for field, is skipped; the step history says how many were skipped and how many are saved so far. The result gives `out`, the file, and `saved`, how many items it holds (a resumed run counts those saved before it). Give each task its own file: tasks run together (`--task` with several) write to theirs at the same time, and a shared file can get their lines mixed. The `save` action is explained in the prompt only when a task has an output file.

```bash
parachute run "Save the title and price of every book in this category, across all its pages" --start URL --out books.jsonl
```

## Read-only by default

Runs are read-only unless you say otherwise. Parachute refuses a click on any control labelled buy, add to cart, pay, send, post, delete, follow or sign in, Enter or Space on a focused button or link with such a label, Enter in a field whose form's submit button has one, and Control or Meta+Enter in a field with no form (which sends in many chat and post boxes; approve it as `--approve Meta+Enter`), and it tells the model why. A click by pixel is checked by the label of what is under it. The guard checks labels only, so a button with no readable label still goes through. A plugin can refuse other clicks too.

Page dialogs are answered as they open, and the next page read says what each asked and what was done. An alert or a leave-page check is closed. A confirm is cancelled, unless it is the first dialog an approved click raises before the page settles, or the run is `--no-read-only`: then it is accepted. A prompt is always cancelled.

The model never types a secret. A `type` into a password, card number, CVC, card expiry or one-time-code field (known by its input type, its `autocomplete`, or words in its name, id or label such as card number, CVV or verification code) is refused, and the model is told that your credential store fills it. A promo, coupon, discount, gift, zip or postal code is not a secret. A secret field reads as `input card-number "Card number"`, and once filled as `value="(filled)"`, and the page draws it masked like a password, so its value reaches neither the model, the saved page text nor a screenshot.

To let a run take such a step:

- `--approve TEXT` (or `"approve": ["TEXT", ...]` in a task) lets one refused click through when its label is TEXT, case and spacing aside. Each approval is used once; repeat it to allow the step twice. The prompt tells the model which steps are approved, and the log records each approval on the click it allowed. The model cannot approve anything itself, and no approval overrides a plugin's refusal.
- `--gate` (or `"gate": true`) stops the run at a refused click that no approval covers, instead of telling the model no. The status is `handoff` (exit 6), the tab stays open, and `handoff.confirm` is `{"label", "url", "tab", "step"}`. To go on, run `parachute resume ID --approve TEXT`: it carries on in that tab with only the approvals given to `resume`.
- `--no-read-only`, or `"read_only": false` in a task, lets every such click through, for a goal such as submitting a form.

```bash
parachute start "Delete the draft named Test" --start URL --gate     # stops at Delete: status handoff, handoff.confirm
parachute resume ID --approve Delete                                  # carries on, with that one click approved
```

## Pages: popups, frames, uploads and downloads

A link, form or `window.open` that would open a new window or tab (a popup sign-in, say) loads in the run's own tab, so the run follows it and Chrome never comes to the front; a `window.open` with no click behind it does nothing, as Chrome's popup blocker would. A page's `window.print()` does nothing either, since a print sheet would come to the front; the next page read says the page asked to print. When a page meant as a popup closes itself, as a sign-in popup does when it is finished, the tab stays open and the next page read says so, so the model goes back to the page that opened it. A sign-in that needs the popup's link to its opener (`window.opener`) can't finish this way, and the page shows its own error.


A page read includes the text and controls of each same-origin iframe, in place and numbered like the page's own, so the model can click and type in them (a rich-text editor in a frame included; typing replaces its text). A frame from another site can't be read from the page, so it shows as one line, `[frame: https://host/path]`, and the model can `goto` it.

A run uploads only files you name: `--file PATH` (repeatable), or `"files": [...]` in a task. The prompt then lists them and explains the `upload` action, which gives a file input, or the button that opens one, an allowed file; any other path is refused. File inputs a page hides behind a styled button are listed in the page read for such a task. Chrome's file picker never opens: a click on a file input is refused, and a picker a button opens is answered with the file.

A file a run downloads is saved where Chrome saves downloads, `~/Downloads` unless Chrome's settings say otherwise; Parachute leaves that setting alone, because it is the whole browser's and other tabs share it. The next page read says when a download starts and ends, and the result lists each one as `{"url", "name", "state", "path", "folder"}`: `state` is `completed`, `canceled` or `inProgress` (a run waits up to 5 s at its end for one still going), and `path` is the file found by its name in `folder`, Chrome's `name (1).ext` for a second copy included, or `null` when it is not there, for example because Chrome saves elsewhere.

```bash
parachute run "Attach my CV to the application and stop before sending" --start URL --file ~/cv.pdf
```

## Modes

Each mode trades cost for speed. Every setting is in [`modes.json`](../src/parachute/modes.json), and `--set key=value` overrides any of them for one run.

| Mode | What the model reads | Actions per model call | Reasoning | Waits |
|---|---|---|---|---|
| `basic` | a screenshot every turn, and it clicks by pixel | one | medium | a fixed 1 s |
| `standard` | 12,000 characters of page text, and a screenshot on request | every action on the current page | low | browser events |
| `fast` (default) | 3,000 characters of page text around the visible part, plus `find` for the rest, or the whole page (up to 20,000) for one turn with `read all` | a whole plan, run as it streams | none | browser events |
| `unlimited` | the whole page text, with priority processing | a whole plan, run as it streams | none | browser events |

## Models and decision APIs

| Decision API | `--api` | Credential | Tested |
|---|---|---|---|
| ChatGPT sign-in through the Codex endpoint (Responses) | `codex` | Codex's `auth.json`, read only | live, all evals |
| OpenAI API (Responses) | `openai` | `OPENAI_API_KEY` | request format, unit tests |
| OpenRouter (Chat Completions) | `openrouter` | `OPENROUTER_API_KEY` | request format, unit tests |
| Any Chat Completions server, such as vLLM, Ollama or Gemini's OpenAI endpoint | `chat --base-url URL` | `PARACHUTE_API_KEY` | request format, unit tests |

Choose the model with `--model`. The prices behind the cost figures are in [`prices.json`](../src/parachute/prices.json). Parachute drives Chrome or Chromium over CDP and no other browser.

## Captures and replays

Parachute saves every page read, frame, action and decision under `--save-dir`, which defaults to `~/.parachute/captures`. Pass `--save-dir none` to keep nothing. Each run gets one `.jsonl` file with nanosecond timestamps, plus `.jpg` frames, in `<dir>/<YYYY-MM-DD>/`.

Replays need Pillow, which the `replay` extra installs: `uv tool install "parachute-cli[replay] @ git+https://github.com/andrewmlu/parachute"`.

```bash
parachute replay RUN.jsonl --out run.gif      # or .webp, or .mp4 with ffmpeg
```

A replay is drawn from the run's saved screenshots and timestamps; the tab runs in the background, so no screen recording of it exists. Under the page it says, in plain words, the one thing the run is doing at that moment ("Thinking…" while the model reads the page, "Clicking "Mahjong"", "Searching the page for "tiles": found once"), with a box on the element an action used and a drawn cursor. The pages visited so far fill in as a route, and the clock is the run's real time. Actions a model sends together run within milliseconds of each other, so the replay shows them one at a time, each for at least 0.6 s, and catches up in the waits that follow; the total stays close to the run's real time.

## What leaves your computer

The page text, and a screenshot when one is used, go to the decision API you chose. Parachute sends nothing anywhere else and has no telemetry. Give it a Chrome profile that is signed in only where you want it to act. [SECURITY.md](../SECURITY.md) has the details.

## Roadmap

- An MCP server alongside the CLI.
- Live evals on OpenRouter and local models.
- Continuous frame capture for pages that change without navigating, such as video and canvas apps.
