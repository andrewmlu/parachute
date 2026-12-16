# Changelog

This file lists the changes a user would notice. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## Unreleased

### Added

- The `parachute` CLI with `run`, `eval`, `report`, `replay` and `modes`.
- Four throughput modes: basic, standard, fast and unlimited.
- Decision APIs for a ChatGPT sign-in through Codex, the OpenAI API, OpenRouter and any Chat Completions server.
- Captures of every page read, frame, action and decision, and a 1x replay renderer with a drawn cursor.
- Four eval tasks, a Hermes Agent baseline and 60 recorded runs, with tables in `BENCHMARKS.md`.
- A Hermes Agent skill in `integrations/hermes/`.

### Fixed

- Clicks no longer get lost when a screenshot or a page load lands at the same moment.
