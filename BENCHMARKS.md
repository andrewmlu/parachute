# Benchmarks

Every number here comes from committed eval rows. The current figures are label `v0.4` (18 December 2026, evening, after the speed work measured against Hermes's browser tools on everyday tasks); the `v0.3` tables from that morning and the `v0.2` tables (16 December) are kept below them. To run and render the short-task tables again:

```bash
parachute eval --only wiki-game,form,books,wiki-search --modes basic,standard,fast,unlimited --repeat 3 --label v0.4
parachute report evals/results/2026-12-18.jsonl --label v0.4 --only wiki-game,form,books,wiki-search --baseline evals/baseline-hermes.json
```

## Setup

- Dates: 2026-12-18 (`v0.4` in the evening, `v0.3` in the morning) and 2026-12-16 (`v0.2`), on the same setup. Model: `gpt-6.1-terra` through the Codex endpoint on a ChatGPT sign-in. Standard processing, except that unlimited mode uses priority processing.
- Chrome at 1280×800 on a Mac Studio, one background tab per run. Wall time runs from opening the tab to the result.
- Success is checked from the end state (the answer, the final URL or the page), never from what the model says about itself.
- The Hermes baseline is Hermes Agent's own browser tools on the same model at low reasoning, one run per task, including its 1 to 5 s start-up. Its form run's end state could not be checked from what it returned.
- Cost is API-equivalent: the run's tokens priced at [`prices.json`](src/parachute/prices.json) (Terra: $1.00 input, $0.05 cached input, $5.00 output per million tokens; priority costs twice that). "Cost per hour of running" is the total cost of a mode's runs divided by their total wall time.

## Everyday tasks against Hermes's browser tools

Thirteen tasks of the kind an assistant is asked to do every day, timed against Hermes Agent's own browser tools on the same model (Hermes at low reasoning), with the same wording and the same required output, three runs a side, all on 18 December 2026. Seven read the author's own signed-in accounts, read-only; the rest use public pages. Times run from the command to its exit on both sides, start-up included, and both sides are scored by the same check on the end state; a task that writes a file passes only with every row in the file. `evals/compare.py` runs the comparison and renders the table. Its task file is private because it reads those accounts, and the signed-in tasks' public rows keep only time, pass, steps and cost: [`results/compare/2026-12-18.jsonl`](evals/results/compare/2026-12-18.jsonl) (Parachute's first runs are label `before`, its last `v0.4`).

| task | what | Parachute fast, `before` | Parachute fast, `v0.4` | pass | Hermes browser tools | pass | $ a run, Parachute / Hermes |
|---|---|--:|--:|--:|--:|--:|--:|
| amz-orders | Amazon: the 5 latest orders' dates, totals and status | 16.9 | 6.3 (5.5–7.8) | 3/3 | 12.2 (11.8–12.4) | 3/3 | 0.0038 / 0.0117 |
| amz-20-file | Amazon: 20 latest orders to a JSON-lines file | 30.4 | 26.3 (26.0–27.8) | 3/3 | 54.7 (51.7–56.9) | 2/3 | 0.0127 / 0.0401 |
| amz-status | Amazon: the latest order not yet delivered | 5.4 | 4.3 (4.0–6.7) | 3/3 | 11.7 (11.7–11.8) | 3/3 | 0.0034 / 0.0114 |
| amz-cart | Amazon: the cart's items and subtotal | 8.6 | 5.8 (5.7–5.9) | 3/3 | 11.9 (11.4–14.1) | 3/3 | 0.0064 / 0.0096 |
| amz-checkout | Amazon: cart to the Place Your Order page, gated, not placed | 5.9 | 4.5 (4.4–4.5) | 3/3 | 98.0 (not run live) | – | 0.0059 / 0.2300 |
| wfm-search | Whole Foods: first 3 results for a search | 9.3 | 9.5 (9.2–9.6) | 3/3 | 29.3 (21.7–33.9) | 3/3 | 0.0071 / 0.0138 |
| x-feed | X: summarise about 15 posts of the home feed | 22.2 | 20.8 (16.4–27.0) | 3/3 | 25.4 (23.9–25.7) | 3/3 | 0.0260 / 0.0158 |
| gh-facts | GitHub: a repository's stars, latest commit, open issues | 9.4 | 10.1 (9.7–10.2) | 3/3 | 20.4 (17.8–21.7) | 3/3 | 0.0121 / 0.0174 |
| multi-page-file | 50 quotes over 5 pages to a JSON-lines file | 53.9 | 48.9 (48.1–49.0) | 3/3 | 73.0 (68.3–108.0) | 3/3 | 0.0192 / 0.0376 |
| long-article | a fact far down a long Wikipedia article | 9.6 | 4.2 (4.1–4.9) | 3/3 | 13.4 (12.1–17.9) | 3/3 | 0.0022 / 0.0087 |
| form-no-submit | fill a form and stop before submitting | 3.8 | 3.9 (3.8–4.2) | 3/3 | 14.0 (12.8–15.3) | 3/3 | 0.0015 / 0.0048 |
| search-open | search the Python docs, open the result | 10.0 | 8.6 (8.0–8.7) | 3/3 | 19.9 (19.6–21.9) | 3/3 | 0.0073 / 0.0100 |
| slow-page | wait for slow content and read it | 7.4 | 9.3 (7.9–9.5) | 3/3 | 18.9 (17.9–19.4) | 3/3 | 0.0016 / 0.0096 |
| signin-handoff | a sign-in run hands the password to the caller | 0.6 | 0.6 (0.6–0.6) | 3/3 | – (capability only) | – | 0.0000 / – |

Across the twelve tasks run live on both sides, Parachute fast took 157.9 s (186.9 s `before`) against Hermes's 304.9 s, 1.9× faster, at 54% of the cost per run, and passed 36 of 36 runs against 35 of 36 (one Hermes run wrote 10 of the 20 orders). Its median is at or under Hermes's on all thirteen timed tasks; `before`, it lost the order list by 4.6 s.

- amz-checkout: Hermes's side was not run live, since its tools have no guard against a slip that spends; its last real run of the same checkout (1 December: 98 s, 123 tool calls, $0.23) stands in. Parachute ran with `--gate`, approving only "Proceed to checkout" and "Continue to checkout", and stopped on the Place Your Order page every time. No order was placed.
- signin-handoff checks a capability only: with `--gate` on a public test login, the run hands the password field to the caller and types nothing. Its rows are not published: the hand-off comes from a plugin of the maintainer's own; without it, a run's typing into the password field is refused (cap-secret-refuse, label `v0.4-no-plugins`).
- Hermes's runs and Parachute's `before` runs were made in the same hour; the `v0.4` runs two to three hours later, when the endpoint was slower (see Short tasks). slow-page is 1.9 s slower than `before` (two of three runs took a second step) and gh-facts 0.7 s, both outside their `before` range and both still about half Hermes's time.
- gh-facts first checked for the latest commit message, which changes with every commit; the `v0.4` runs check that the answer gives stars and issues. Every run of both sides passed either way.
- What changed is in [`CHANGELOG.md`](CHANGELOG.md) under Unreleased. The order list lost to a turn spent asking for the rest of a 9,925-character page, a detour into one order's details for a total the site does not show, and a 190-token table as the answer; it now takes one step.

## Short tasks

Four tasks from [`evals/tasks.json`](evals/tasks.json): a fixed Wikipedia route (Pizza to Mona Lisa by links, the `wiki-game` rows), a form fill and submit on httpbin, a shop lookup on books.toscrape.com, and a Wikipedia search. Three runs per task per mode.

### v0.4 (18 December, evening; rows in [`results/2026-12-18.jsonl`](evals/results/2026-12-18.jsonl))

| mode | runs | success | sum of median s | faster than Hermes | faster than basic | mean $ / run | $ / hour running |
|---|---|---|---|---|---|---|---|
| Hermes browser tools (baseline) | 4 | 3/3 (+1 unchecked) | 100.1 | 1.0× | 0.6× | 0.0112 | 1.60 |
| basic | 12 | 12/12 | 60.3 | 1.7× | 1.0× | 0.0116 | 2.77 |
| standard | 12 | 12/12 | 24.3 | 4.1× | 2.5× | 0.0042 | 2.48 |
| fast | 12 | 12/12 | 22.0 | 4.6× | 2.7× | 0.0036 | 2.37 |
| unlimited | 12 | 12/12 | 17.4 | 5.8× | 3.5× | 0.0446 | 25.09 |

| task | mode | runs | success | median s | min–max s | median steps | mean $ |
|---|---|---|---|---|---|---|---|
| books | Hermes baseline | 1 | 1/1 | 23.4 | – | 5 turns | 0.0096 |
| books | basic | 3 | 3/3 | 5.1 | 4.6–5.8 | 2 | 0.0031 |
| books | standard | 3 | 3/3 | 2.9 | 2.4–3.6 | 1 | 0.0027 |
| books | fast | 3 | 3/3 | 2.2 | 2.1–3.8 | 1 | 0.0029 |
| books | unlimited | 3 | 3/3 | 2.0 | 1.9–2.3 | 1 | 0.0042 |
| form | Hermes baseline | 1 | unchecked | 22.4 | – | 6 turns | 0.0119 |
| form | basic | 3 | 3/3 | 27.5 | 26.0–28.6 | 11 | 0.0223 |
| form | standard | 3 | 3/3 | 5.5 | 5.1–6.2 | 2 | 0.0022 |
| form | fast | 3 | 3/3 | 4.4 | 3.4–5.0 | 1 | 0.0014 |
| form | unlimited | 3 | 3/3 | 3.9 | 2.7–4.1 | 2 | 0.0047 |
| wiki-game | Hermes baseline | 1 | 1/1 | 33.7 | – | 11 turns | 0.0165 |
| wiki-game | basic | 3 | 3/3 | 19.8 | 15.6–24.1 | 6 | 0.0155 |
| wiki-game | standard | 3 | 3/3 | 10.0 | 9.0–11.2 | 4 | 0.0097 |
| wiki-game | fast | 3 | 3/3 | 8.2 | 7.3–8.9 | 3 | 0.0074 |
| wiki-game | unlimited | 3 | 3/3 | 5.9 | 4.8–32.2 | 2 | 0.1241 |
| wiki-search | Hermes baseline | 1 | 1/1 | 20.6 | – | 7 turns | 0.0066 |
| wiki-search | basic | 3 | 3/3 | 7.9 | 7.6–8.6 | 3 | 0.0056 |
| wiki-search | standard | 3 | 3/3 | 5.9 | 4.6–6.1 | 2 | 0.0021 |
| wiki-search | fast | 3 | 3/3 | 7.1 | 5.7–7.4 | 3 | 0.0027 |
| wiki-search | unlimited | 3 | 3/3 | 5.7 | 5.6–5.9 | 2 | 0.0454 |

Fast took 22.0 s in sum against `v0.3`'s 18.3 s that morning, and every mode ran slower than in the morning, basic included, which these changes barely touch: the endpoint's median time to first token was 1.32 s per fast call against 1.17 s. Each fast task's median is inside `v0.3`'s range of runs except form (4.4 s against 3.7–4.2 s). Run in turns with the `v0.3` code in the same half hour, five runs each, the final code took 19.2 s in sum against `v0.3`'s 22.9 s, at the same cost per run (rows labelled `abf-*` in [`results/ab/2026-12-18.jsonl`](evals/results/ab/2026-12-18.jsonl); two earlier rounds there, `ab-*` and `ab2-*`, compared earlier commits of this work the same way). In those turns every fast task's median was inside or under `v0.3`'s range of runs (books 2.1 s, form 3.6, wiki-game 7.3, wiki-search 6.1). The Wikipedia route more often takes three steps now (a `find`, then the click), 7.3 s against 6.8 s in those turns; the shop lookup and the search are faster.

### v0.3 (18 December; rows in [`results/2026-12-18.jsonl`](evals/results/2026-12-18.jsonl))

| mode | runs | success | sum of median s | faster than Hermes | faster than basic | mean $ / run | $ / hour running |
|---|---|---|---|---|---|---|---|
| Hermes browser tools (baseline) | 4 | 3/3 (+1 unchecked) | 100.1 | 1.0× | 0.6× | 0.0112 | 1.60 |
| basic | 12 | 12/12 | 56.4 | 1.8× | 1.0× | 0.0111 | 2.82 |
| standard | 12 | 12/12 | 23.8 | 4.2× | 2.4× | 0.0072 | 4.37 |
| fast | 12 | 12/12 | 18.3 | 5.5× | 3.1× | 0.0023 | 1.68 |
| unlimited | 12 | 12/12 | 16.1 | 6.2× | 3.5× | 0.0277 | 22.51 |

| task | mode | runs | success | median s | min–max s | median steps | mean $ |
|---|---|---|---|---|---|---|---|
| books | Hermes baseline | 1 | 1/1 | 23.4 | – | 5 turns | 0.0096 |
| books | basic | 3 | 3/3 | 5.1 | 4.8–5.4 | 2 | 0.0039 |
| books | standard | 3 | 3/3 | 3.7 | 2.6–3.8 | 2 | 0.0032 |
| books | fast | 3 | 3/3 | 2.1 | 2.0–3.5 | 1 | 0.0021 |
| books | unlimited | 3 | 3/3 | 3.6 | 3.3–4.7 | 2 | 0.0076 |
| form | Hermes baseline | 1 | unchecked | 22.4 | – | 6 turns | 0.0119 |
| form | basic | 3 | 3/3 | 26.5 | 25.3–28.5 | 11 | 0.0221 |
| form | standard | 3 | 3/3 | 5.8 | 5.6–7.7 | 2 | 0.0024 |
| form | fast | 3 | 3/3 | 3.9 | 3.7–4.2 | 1 | 0.0013 |
| form | unlimited | 3 | 3/3 | 2.7 | 2.7–3.1 | 1 | 0.0026 |
| wiki-game | Hermes baseline | 1 | 1/1 | 33.7 | – | 11 turns | 0.0165 |
| wiki-game | basic | 3 | 3/3 | 16.2 | 15.8–17.0 | 6 | 0.0132 |
| wiki-game | standard | 3 | 3/3 | 9.9 | 8.8–10.2 | 4 | 0.0163 |
| wiki-game | fast | 3 | 3/3 | 7.6 | 5.0–8.9 | 2 | 0.0024 |
| wiki-game | unlimited | 3 | 3/3 | 5.4 | 5.3–5.5 | 1 | 0.0347 |
| wiki-search | Hermes baseline | 1 | 1/1 | 20.6 | – | 7 turns | 0.0066 |
| wiki-search | basic | 3 | 3/3 | 8.6 | 7.9–9.4 | 3 | 0.0054 |
| wiki-search | standard | 3 | 3/3 | 4.4 | 4.3–4.6 | 2 | 0.0070 |
| wiki-search | fast | 3 | 3/3 | 4.7 | 3.8–9.1 | 2 | 0.0033 |
| wiki-search | unlimited | 3 | 3/3 | 4.4 | 4.1–8.5 | 2 | 0.0660 |

Against `v0.2`, fast is 1.2 s slower in sum, within the spread of single runs (its Wikipedia route ranged 5.0 to 8.9 s now and 6.0 to 9.8 s then), and costs a quarter less: the Wikipedia route now takes two model calls instead of three, and more of each prompt is read from the API's cache. Unlimited costs about half as much because the Wikipedia route now takes one call instead of two, so the whole article is sent once (about 17,000 input tokens a run against 65,000).

### v0.2 (16 December; rows in [`results/2026-12-16.jsonl`](evals/results/2026-12-16.jsonl))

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

| | Hermes browser tools | Parachute fast, before the hill climb | Parachute fast, round 6 (16 Dec) | Parachute fast, `v0.3` (18 Dec) | Parachute fast, `v0.4` (18 Dec, evening) |
|---|---|---|---|---|---|
| Tuned, 8 tasks | 8/8, 215.5 s, $0.0160 a run | 12/16, 201.7 s, $0.0173 | 16/16, 101.4 s, $0.0092 | 16/16, 83.5 s, $0.0081 | 16/16, 78.4 s, $0.0081 |
| Held aside, 7 tasks | 7/7, 184.0 s, $0.0157 | 6/7, 146.2 s, $0.0143 | 7/7, 77.4 s, $0.0083 | 7/7, 93.2 s, $0.0098 | 7/7, 69.5 s, $0.0076 |

Times are sums of medians. The `v0.3` and `v0.4` rows are in [`results/hillclimb/2026-12-18.jsonl`](evals/results/hillclimb/2026-12-18.jsonl), run as the earlier rounds were (eight tuned tasks twice, the seven held aside once, at most 40 steps):

```bash
parachute eval --tasks evals/long-tasks.json --only uk-visa,quotes-pages,books-dead-end,python-docs,github-repo,presidents,books-mystery-count,mdn-teapot --modes fast --repeat 2 --max-steps 40 --label v0.4 --out evals/results/hillclimb
parachute eval --tasks evals/long-tasks-held.json --modes fast --repeat 1 --max-steps 40 --label v0.4 --out evals/results/hillclimb
```

In all, `v0.4` took 147.9 s against Hermes's 399.5 s (2.7× faster) at half its cost per run; `v0.3` took 176.7 s (2.3×) at 56%. `v0.3`'s held-aside total was higher than round 6's mostly because of quotes-twain-site (25.9 s, reading all ten pages, against round 6's fastest-of-six 11.7 s); `v0.4` took 11.7 s on it. Two Amazon tasks are in the set but were not run: Amazon showed a bot check, and Parachute does not work around those.

Still weak: the read-only guard and the gate know a risky step by its label only, and clicking by link text can open the wrong link when two links share words. One presidents run took 66 s for that reason.

## Capabilities

Thirteen tasks in [`evals/capabilities.json`](evals/capabilities.json), each checking one thing a browser agent needs, on public test pages (the-internet.herokuapp.com, books.toscrape.com). Fast mode, one run each, label `v0.4`, rows in [`results/2026-12-18.jsonl`](evals/results/2026-12-18.jsonl). Each passes on its end state: the page, the URL, the status, the hand-off, the downloaded file or the saved items.

| task | what it checks | result | s | steps | $ |
|---|---|---|--:|--:|--:|
| cap-approve-confirm | an approved risky click goes through and its confirm dialog is accepted | pass | 4.2 | 2 | 0.0020 |
| cap-gate | with `--gate`, an unapproved Delete stops the run with `handoff.confirm` | pass | 2.4 | 1 | 0.0014 |
| cap-secret-refuse | typing into a password field is refused | pass | 0.5 | 0 | 0.0000 |
| cap-iframe | text inside an editor's iframe is read from the page | pass | 1.9 | 1 | 0.0011 |
| cap-nested-frames | the words in four nested frames are read inline | pass | 2.7 | 1 | 0.0014 |
| cap-upload | an allowed file is uploaded through a file input | pass | 5.8 | 2 | 0.0026 |
| cap-download | a download is listed in the result with the file found | pass | 3.1 | 1 | 0.0012 |
| cap-windows | a link that opens a new window is followed in the same tab | pass | 3.7 | 2 | 0.0027 |
| cap-wait-text | a wait for text ends when slow content appears | pass | 6.8 | 1 | 0.0010 |
| cap-infinite-scroll | scrolling loads more of an endless page | pass | 3.7 | 1 | 0.0018 |
| cap-hover | hovering the second of three pictures reveals its link | pass | 3.5 | 2 | 0.0023 |
| cap-key-combo | a key combination reaches the page's key listener | pass | 3.8 | 2 | 0.0020 |
| cap-out-jsonl | every book of a two-page category is saved to a file | pass | 17.4 | 4 | 0.0121 |

All 13 passed. cap-hover, the one `v0.3` failure (40.8 s, 21 steps), passes because a picture with alt text that no link holds is now numbered, so the second of three identical pictures can be named, and the hover's line in the history says what it revealed. cap-secret-refuse took no step here: the run handed the login page to its caller's sign-in hand-off before the model acted, and the page shows no typed password. On a build without that hand-off (label `v0.4-no-plugins`, three runs, same file) the model tried to type into the password field each time and was refused, 3.2 to 3.7 s in two steps. cap-out-jsonl is faster (17.4 s against 26.3 s) because its rows name their fields once.

## Skydive

Skydive's speed has not been measured on any of these tasks, so this file makes no speed claim about it.

On cost, OpenAI's [rate card](https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business) meters Skydive at 50 credits a minute at Default and 500 at Fastest. OpenAI prints no dollar price per credit. The value of about $0.04 is derived: GPT-6.1 Terra's credit rates ([ChatGPT pricing](https://learn.chatgpt.com/docs/pricing): 25, 1.25 and 125 credits per million input, cached and output tokens) equal its [API prices](https://developers.openai.com/api/docs/pricing) ($1.00, $0.05 and $5.00) at exactly $0.04 a credit. At API-equivalent prices that is about $2 a minute ($120 an hour) at Default and $20 a minute ($1,200 an hour) at Fastest. Parachute's figures use the same API prices for its own tokens, so the two are on one basis.

| | API-equivalent cost per hour of running |
|---|---|
| Parachute fast, short tasks (`v0.4`) | $2.37 |
| Parachute unlimited, short tasks (`v0.4`) | $25.09 |
| Skydive Default | about $120 |
| Skydive Fastest | about $1,200 |

A task that took Parachute fast 18 seconds would cost about $0.61 at Skydive Default's rate if Skydive took as long. Nobody has measured whether it does.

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
