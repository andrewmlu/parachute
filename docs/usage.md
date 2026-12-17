# Using Parachute

## First run

You need Python 3.11 or later and Chrome or Chromium. Install with `uv tool install git+https://github.com/andrewmlu/parachute`; on PyPI it will be `parachute-cli`. Do not `pip install parachute`: that PyPI name belongs to an unrelated drone tool.

Parachute drives a Chrome that listens on a debugging port. Start one with a profile of its own, so it never touches your everyday browser:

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

Any agent that can run a shell command can use Parachute, including Claude Code, Codex and Hermes Agent. With `--json`, Parachute prints one result object per task with these fields: `status`, `reason`, `answer`, `final_url`, `wall_s`, `steps`, `cost_usd`, `notes`, `log`, `image`, `page_text`, `tab`, `pages` and `key_pages`.

`image` is a full-page screenshot of the page the run ended on, taken as it ended, so a total or a confirmation at the bottom of the page is in it. `page_text` is that page's text in a file beside it. Both go under `--save-dir` (default `$PARACHUTE_SAVE_DIR` or `~/.parachute/captures`). `tab` is set when the tab was left open: after a hand-off, or with `--keep-tab`.

The last page is not always the one that matters, so the result also lists `pages`, every page the run read (step, title, URL, and the paths of its saved picture and text), and `key_pages`, the pages the model marked as holding what was asked for, each with a full-page picture taken when it was marked and a line saying why. A hand-off's page is always a key page. `parachute page ID --step N` gives any of them.

`status` is one of:

- `done`
- `failed`: the model gave up, and `reason` says why
- `max_steps`
- `timeout`
- `over_budget`
- `stopped`: `parachute stop` asked it to
- `handoff`: a plugin stopped it for a person's step, and left the tab open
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
parachute runs                              # recent runs, and which are still running
```

`status`, `page` and `runs` print text for a person; add `--json` for a program. `start` and `wait` always print JSON.

To run several tasks at once, each in its own tab, pass them as JSON, one object per line, from a file or from stdin. The keys are `goal`, `start`, `hints`, `id`, `no_goto` and `read_only`.

```bash
printf '%s\n' '{"goal": "...", "start": "https://..."}' '{"goal": "...", "start": "https://..."}' | parachute run --task - --json
```

For Hermes Agent, copy [`integrations/hermes/SKILL.md`](../integrations/hermes/SKILL.md) into your skills folder. For Claude Code or Codex, paste this prompt:

> Install Parachute with `uv tool install git+https://github.com/andrewmlu/parachute`, read its README, then use `parachute run "<goal>" --start <url> --json` for any browser task I give you, instead of clicking step by step.

## Read-only by default

Parachute does not pause before an irreversible step, so runs are read-only unless you say otherwise. It refuses a click on any control labelled buy, add to cart, pay, send, post, delete, follow or sign in, and it tells the model why. Pass `--no-read-only`, or put `"read_only": false` in a task, for a goal that should press such buttons, such as submitting a form. The guard checks labels only. Pressing Enter in a focused field, or a button with no readable label, still goes through.

## Modes

Each mode trades cost for speed. Every setting is in [`modes.json`](../src/parachute/modes.json), and `--set key=value` overrides any of them for one run.

| Mode | What the model reads | Actions per model call | Reasoning | Waits |
|---|---|---|---|---|
| `basic` | a screenshot every turn, and it clicks by pixel | one | medium | a fixed 1 s |
| `standard` | 12,000 characters of page text, and a screenshot on request | every action on the current page | low | browser events |
| `fast` (default) | 3,000 characters of page text around the visible part, plus `find` for the rest | a whole plan, run as it streams | none | browser events |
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

- A confirmation step before irreversible actions, beyond the read-only guard.
- An MCP server alongside the CLI.
- Live evals on OpenRouter and local models.
- Continuous frame capture for pages that change without navigating, such as video and canvas apps.
