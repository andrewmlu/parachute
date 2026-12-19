<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/wordmark-dark.svg">
    <img src="docs/wordmark-light.svg" alt="Parachute" width="300">
  </picture>
</p>

<h3 align="center">Skydive for the rest of us.</h3>

<p align="center"><b><a href="#speed-and-cost">Up to 6x faster</a> Chrome tasks, from one CLI your agent can call.</b></p>

<p align="center">Give Parachute a goal and a start page. It does the task in a background tab of your Chrome with the model you choose, and hands back the answer as JSON.</p>

<p align="center">
  <a href="https://github.com/andrewmlu/parachute/actions/workflows/ci.yml"><img src="https://github.com/andrewmlu/parachute/actions/workflows/ci.yml/badge.svg" alt="ci"></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.11%2B-blue.svg" alt="python 3.11+"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="license: MIT"></a>
</p>

<p align="center">
  <a href="#demo">Demo</a> ·
  <a href="#speed-and-cost">Speed and cost</a> ·
  <a href="#get-started">Get started</a> ·
  <a href="#features">Features</a> ·
  <a href="#roadmap">Roadmap</a> ·
  <a href="docs/usage.md">Docs</a>
</p>

```bash
uv tool install git+https://github.com/andrewmlu/parachute
parachute run "Get from Pizza to Mona Lisa by clicking links, then give the path" \
  --start https://en.wikipedia.org/wiki/Pizza --no-goto --json
```

## Demo

![A real Wikispeedruns round played by Parachute, Kamehameha I to Mahjong, from the click on Start to the finish page in 16.8 seconds](docs/demo.gif)

A real [Wikispeedruns](https://wikispeedruns.com) round, Kamehameha I to Mahjong by article links only, with GPT-6.1 Terra in fast mode. The replay plays at real speed from the click on Start to the finish page, 16.8 s on the run's own clock, and is drawn from the run's saved screenshots. Ten runs of this round all reached Mahjong, in 18.5 to 30.6 s each from opening the tab.

## Speed and cost

| | Time (s) | Faster | Cost (¢) |
|---|--:|--:|--:|
| Standard browser tools | 100.1 | 1.0x | 1.12 |
| Parachute `basic` | 60.3 | 1.7x | 1.16 |
| Parachute `standard` | 24.3 | 4.1x | 0.42 |
| **Parachute `fast`** | **22.0** | **4.6x** | **0.36** |
| Parachute `unlimited` | 17.4 | 5.8x | 4.46 |

Four short tasks (a Wikipedia route, a form, a shop lookup and a Wikipedia search), three runs of each task per mode, with GPT-6.1 Terra on 18 December 2026 (label `v0.4`; the standard-browser-tools row is from 16 December). Every Parachute run passed. Time is the sum of the four tasks' median times, in seconds. The first row is standard browser tools (e.g., Hermes, Codex, etc.), which click through a page one tool call at a time; it was measured with [Hermes Agent](https://github.com/NousResearch/hermes-agent)'s browser tools on the same model. `fast` is the default mode. Cost is in US cents per run: what the tokens would cost at OpenAI's API prices, whichever way you pay for them.

On thirteen everyday tasks (Amazon orders, cart and checkout, a grocery search, an X feed, GitHub, a long article, a form, a docs search, a slow page, and saving a paginated list or 20 orders to a file), fast mode's median time was at or under Hermes's browser tools' on every one, three runs a side on the same model (for the checkout, Hermes's last real run stands in, as its tools have no guard against a slip that spends): 157.9 s against 304.9 s over the twelve both sides ran live, 1.9x faster at 54% of the cost, with 36 of 36 runs passing against 35 of 36.

On fifteen longer read-only tasks (GOV.UK forms, paginated lists, chains of three to seven Wikipedia articles, the Python docs, MDN and GitHub), fast mode passed all 23 of its runs in 147.9 s against 399.5 s for standard browser tools, 2.7x faster, at half the cost. Seven of those tasks were held aside and never used for tuning.

OpenAI meters [Skydive](https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac) at 50 credits a minute at Default, about $120 an hour at the same API prices. Parachute fast cost $2.37 per hour of running. Skydive's speed has not been measured on these tasks. [BENCHMARKS.md](BENCHMARKS.md) has every table, the method and how to rerun it.

## Get started

You need Python 3.11 or later, Chrome or Chromium, and a model. A ChatGPT sign-in held by [Codex](https://github.com/openai/codex) works with no API key.

1. Install Parachute with the `uv` line above, or with `pip install git+https://github.com/andrewmlu/parachute`.

2. Start a Chrome that listens on a debugging port, with a profile of its own so it never touches your everyday browser. Sign that profile in only where you want Parachute to act.

   ```bash
   # macOS
   "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
     --remote-debugging-port=9222 --user-data-dir="$HOME/.parachute/chrome"
   # Linux
   google-chrome --remote-debugging-port=9222 --user-data-dir="$HOME/.parachute/chrome"
   ```

3. Check Chrome and the model sign-in. `doctor` does not call the model, and if something is missing it says what to run.

   ```
   $ parachute doctor
   ok    Chrome at http://127.0.0.1:9222: Chrome/160.0.8195.19
   ok    codex sign-in found for gpt-6.1-terra (not called: doctor spends nothing)
   ```

4. Run a task.

   ```
   $ parachute run "Get from Pizza to Mona Lisa by clicking links, then give the path" \
       --start https://en.wikipedia.org/wiki/Pizza --no-goto
   [task] step 1: click "Italy"; click "Leonardo da Vinci"; click "Mona Lisa" [first token 1.1s]
   [task] done in 5.6s, 1 steps, $0.0018 API-equivalent
     answer: Pizza → Italy → Leonardo da Vinci → Mona Lisa
   ```

5. Hand it to your agent. Any agent that can run a shell command can use Parachute, including Claude Code, Codex and Hermes Agent. For Hermes, copy [`integrations/hermes/SKILL.md`](integrations/hermes/SKILL.md) into your skills folder. For the others, paste this:

   > Install Parachute with `uv tool install git+https://github.com/andrewmlu/parachute`, read its README, then use `parachute run "<goal>" --start <url> --json` for any browser task I give you, instead of clicking step by step.

## Features

- **Your own Chrome:** runs in a background tab over the DevTools port; your tabs stay where they are, and Chrome never comes to the front: a page's new windows open in the run's own tab, and the native file picker is never shown.
- **Acts while the plan streams:** one model call per page, and each click or keystroke starts as soon as its line arrives.
- **Reads pages as text:** about 10 ms a page, with a screenshot only when the mode or the model needs one.
- **Uploads:** `--file PATH` lets a run upload that file, and no other, into a file input or the button that opens one; the native file picker never opens.
- **Many items:** `--out FILE` lets a run save items as JSON lines, for 50 orders or 100 posts that would not fit in an answer.
- **Downloads:** the result lists each file a run downloaded, with its state and where Chrome saved it.
- **Frames:** a same-origin iframe is read in place, its buttons and fields numbered and usable like the page's own; a frame from another site shows as `[frame: URL]`, which the model can open.
- **Your choice of model:** a ChatGPT sign-in through Codex with no API key, the OpenAI API, OpenRouter, or any Chat Completions server such as vLLM or Ollama.
- **Four modes:** `basic`, `standard`, `fast` and `unlimited` trade cost for speed; `fast` is the default.
- **Read-only by default:** refuses clicks on buy, pay, send, post, delete, follow or sign in, unless you approve that one step with `--approve`, have the run stop and ask with `--gate`, or pass `--no-read-only`.
- **No secrets to the model:** it never types a password, card number, CVC or one-time code, and their values never reach it, in page text or in a screenshot.
- **Page actions:** hover menus, key combos such as `Control+A`, waiting for a text to show, scrolling inside a box, and `read all` to read a long page in one turn.
- **Limits:** a run stops at the time, cost or step limit you set with `--timeout`, `--max-cost` or `--max-steps`.
- **JSON result:** status, answer, final URL, a full-page screenshot, time and cost, with an exit code for each outcome.
- **Parallel runs:** several tasks at once from a JSON-lines file, each in its own tab.
- **Background runs:** `start` returns an id at once; `status --follow`, `steer`, `wait`, `stop` and `resume` handle the rest.
- **Every page kept:** each page a run reads is saved as text and a screenshot, and the pages that hold the answer come back as `key_pages`.
- **Replays:** `parachute replay` turns any run into a GIF, WebP or MP4 at real speed, like the demo.

## Roadmap

- An MCP server alongside the CLI.
- Live evals on OpenRouter and local models.
- Continuous frame capture for pages that change without navigating, such as video and canvas apps.

## Commands

Examples are from real runs, with long paths shortened to `…` and long JSON trimmed.

`run` does a task now and prints the answer. Add `--json` for one result object a program can read:

```
$ parachute run "Get from Pizza to Mona Lisa by clicking links, then give the path" --start https://en.wikipedia.org/wiki/Pizza --no-goto --json
{"status": "done", "answer": "Pizza → Italy → Leonardo da Vinci → Mona Lisa",
 "final_url": "https://en.wikipedia.org/wiki/Mona_Lisa", "steps": 2, "wall_s": 7.666, "cost_usd": 0.004189,
 "image": "…/2026-12-18/144556.524_en.wikipedia.org_5BCF7648.jpg", "page_text": "…/144556.524_en.wikipedia.org_5BCF7648.txt",
 "pages": [{"step": 1, "title": "Pizza - Wikipedia", …}, {"step": 2, "title": "Italy - Wikipedia", …}, {"step": 2, "title": "Mona Lisa - Wikipedia", …}], …}
```

Useful options: `--mode`, `--timeout 120` and `--max-cost 0.10` to bound a run, `--max-steps`, `--keep-tab` to leave the tab open, and `--task FILE` (or `--task -` for stdin) to run several tasks given as JSON lines, each in its own tab.

<details>
<summary><b>Background runs: start, status, steer, wait, stop, resume, runs</b></summary>

`start` runs a task in the background and prints its id at once:

```
$ parachute start "List the title and price of every book on the first page of the Travel category, one per line." --start https://books.toscrape.com/
{"id": "20261216-181652-88efdc", "dir": "…/runs/20261216-181652-88efdc", "pid": 32075, "status": "running"}

$ parachute status 20261216-181652-88efdc
20261216-181652-88efdc  running  4s  $0.0018  List the title and price of every book on the first page of the Travel category, one per line.
  page: Travel | Books to Scrape - Sandbox (https://books.toscrape.com/catalogue/category/books/travel_2/index.html)
  1. click "Travel" → Travel | Books to Scrape - Sandbox (https://books.toscrape.com/catalogue/category/books/travel_2/index.html)
```

`steer` changes the task while it runs; the run reads it at its next step. `wait` blocks until the run ends, without polling, and prints the result:

```
$ parachute steer 20261216-181652-88efdc "Only the three cheapest books, with their prices."
$ parachute wait 20261216-181652-88efdc
{"status": "done", "wall_s": 15.275, "answer": "The Road to Little Dribbling: Adventures of an American in Britain (Notes From a Small Island #2) — £23.21\n1,000 Places to See Before You Die — £26.08\nThe Great Railway Bazaar — £30.54", …}
```

The rest:

```bash
parachute status ID --follow     # print again each time the run moves, until it ends; --json for a program
parachute stop ID                # end the run at its next step (status stopped)
parachute resume ID              # carry on from its steps so far, in the tab a hand-off left open
parachute runs                   # recent runs, newest first, and which are still running
```

</details>

<details>
<summary><b>Pages and key pages</b></summary>

Every page a run reads is saved, as a screenshot and as text. The result lists them under `pages`. The model can mark the pages that hold what was asked for, and those come back as `key_pages`, each with a full-page screenshot and a line saying why. `image` is a full-page screenshot of where the run ended, so a total at the bottom of the page is in it.

`page` gets any of them:

```
$ parachute page 20261216-181652-88efdc --step 1
id: 20261216-181652-88efdc
status: done
step: 1
title: All products | Books to Scrape - Sandbox
url: https://books.toscrape.com/
image: …/2026-12-16/181652.435_books.toscrape.com_B79E2D86.jpg
text: …/2026-12-16/181652.435_books.toscrape.com_B79E2D86.txt
```

Without `--step`, `page ID` takes a fresh full-page screenshot of the page the run is on, if its tab is still open.

</details>

<details>
<summary><b>Replays</b></summary>

`replay` turns a run's saved screenshots and timestamps into a GIF, WebP or MP4 like the demo. It needs Pillow, which the `replay` extra installs (`uv tool install "parachute-cli[replay] @ git+https://github.com/andrewmlu/parachute"`), and ffmpeg for MP4.

```bash
parachute replay …/2026-12-16/134730_wikispeedruns.jsonl --start-at click --end-at /finish --out demo.gif
```

The replay plays at the run's real speed, ten frames a second, and its clock ticks from 0.0 to the run's final time like a stopwatch. Actions the model sent together share one caption.

`--start-at` begins the replay at the first action it names, with the clock at 0.0 there (a verb such as `click`, or part of the action's label), and `--end-at` ends it at the first later action or page it names (part of a URL works too). For a game round, `--start-at click --end-at /finish` shows only the time from the start click to the finish page. Each run's log is the `log` field of its result.

</details>

## Modes

| Mode | What the model reads | Actions per model call | Cost per hour running |
|---|---|---|--:|
| `basic` | a screenshot every turn; clicks by pixel | one | $2.77 |
| `standard` | 12,000 characters of page text, a screenshot on request | every action on the current page | $2.48 |
| `fast` (default) | the whole page up to 20,000 characters, else 3,000 around the visible part or a `find`'s first hit, plus `read all` for one turn | a whole plan, run as it streams | $2.37 |
| `unlimited` | the whole page, at priority prices | a whole plan, run as it streams | $25.09 |

`parachute modes` lists them, and `--set key=value` overrides any setting in [`modes.json`](src/parachute/modes.json) for one run.

## Models and sign-in

| Decision API | `--api` | Credential | Run live |
|---|---|---|---|
| ChatGPT sign-in through the Codex endpoint | `codex` (default) | the sign-in Codex keeps in `~/.codex/auth.json`, read and never written | yes, every number here |
| OpenAI API | `openai` | `OPENAI_API_KEY` | no; request format unit-tested |
| OpenRouter | `openrouter` | `OPENROUTER_API_KEY` | no; request format unit-tested |
| Any Chat Completions server (vLLM, Ollama, Gemini's OpenAI endpoint) | `chat --base-url URL` | `PARACHUTE_API_KEY` | no; request format unit-tested |

The default model is `gpt-6.1-terra`; choose another with `--model`. The prices behind the cost figures are in [`prices.json`](src/parachute/prices.json). The page text, and a screenshot when one is used, go to the API you chose and nowhere else; there is no telemetry.

## Read-only by default

Runs are read-only unless you say otherwise: a click on a control labelled buy, add to cart, pay, send, post, delete, follow or sign in is refused, and the model is told why. Three ways let a run press such a button:

- `--approve TEXT` lets one such click through, once, when its label is TEXT, case and spacing aside. Repeat the flag for more steps, or give `"approve": [...]` in a task. The model is told which steps are approved; only the caller's flags approve anything, and a plugin's refusal stands whatever is approved.
- `--gate` stops the run at a risky click nobody approved, with status `handoff` and the tab left open. `handoff.confirm` gives the label, page, tab and step, and `parachute resume ID --approve TEXT` carries on from there.
- `--no-read-only`, or `"read_only": false` in a task, lets every such click through, for a goal such as submitting a form.

Enter or Space on a focused risky button or link, and Enter in a field whose form's submit button is risky, are held to the same rule. The guard reads labels only, so a button with no readable label still goes through.

Page dialogs are closed as they open. A confirm is cancelled, so a dialog never approves anything, unless it is the one a click you approved raises, or the run is `--no-read-only`; then it is accepted. A prompt is always cancelled. The next page read says what each dialog asked and how it was answered.

The model never types a secret. A `type` into a password, card number, CVC, card expiry or one-time-code field (known by its input type, its `autocomplete`, or words in its name, id or label such as card number, CVV or verification code) is refused, and the model is told that your credential store fills it. A promo, coupon, discount, gift, zip or postal code is not a secret. A secret field reads as `input card-number "Card number"`, and once filled as `value="(filled)"`, and the page draws it masked like a password, so its value reaches neither the model, the saved page text nor a screenshot.

## For agents

`parachute run "<goal>" --start <url> --json` prints one result object. Its fields are `id` (for `resume` after a hand-off), `status`, `reason`, `answer`, `final_url`, `wall_s`, `steps`, `cost_usd`, `notes`, `log`, `image`, `page_text`, `tab` (set when the tab was left open), `pages`, `key_pages`, `downloads`, and `out` and `saved` with `--out`. The exit code follows the status:

| Exit code | Status |
|---|---|
| 0 | `done` |
| 1 | `failed` (the model gave up; `reason` says why) or `max_steps` |
| 2 | bad arguments |
| 3 | `timeout`, `over_budget` or `stopped` |
| 4 | `error`, including setup problems: no Chrome, no sign-in, a used-up usage limit |
| 5 | still running (from `wait --timeout`) |
| 6 | `handoff`: a plugin or `--gate` stopped the run for a person's step and left the tab open |

[llms.txt](llms.txt) is a short summary for models, and [docs/usage.md](docs/usage.md) has the full usage.

## How it works

<p align="center">
  <picture>
    <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="docs/how-it-works-tall-dark.svg">
    <source media="(max-width: 600px)" srcset="docs/how-it-works-tall-light.svg">
    <source media="(prefers-color-scheme: dark)" srcset="docs/how-it-works-wide-dark.svg">
    <img src="docs/how-it-works-wide-light.svg" alt="How a Parachute run goes: 1. You give a goal and a start page. 2. It opens a background tab in your Chrome. 3. It reads the page as text. 4. The model writes a plan, streamed line by line. 5. Each step runs as soon as its line arrives. Steps 3 to 5 repeat until the task is done. 6. It returns the answer as JSON." width="900">
  </picture>
</p>

Most of a browser agent's time goes to model calls. Standard browser tools make one call per click; Parachute makes one per page and starts each step while the model is still writing the rest. [docs/how-it-works.md](docs/how-it-works.md) shows where the seconds go in one run.

## Limits

- It is not a scraper for thousands of pages.
- The read-only guard and `--gate` know a risky step by its label only.
- Bot checks and sign-in walls end a run with status `failed`; Parachute does not get around them.
- Popups load in the run's own tab, so a sign-in that needs the popup's link back to its opener (`window.opener`) can't finish there.
- Clicking by link text can pick the wrong link when two links share words: one long-task run took 66 s because of it.
- Chrome and Chromium only, over the DevTools protocol.
- Only the Codex sign-in has been run live; the other APIs are tested offline.

## More

- [docs/usage.md](docs/usage.md): the same material at more length, with batch tasks and captures.
- [docs/how-it-works.md](docs/how-it-works.md): the loop, and where the seconds go.
- [BENCHMARKS.md](BENCHMARKS.md): every eval, the run counts, and how to rerun them.
- [SECURITY.md](SECURITY.md), [CONTRIBUTING.md](CONTRIBUTING.md), [CHANGELOG.md](CHANGELOG.md). MIT licence.

Parachute is inspired by [OpenAI Skydive](https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac) and [Freefall](https://github.com/walidboulanouar/freefall).
