# CLI and API reference

This document covers every subcommand, flag, exit code, SQLite table, and HTTP endpoint exposed by `git-reclaim`.

## Commands

All commands accept `--db PATH` to override the default database location. When `--db` is omitted, `git-reclaim` stores the database at `<git-dir>/reclaim.sqlite` (typically `.git/reclaim.sqlite`).

### `git-reclaim index`

Walk non-merge commits incrementally and record deleted symbols.

```text
git-reclaim index [repo] [--db PATH] [--max-commits N] [--rebuild]
```

| Argument or flag | Default | Description |
| --- | --- | --- |
| `repo` | `.` | Path inside the target Git repository. |
| `--db PATH` | `<git-dir>/reclaim.sqlite` | Custom SQLite database path. |
| `--max-commits N` | all commits | Scan only the most recent `N` non-merge commits. |
| `--rebuild` | `false` | Build a fresh database at `<db>.tmp.<pid>` and atomically replace the target database with `os.replace`. |

### `git-reclaim search`

Search deleted symbols with SQLite FTS5 BM25 ranking. When `query` is empty, results are ordered by `deleted_at DESC, id DESC`.

```text
git-reclaim search [query] [--repo PATH] [--db PATH] [--lang LANG] [--kind KIND] [--author TEXT] [--path GLOB] [--limit N] [--json]
```

| Argument or flag | Default | Description |
| --- | --- | --- |
| `query` | `""` | Full-text query sanitized into quoted FTS5 terms. Supports trailing `*` prefix matching. |
| `--repo PATH` | `.` | Path inside the target Git repository. |
| `--db PATH` | `<git-dir>/reclaim.sqlite` | Custom SQLite database path. |
| `--lang LANG` | none | Exact language filter (`python`, `javascript`, `typescript`, `tsx`, `go`, `rust`, `csharp`; aliases `c#`, `cs`). |
| `--kind KIND` | none | Exact symbol kind filter (`function`, `method`, `class`, `type`). |
| `--author TEXT` | none | Case-insensitive substring match against `deleted_by`. |
| `--path GLOB` | none | SQLite `GLOB` pattern match against `file_path`. Supports `*` and `?`. |
| `--limit N` | `20` | Maximum number of rows returned. |
| `--json` | `false` | Print results as a JSON array. |

### `git-reclaim show`

Display full metadata and source body for one deleted symbol.

```text
git-reclaim show <id> [--repo PATH] [--db PATH] [--json]
```

| Argument or flag | Default | Description |
| --- | --- | --- |
| `id` | required | Numeric symbol ID from `search`. |
| `--repo PATH` | `.` | Path inside the target Git repository. |
| `--db PATH` | `<git-dir>/reclaim.sqlite` | Custom SQLite database path. |
| `--json` | `false` | Print the symbol record as a JSON object. |

### `git-reclaim restore`

Print a deleted symbol to standard output or append it to a file.

```text
git-reclaim restore <id> [--repo PATH] [--db PATH] [--to FILE] [--raw] [--allow-outside]
```

| Argument or flag | Default | Description |
| --- | --- | --- |
| `id` | required | Numeric symbol ID from `search`. |
| `--repo PATH` | `.` | Path inside the target Git repository. |
| `--db PATH` | `<git-dir>/reclaim.sqlite` | Custom SQLite database path. |
| `--to FILE` | stdout | Append the code to `FILE`. Creates missing parent directories and never truncates an existing file. |
| `--raw` | `false` | Omit the two-line provenance comment header. |
| `--allow-outside` | `false` | Allow `--to` paths that resolve outside the repository root. |

### `git-reclaim stats`

Print index counts grouped by language and symbol kind.

```text
git-reclaim stats [--repo PATH] [--db PATH] [--json]
```

### `git-reclaim serve`

Start a local read-only HTTP server and web interface.

```text
git-reclaim serve [--repo PATH] [--db PATH] [--host 127.0.0.1] [--port 8765]
```

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Command succeeded. |
| `1` | Invalid repository path, missing symbol ID, or refused `--to` path outside the repository root. |
| `2` | Invalid CLI arguments reported by `argparse`. |

## SQLite schema

The index enables WAL mode (`PRAGMA journal_mode=WAL`) and foreign keys.

| Table | Purpose |
| --- | --- |
| `meta` | Key-value metadata table reserved for index settings. |
| `indexed_commits` | Tracks each processed commit (`sha`, `seq`, `authored_at`) so re-runs skip completed work. |
| `symbol_births` | Stores the first seen commit for each live `(file_path, kind, qualified_name)` tuple. |
| `deleted_symbols` | Stores deleted symbol source, line range, SHA, author, commit message, birth SHA, and `lifespan_commits`. |
| `deleted_symbols_fts` | External-content SQLite FTS5 table indexed on `name`, `qualified_name`, `signature`, `body`, `file_path`, `commit_subject`, and `commit_message`. Kept in sync by `AFTER INSERT`, `AFTER DELETE`, and `AFTER UPDATE` triggers. |

### BM25 column weights

`ReclaimStore.search` ranks matches with these column weights:

| Column | Weight |
| --- | --- |
| `name` | `10.0` |
| `qualified_name` | `8.0` |
| `signature` | `4.0` |
| `file_path` | `3.0` |
| `commit_subject` | `2.0` |
| `commit_message` | `1.5` |
| `body` | `1.0` |

## HTTP API

The server in `src/git_reclaim/web.py` exposes four `GET` routes.

### `GET /`

Serves the self-contained HTML, CSS, and JavaScript viewer. All dynamic strings render through DOM `.textContent`.

### `GET /api/stats`

Returns index statistics plus the repository directory name.

```json
{
  "db_path": "/path/to/repo/.git/reclaim.sqlite",
  "commits_indexed": 6,
  "deleted_symbols": 2,
  "languages": {
    "python": 1,
    "javascript": 1
  },
  "kinds": {
    "function": 2
  },
  "repo": "reclaim-demo"
}
```

### `GET /api/search`

Accepts query parameters `q`, `lang`, `kind`, `author`, `path`, and `limit` (clamped between `1` and `500`, default `50`). Returns a JSON array of `DeletedSymbol` objects matching the schema shown in [docs/walkthrough.md](walkthrough.md).

### `GET /api/symbol/<id>`

Returns one `DeletedSymbol` JSON object. Returns HTTP `400` for non-integer IDs and HTTP `404` when the symbol does not exist.
