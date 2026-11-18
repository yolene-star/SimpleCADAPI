# Project 3 Environment Implementation Plan

> **For agentic workers:** Use executing-plans to execute this plan inline. No parallel delegation is needed.

**Goal:** Establish a reproducible, independent team development environment for the CAD Agent coursework.

**Architecture:** A Python src-layout package with SCA, uv-locked dependencies, offline geometry smoke tests, and GitHub collaboration templates. Course agent features remain team work items.

**Tech Stack:** Python 3.12, uv, SimpleCADAPI with editor, Ruff, pytest, GitHub Actions.

**Spec:** docs/environment-design.md (approved by user on 2026-11-18).

## Global Constraints

- Independent root: `E:\Study\2026zju-computer-graphics\cad-agent-project3`.
- No modifications to previous assignments or their Git configuration.
- Python 3.12; commit the lockfile; exclude credentials and generated runtime results.
- No execution of LLM-generated programs during setup; no paid API calls.
- GitHub repository must be private; invitations require actual member usernames.

## Task 1: Reproducible local environment

Files: `pyproject.toml`, `.python-version`, `.gitignore`, `.gitattributes`, `.editorconfig`, `.env.example`, `src/cad_agent/__init__.py`, `uv.lock`.

- [x] Initialize an independent repository on `chore/bootstrap`.
- [x] Configure Python 3.12 and SCA editor, pytest and Ruff dependencies; install with `uv sync --python 3.12`.
- [x] Inspect installed SCA signatures before writing the geometry smoke test. Do not assume API names from other CAD libraries.
- [x] Add a real geometry test under `tests/test_sca_environment.py`: create a known-size box, assert validity and measured volume/bounds, export STEP, reload and measure. Run `uv run pytest -q`.
- [x] Run `uv run ruff check .` and `uv run ruff format --check .`.

## Task 2: Team handoff and CI

Files: `README.md`, `CONTRIBUTING.md`, `docs/team.md`, `docs/acceptance.md`, `docs/verification.md`, directory-specific READMEs, `.github/workflows/ci.yml`, Issue and PR templates, `.vscode/*`.

- [x] Document clone/setup/check/editor commands, credentials, and distinction between scaffold and implemented course features.
- [x] Add three benchmark specifications with clarification, modification, repair and dimensional acceptance requirements. No fabricated results.
- [x] Define work packages, interface decisions and merge/review practice without inventing member assignments.
- [x] Configure Linux and Windows CI with `uv sync --locked`, Ruff and pytest; no model credentials required.
- [x] Verify all tracked file candidates, whitespace, ignores and package build.

## Task 3: Private GitHub repository

- [x] Obtain a usable GitHub CLI and inspect existing authentication without printing credentials.
- [x] Commit verified setup, create `main`, create private `cad-agent-project3`, push and verify remote visibility.
- [x] Check CI; fix any bootstrap-specific failures and recheck.
- [x] Apply supported repository collaboration settings. Record any plan limitation on enforcing protection.
- [x] Record repository URL and invitation status. Do not send invitations until member usernames are supplied.

## Validation commands

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
uv build
git diff --check
```

Local verification covers Windows only; Linux validation is reported only after a successful hosted CI run.
