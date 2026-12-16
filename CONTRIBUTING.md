# Contributing

Pull requests are welcome. These rules apply to people and coding agents alike.

## Set up

```bash
git clone https://github.com/andrewmlu/parachute.git
cd parachute
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,replay]"
ruff check . && pytest -q
```

The tests need no browser, network or API key. To run a real task or the evals you need a Chrome started with `--remote-debugging-port=9222` and a decision API (see the README).

## How the code is laid out

The core is one loop in `src/parachute/agent.py`. It reads the page, streams one decision, and runs each action as it arrives. Keep it small.

- A new decision API is an entry in `models.APIS`. Add a wire format only if the API speaks neither Responses nor Chat Completions.
- A new mode is an entry in `modes.json`.
- Tests use nothing live, meaning no browser, no network and no real clock. `tests/test_runner.py` tests the loop with a stand-in tab and a scripted model.
- Parachute reads credentials and never writes or refreshes them.
- The repo holds nothing personal, such as tokens, cookies, auth files, captures, browsing data or machine-specific paths.

## Speed and cost claims

Every speed or cost figure comes from `parachute eval` rows committed under `evals/results/`. A change to the loop, the page read, the waits or the prompts needs a new eval run. Update the tables in `README.md`, `BENCHMARKS.md` and `llms.txt` from `parachute report`, and label anything not measured as an estimate.

## Commits

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/).

```
<type>: <imperative summary, under about 72 characters>

<optional body saying what changed and why, wrapped at 72 characters>
```

The type is one of `feat` (a new capability), `fix` (a bug fix), `docs`, `test`, `ci`, `refactor`, `perf` or `chore`. Write the summary in the imperative ("add", not "added"), in lower case, with no full stop. A coding agent that writes a commit adds a `Co-Authored-By:` trailer naming its model.

Add a line under "Unreleased" in `CHANGELOG.md` for any change a user would notice.

## Pull requests

Run `ruff check .` and `pytest -q` before you open a pull request. CI runs both on Python 3.11, 3.12 and 3.13. Keep each pull request to one change, and fill in the template.
