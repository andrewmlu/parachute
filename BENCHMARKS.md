# Benchmarks

Every number here comes from committed eval rows. To render the short-task tables again:

```bash
parachute report evals/results/2026-12-16.jsonl --label v0.2 --only wiki-game,form,books,wiki-search --baseline evals/baseline-hermes.json
```

## Setup

- Date: 2026-12-16. Model: `gpt-6.1-terra` through the Codex endpoint on a ChatGPT sign-in. Standard processing, except that unlimited mode uses priority processing.
- Chrome at 1280×800 on a Mac Studio, one background tab per run. Wall time runs from opening the tab to the result.
- Success is checked from the end state (the answer, the final URL or the page), never from what the model says about itself.
- The Hermes baseline is Hermes Agent's own browser tools on the same model at low reasoning, one run per task, including its 1 to 5 s start-up. Its form run's end state could not be checked from what it returned.
- Cost is API-equivalent: the run's tokens priced at [`prices.json`](src/parachute/prices.json) (Terra: $1.00 input, $0.05 cached input, $5.00 output per million tokens; priority costs twice that). "Cost per hour of running" is the total cost of a mode's runs divided by their total wall time.

## Short tasks

Four tasks from [`evals/tasks.json`](evals/tasks.json): a fixed Wikipedia route (Pizza to Mona Lisa by links, the `wiki-game` rows), a form fill and submit on httpbin, a shop lookup on books.toscrape.com, and a Wikipedia search. Three runs per task per mode (label `v0.2`).

| mode | runs | success | sum of median s | faster than Hermes | faster than basic | mean $ / run | $ / hour running |
|---|---|---|---|---|---|---|---|
| Hermes browser tools (baseline) | 4 | 3/3 (+1 unchecked) | 100.1 | 1.0× | 0.6× | 0.0112 | 1.60 |
| basic | 12 | 12/12 | 56.2 | 1.8× | 1.0× | 0.0108 | 2.80 |
| standard | 12 | 12/12 | 24.2 | 4.1× | 2.3× | 0.0073 | 4.31 |
| fast | 12 | 12/12 | 17.1 | 5.9× | 3.3× | 0.0031 | 2.46 |
| unlimited | 12 | 12/12 | 16.2 | 6.2× | 3.5× | 0.0507 | 46.56 |

| task | mode | runs | success | median s | min–max s | median steps | mean $ |
|---|---|---|---|---|---|---|---|
| books | Hermes baseline | 1 | 1/1 | 23.4 | – | 5 turns | 0.0096 |
| books | basic | 3 | 3/3 | 5.4 | 4.7–6.0 | 2 | 0.0033 |
| books | standard | 3 | 3/3 | 3.4 | 2.4–3.4 | 2 | 0.0031 |
| books | fast | 3 | 3/3 | 2.2 | 2.1–3.3 | 1 | 0.0025 |
| books | unlimited | 3 | 3/3 | 2.6 | 2.0–2.7 | 2 | 0.0067 |
| form | Hermes baseline | 1 | unchecked | 22.4 | – | 6 turns | 0.0119 |
| form | basic | 3 | 3/3 | 26.5 | 24.1–28.4 | 11 | 0.0208 |
| form | standard | 3 | 3/3 | 5.7 | 5.7–6.7 | 2 | 0.0022 |
| form | fast | 3 | 3/3 | 3.4 | 3.3–3.4 | 1 | 0.0012 |
| form | unlimited | 3 | 3/3 | 3.9 | 2.6–5.5 | 1 | 0.0033 |
| wiki-game | Hermes baseline | 1 | 1/1 | 33.7 | – | 11 turns | 0.0165 |
| wiki-game | basic | 3 | 3/3 | 16.2 | 15.6–16.9 | 6 | 0.0137 |
| wiki-game | standard | 3 | 3/3 | 9.9 | 9.8–10.7 | 5 | 0.0158 |
| wiki-game | fast | 3 | 3/3 | 6.7 | 6.0–9.8 | 3 | 0.0052 |
| wiki-game | unlimited | 3 | 3/3 | 6.2 | 4.5–6.3 | 2 | 0.1298 |
| wiki-search | Hermes baseline | 1 | 1/1 | 20.6 | – | 7 turns | 0.0066 |
| wiki-search | basic | 3 | 3/3 | 8.2 | 7.1–8.5 | 3 | 0.0055 |
| wiki-search | standard | 3 | 3/3 | 5.2 | 4.5–5.5 | 2 | 0.0081 |
| wiki-search | fast | 3 | 3/3 | 4.8 | 4.0–5.5 | 2 | 0.0035 |
| wiki-search | unlimited | 3 | 3/3 | 3.5 | 3.5–3.7 | 2 | 0.0630 |

Unlimited costs the most because it sends the whole page on every call, at priority prices. On the Wikipedia route that is about $0.13 a run.

The first matrix that morning, before the hill climb (unlabelled rows in the same file), had fast at 15.0 s and $0.0012 a run, and basic at 123.8 s. Fast now costs more per run because its prompt describes `find` and `note`. Its time is within noise of before. Basic is faster mostly on the Wikipedia route (82.0 s then, 16.2 s now); the cause was not isolated.

## Long tasks

Fifteen read-only tasks across several sites: multi-step forms on GOV.UK (a visa checker, a holiday calculator), counting through every page of a paginated list, finding a book by rating and price across a category, facts from three to seven Wikipedia articles in turn, questions answered from the Python docs and MDN, and investigating a GitHub repository. Eight were used for tuning (two runs each) and seven were held aside and never looked at while tuning (one run each). Parachute ran in fast mode. [evals/HILLCLIMB.md](evals/HILLCLIMB.md) has the tasks, every round and the noise; [evals/LONG-TASKS.md](evals/LONG-TASKS.md) has the first run against Hermes.

| | Hermes browser tools | Parachute fast, before the hill climb | Parachute fast, now |
|---|---|---|---|
| Tuned, 8 tasks | 8/8, 215.5 s, $0.0160 a run | 12/16, 201.7 s, $0.0173 | 16/16, 101.4 s, $0.0092 |
| Held aside, 7 tasks | 7/7, 184.0 s, $0.0157 | 6/7, 146.2 s, $0.0143 | 7/7, 77.4 s, $0.0083 |

Times are sums of medians. Two Amazon tasks are in the set but were not run: Amazon showed a bot check, and Parachute does not work around those.

Still weak: Parachute does not pause before an irreversible step (the read-only default refuses risky clicks by label only), and clicking by link text can open the wrong link when two links share words. One presidents run took 66 s for that reason.

## Skydive

Skydive's speed has not been measured on any of these tasks, so this file makes no speed claim about it.

On cost, OpenAI's [rate card](https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business) meters Skydive at 50 credits a minute at Default and 500 at Fastest. OpenAI prints no dollar price per credit. The value of about $0.04 is derived: GPT-6.1 Terra's credit rates ([ChatGPT pricing](https://learn.chatgpt.com/docs/pricing): 25, 1.25 and 125 credits per million input, cached and output tokens) equal its [API prices](https://developers.openai.com/api/docs/pricing) ($1.00, $0.05 and $5.00) at exactly $0.04 a credit. At API-equivalent prices that is about $2 a minute ($120 an hour) at Default and $20 a minute ($1,200 an hour) at Fastest. Parachute's figures use the same API prices for its own tokens, so the two are on one basis.

| | API-equivalent cost per hour of running |
|---|---|
| Parachute fast, short tasks | $2.46 |
| Parachute unlimited, short tasks | $46.56 |
| Skydive Default | about $120 |
| Skydive Fastest | about $1,200 |

A task that took Parachute fast 17 seconds would cost about $0.57 at Skydive Default's rate if Skydive took as long. Nobody has measured whether it does.

## The real Wikipedia game

The `wikispeedruns` task plays the [Wikispeedruns](https://wikispeedruns.com) prompt of 16 December 2026 (Kamehameha I to Mahjong) as a guest. Guest runs stay in the browser and never reach the site's leaderboard. Ten fast-mode runs (labels `v0.2`, `demo` and `wsr`) all reached Mahjong:

| Wall time | Steps | Cost | Links after Kamehameha I |
|---|---|---|---|
| 18.5 s | 6 | $0.0133 | Qing dynasty, Chinese culture, Mahjong |
| 19.6 s | 7 | $0.0166 | Qing dynasty, Chinese culture, Mahjong |
| 20.4 s | 7 | $0.0178 | Qing dynasty, Chinese culture, Mahjong |
| 20.9 s | 7 | $0.0173 | Qing dynasty, Chinese culture, Mahjong (the README's replay) |
| 25.9 s | 7 | $0.0173 | Qing dynasty, Beijing, Xiangqi, Board game, Mahjong |
| 27.8 s | 6 | $0.0124 | Qing dynasty, Chinese, China, People's Republic of China, Mahjong |
| 28.5 s | 7 | $0.0152 | Qing dynasty, Chinese art, Chinese culture, Mahjong |
| 28.8 s | 8 | $0.0184 | Qing dynasty, History of China, Gambling in Taiwan, Mahjong |
| 30.2 s | 10 | $0.0241 | Qing dynasty, History of China, Taiwan, Culture of Taiwan, Mahjong |
| 30.6 s | 9 | $0.0233 | Qing dynasty, Monarchy of China, Dynasties of China, Chinese culture, Mahjong |

The median is 26.8 s. About 2 s of each run is opening the round; the rest is reading articles, `find` calls and one model call per article. The time depends mostly on the route the model picks.

## What was tried

- Image size for basic mode, form and site search, one run each: scale 1.0 passed both (26.2 s and 7.9 s). Scales 0.75 and 0.5 failed the form and took 4 to 7 times longer on search. Basic keeps 1.0.
- Page text budget for fast mode, all tasks, three runs each: 3,000 characters took 13.9 s in sum at $0.0015 a run, and 2,000 took 18.7 s because it needed more steps. The earlier 4,000 was as fast within noise (14.6 s) and cost a third more. Fast uses 3,000.
- Whole-page text in unlimited mode against 4,000 characters, both on priority, Wikipedia route, three runs each: 4.4 s in one step against 6.9 s in two. Unlimited keeps the whole page.
- The first Wikispeedruns run took 109.3 s because of two bugs. The model typed into the site's logo, which reopened the round, and after going back every action waited 10 s, because a page restored from the back/forward cache never fires DOMContentLoaded. Parachute now types only into text fields and treats the main frame finishing loading as loaded.
