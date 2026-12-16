# Benchmarks

Every number here is rendered from the committed runs in [`evals/results/`](evals/results) by

```bash
parachute report evals/results/2026-12-16.jsonl --baseline evals/baseline-hermes.json
```

## Setup

- Date: 2026-12-16. Model: `gpt-6.1-terra` through the Codex endpoint on a ChatGPT sign-in, standard processing except where a mode says priority.
- Chrome at 1280×800 on a Mac Studio, one background tab per run. Wall time runs from opening the tab to the result.
- Tasks ([`evals/tasks.json`](evals/tasks.json)): a fixed Wikipedia route (Pizza → Mona Lisa, links only; the `wiki-game` rows), a form fill and submit (httpbin), a shop lookup (books.toscrape.com) and a site search (Wikipedia). Success is checked from the end state.
- Three runs per task per mode. The Hermes baseline is one run per task of Hermes Agent's own browser tools on the same model at low reasoning, including its 1 to 5 s start-up; its form run's end state could not be checked from what it returned.
- Cost is API-equivalent at [`prices.json`](src/parachute/prices.json) (Terra: $1.00 input, $0.05 cached input, $5.00 output per million tokens; priority ×2).
- Skydive comparison: Skydive is billed as plan allowance, not tokens. OpenAI publishes the weekly hours each plan buys; plan price ÷ hours gives about $4.62 per hour at Default and $42.74 at Fastest. "× cheaper" compares Parachute's cost per hour of running with that, which is the cost ratio when both take the same time on a task. Skydive's own time on these tasks has not been measured.

## Results

| mode | runs | success | sum of median s | speedup | vs basic | mean $ / run | $ / hour running | vs Skydive Default | vs Skydive Fastest |
|---|---|---|---|---|---|---|---|---|---|
| Hermes browser tools (baseline) | 4 | 3/3 (+1 unchecked) | 100.1 | 1.0× | 1.2× | 0.0112 | 1.60 | 2.9× cheaper | 27× cheaper |
| basic | 12 | 12/12 | 123.8 | 0.8× | 1.0× | 0.0124 | 1.45 | 3.2× cheaper | 30× cheaper |
| standard | 12 | 12/12 | 28.6 | 3.5× | 4.3× | 0.0085 | 4.05 | 1.1× cheaper | 11× cheaper |
| fast | 12 | 12/12 | 15.0 | 6.7× | 8.2× | 0.0012 | 1.08 | 4.3× cheaper | 40× cheaper |
| unlimited | 12 | 12/12 | 11.8 | 8.5× | 10.5× | 0.0046 | 5.11 | 0.9× cheaper | 8× cheaper |

| task | mode | runs | success | median s | min–max s | median steps | mean $ |
|---|---|---|---|---|---|---|---|
| books | Hermes baseline | 1 | 1/1 | 23.4 | – | 5 turns | 0.0096 |
| books | basic | 3 | 3/3 | 5.5 | 5.2–7.6 | 2 | 0.0033 |
| books | standard | 3 | 3/3 | 4.5 | 4.4–5.0 | 2 | 0.0030 |
| books | fast | 3 | 3/3 | 2.2 | 2.2–3.1 | 1 | 0.0012 |
| books | unlimited | 3 | 3/3 | 1.7 | 1.7–1.8 | 1 | 0.0032 |
| form | Hermes baseline | 1 | unchecked | 22.4 | – | 6 turns | 0.0119 |
| form | basic | 3 | 3/3 | 28.0 | 25.9–32.6 | 11 | 0.0190 |
| form | standard | 3 | 3/3 | 5.4 | 5.2–6.2 | 2 | 0.0018 |
| form | fast | 3 | 3/3 | 3.6 | 3.5–4.8 | 1 | 0.0010 |
| form | unlimited | 3 | 3/3 | 3.1 | 2.8–3.6 | 1 | 0.0020 |
| wiki-game | Hermes baseline | 1 | 1/1 | 33.7 | – | 11 turns | 0.0165 |
| wiki-game | basic | 3 | 3/3 | 82.0 | 62.6–84.4 | 12 | 0.0224 |
| wiki-game | standard | 3 | 3/3 | 13.5 | 10.2–13.9 | 6 | 0.0217 |
| wiki-game | fast | 3 | 3/3 | 4.8 | 4.8–5.2 | 1 | 0.0008 |
| wiki-game | unlimited | 3 | 3/3 | 4.7 | 4.5–8.2 | 1 | 0.0120 |
| wiki-search | Hermes baseline | 1 | 1/1 | 20.6 | – | 7 turns | 0.0066 |
| wiki-search | basic | 3 | 3/3 | 8.3 | 8.2–20.0 | 3 | 0.0049 |
| wiki-search | standard | 3 | 3/3 | 5.2 | 4.2–13.2 | 2 | 0.0076 |
| wiki-search | fast | 3 | 3/3 | 4.3 | 3.5–5.0 | 2 | 0.0017 |
| wiki-search | unlimited | 3 | 3/3 | 2.3 | 2.2–2.5 | 1 | 0.0013 |

## What was tried

- Image size for screenshot-only (basic) runs, form and site search, one run each: scale 1.0 passed both (26.2 s, 7.9 s); 0.75 and 0.5 failed the form and took 4 to 7 times longer on search. Basic keeps 1.0.
- Page text budget for fast mode, all tasks, three runs each: 3,000 characters took 13.9 s in sum at $0.0015 a run; 2,000 took 18.7 s (more steps). The earlier default of 4,000, in the committed runs, was as fast within noise (14.6 s against 15.0 s for 3,000 in the table above) and cost a third more, so fast now uses 3,000:

| mode | runs | success | sum of median s | speedup | vs basic | mean $ / run | $ / hour running | vs Skydive Default | vs Skydive Fastest |
|---|---|---|---|---|---|---|---|---|---|
| fast, text_budget 4000 | 12 | 12/12 | 14.6 |  |  | 0.0016 | 1.59 | 2.9× cheaper | 27× cheaper |

- Whole-page text in unlimited mode against 4,000 characters, both on priority, Wikipedia game, three runs each: 4.4 s in one step against 6.9 s in two. Unlimited keeps the whole page.

## The real Wikipedia game

The `wikispeedruns` task plays the [Wikispeedruns](https://wikispeedruns.com) prompt of the day for 16 December 2026 (Kamehameha I → Mahjong) as a guest. Guest runs are kept only in the browser and never reach the site's leaderboard. It is not in the matrix above, because it was added after those runs. Single runs on 16 December 2026 with GPT-6.1 Terra:

| Mode | Wall time | Model calls | Site's clock | Links | Cost | Route |
|---|---|---|---|---|---|---|
| fast | 28.5 s | 7 | 18.2 s | 4 | $0.0122 | Hawaiʻi (island), History of Hawaii, China, Mahjong |
| unlimited | 27.0 s | 8 | not recorded | 5 | $0.2857 | Qing dynasty, Dream of the Red Chamber, List of observances set by the Chinese calendar, Chinese New Year, Mahjong |

An earlier fast run, before two fixes, won in 109.3 s (4 links). Two Parachute bugs cost it about 70 s. First, the model typed into element 0, which was the site's logo, so Parachute clicked it and the round reopened. Second, after the model went back, every later action waited 10 s, because a page restored from the back/forward cache never fires DOMContentLoaded. Parachute now refuses to type into anything that is not a text field, and it treats the main frame finishing loading as loaded. Fast mode still spends a few calls looking for a link outside its 3,000-character window (End, Ctrl+F). Unlimited sees the whole article, but it pays for it on every call.
