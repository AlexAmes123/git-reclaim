# Contributing to git-reclaim

Thanks for taking time to improve `git-reclaim`.

## Set up a local environment

You need Python 3.9 or newer and `git`.

1. Clone the repository.
	```bash
	git clone https://github.com/AlexAmes123/git-reclaim.git
	cd git-reclaim
	```
2. Create a virtual environment and install the package in editable mode.
	```bash
	python3 -m venv .venv
	.venv/bin/pip install --upgrade pip "setuptools<76" wheel
	.venv/bin/pip install --no-build-isolation -e .
	```
3. Run the test suite.
	```bash
	.venv/bin/python -m unittest discover -s tests -v
	```

## Follow repository conventions

- Add `from __future__ import annotations` at the top of every Python file so Python 3.9 stays supported.
- Do not use `match`/`case` (Python 3.10+) or `datetime.UTC` (Python 3.11+). Use `datetime.timezone.utc`.
- Keep parsing, diffing, and query sanitization in pure functions inside `ast_extract.py`, `indexer.py`, and `store.py`.
- Keep the test suite on stdlib `unittest` with zero extra dev dependencies.
- In `src/git_reclaim/web.py`, render all dynamic data with DOM `.textContent`. Never interpolate indexed code or commit messages into `innerHTML`.
- Wrap new SQLite write paths in a transaction so interrupted runs leave the index consistent.

## Add a language

See [docs/adding-a-language.md](docs/adding-a-language.md) for the step-by-step guide to adding a new Tree-sitter grammar.

## Pull request checklist

- Run `.venv/bin/python -m unittest discover -s tests -v` and confirm all tests pass without warnings.
- Add or update tests for every behavior change.
- Update documentation under `docs/` or `README.md` when CLI flags or API routes change.
- Keep commits focused and descriptive.
