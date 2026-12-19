---
name: parachute
description: "Use for a Chrome task that should finish fast and unattended. Runs Parachute."
---

# Parachute: fast Chrome tasks

Parachute does one browser task in a background tab of the Chrome you already drive over CDP, and returns when the task is done. Use it instead of step-by-step browser tools when the task is clear and you only need the result.

## Run

```bash
parachute run "GOAL IN PLAIN WORDS" --start https://example.com --json
```

It prints one JSON object with `id` (pass it to `resume` after a hand-off), `status`, `reason`, `answer`, `final_url`, `wall_s`, `steps`, `cost_usd`, `notes`, `log` (the run's saved frames and page reads), `image` (a full-page screenshot of where it ended, taken as it ended), `page_text` (that page's text, in a file) and, when the tab was left open, `tab`, plus `pages` (every page read: step, title, url, image, text), `key_pages` (the pages the run marked as holding the answer, each with a full-page image and why) and `downloads` (each file it downloaded: url, name, state, path). With `--out`, it also gives `out` and `saved`. To show the user what the run found, send the `key_pages` images, or `image` when there are none. The exit code follows the status:

| Exit | Status |
|---|---|
| 0 | done |
| 1 | failed, or max_steps |
| 2 | bad arguments |
| 3 | timeout, over_budget, or stopped |
| 4 | error, including setup problems (no Chrome, no sign-in, usage limit used up); `reason` says what to fix |
| 5 | still running (from `wait`) |
| 6 | handoff: a plugin or `--gate` stopped the run for a person's step; `reason` says which, `handoff` holds what the page shows (`handoff.confirm` for a gate: label, url, tab, step), and the tab stays open |

Options:

- `--timeout SECONDS` and `--max-cost USD` bound a run.
- Runs are read-only by default and refuse clicks labelled buy, add to cart, pay, send, post, delete, follow or sign in. `--approve TEXT` lets the one control labelled TEXT through, once (repeat the flag for more); `--gate` stops the run at any other such click with status handoff, and `parachute resume ID --approve TEXT` carries on in that tab. `--no-read-only` lets a run press them all.
- `--file PATH` lets a run upload that file, and no other. `--out FILE` lets it save many items (orders, posts) as JSON lines instead of fitting them in the answer.
- The model never types a password, card number, CVC or one-time code; fill those from your credential store on the tab, then `resume`.
- `--mode basic|standard|fast|unlimited` trades cost for speed. `fast` is the default, and `parachute modes` lists them.
- `--api codex` (the default) uses the ChatGPT sign-in Codex already holds. `--api openrouter` needs `OPENROUTER_API_KEY`, and `--api chat --base-url URL` reaches any Chat Completions server.
- `--cdp URL` points at Chrome (default `http://127.0.0.1:9222`, or `PARACHUTE_CDP`).
- `--save-dir DIR` (or `PARACHUTE_SAVE_DIR`) is where every frame and page read is kept, in `<DIR>/<YYYY-MM-DD>/`. Point it at the folder your harness keeps browser captures in, in a subfolder of its own.
- `parachute doctor` checks Chrome and the sign-in without spending anything.

## Without waiting

```bash
parachute start "GOAL" --start URL      # prints {"id": ...} at once
parachute status ID --json              # state, page, last steps, notes, elapsed_s and cost_usd so far
parachute steer ID "TEXT"               # a correction or hint; the run follows it from its next step
parachute stop ID                       # ends the run at its next step (status stopped)
parachute page ID --json                # a fresh full-page screenshot and the text of its page, if the tab is open
parachute page ID --step N --json       # the page it read at step N, as saved then
parachute wait ID --timeout 300         # blocks until it ends and prints the result (exit 5 if still running)
parachute resume ID                     # carries on from its steps so far, in the tab a hand-off left open
parachute resume ID --approve TEXT      # the same, with the step a gate stopped at approved
parachute runs                          # recent runs, and which are still running
```

Without `--json`, `status`, `page` and `runs` print plain text for a person, and `status --follow` keeps printing as the run moves.

To run several tasks at once, each in its own tab, pipe one JSON object per line (`goal`, `start`, `hints`, `id`, `no_goto`, `read_only`, `approve`, `gate`, `files`, `out`) into `parachute run --task - --json`. It prints one result line per task.

## Rules

- Give the start URL and say what "done" looks like, for example "reply with the price".
- `--no-goto` stops it typing URLs after the start page, for games or sites that should be walked by links.
- A run whose `status` is not `done` did not finish. Read `reason`, then `log`, before trying again, and use `resume` rather than starting over.
- The read-only guard checks labels only, and with `--no-read-only` nothing pauses before paying, sending or deleting; use `--approve` and `--gate` for a run that should take one such step. Give it only goals you would run unattended, and never put a password in the goal.

## Replay

```bash
parachute replay LOG.jsonl --out run.gif
```

This renders the run at 1x speed from its frames and timestamps, with a drawn cursor and each action shown on the frame. It is a rendition, not a screen recording.
