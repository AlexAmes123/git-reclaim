# git-reclaim

`git-reclaim` walks a Git repository's history with Tree-sitter, indexes every deleted function, method, class, and type into a local SQLite FTS5 database, and lets you search, inspect, and restore deleted code.

## Supported languages

- Python (`.py`)
- JavaScript (`.js`, `.mjs`, `.cjs`, `.jsx`)
- TypeScript (`.ts`, `.mts`, `.cts`) and TSX (`.tsx`)
- Go (`.go`)
- Rust (`.rs`)

## Install

Requires Python 3.9 or newer and `git`.

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
```

## Quick start

```bash
# Index the current repository (stores SQLite DB at .git/reclaim.sqlite)
git-reclaim index

# Search deleted symbols by name, body text, path, or commit message
git-reclaim search retry --lang python

# Inspect full source and commit provenance for symbol ID 1
git-reclaim show 1

# Print restored code to stdout with a provenance comment header
git-reclaim restore 1

# Append restored code directly to a file inside the repo
git-reclaim restore 1 --to src/helpers.py

# View index statistics
git-reclaim stats

# Launch the local read-only web UI
git-reclaim serve --port 8765
```

## Commands

| Command | Purpose |
| --- | --- |
| `index [repo] [--db PATH] [--max-commits N] [--rebuild]` | Walk non-merge commits incrementally and record deleted symbols. Pass `--rebuild` to build a fresh database atomically. |
| `search [query] [--lang LANG] [--kind KIND] [--author TEXT] [--path GLOB] [--limit N] [--json]` | Run BM25-ranked SQLite FTS5 search with metadata filters. |
| `show <id> [--json]` | Print the deleted symbol's signature, body, file span, deleting commit, and lifespan. |
| `restore <id> [--to FILE] [--raw] [--allow-outside]` | Print or append the deleted code. Refuses to write outside the repository root unless `--allow-outside` is passed. |
| `stats [--json]` | Report indexed commit count, deleted symbol count, and language/kind breakdowns. |
| `serve [--host 127.0.0.1] [--port 8765]` | Start a zero-dependency local web viewer for searching and copying deleted code. |

## How it works

1. `git_reader.py` streams commit metadata with `git log --no-merges`, parses `git diff-tree --root -r --raw --no-abbrev -M -z`, and reads historical file blobs through a persistent `git cat-file --batch` subprocess.
2. `ast_extract.py` parses each changed blob with Tree-sitter and extracts functions, methods, classes, and types along with a whitespace-normalized SHA-256 body hash.
3. `indexer.py` diffs old and new symbol sets per commit, transfers birth records across renamed files, suppresses same-commit moves or refactors, and commits each step in a single SQLite transaction so interrupted runs resume cleanly.
4. `store.py` stores deleted symbols in SQLite with an FTS5 virtual table and sanitizes raw queries before passing them to `MATCH`.

## Run tests

```bash
.venv/bin/python -m unittest discover -s tests -v
```

## License

MIT
