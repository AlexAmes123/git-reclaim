# Architecture

`git-reclaim` runs as an offline pipeline over local Git objects. It keeps the database inside `<git-dir>/reclaim.sqlite` so indexing never dirties the working tree.

## Pipeline overview

```mermaid
flowchart LR
    A["git log --no-merges"] --> B["git diff-tree --root -M -z"]
    B --> C["git cat-file --batch"]
    C --> D["Tree-sitter AST extractor"]
    D --> E["Rename transfer and move suppression"]
    E --> F["SQLite + FTS5 transaction"]
    F --> G["CLI and local web UI"]
```

## Reading Git history without per-file subprocesses

Each commit diff runs `git diff-tree --root --no-commit-id -r --raw --no-abbrev -M -z <sha>`. Two flags matter most:

- `--root` ensures the repository's initial commit emits added files so `symbol_births` captures birth commits from day one.
- `-M -z` enables rename detection and emits NUL-delimited paths, preventing parsing bugs with spaces or quotes in filenames.

To read file contents, `BlobReader` keeps one persistent `git cat-file --batch` subprocess open for the entire index run instead of spawning `git show` for every file version. Blobs larger than 1 MB or containing NUL bytes are skipped. Parsed `(language, blob_sha)` symbol lists sit inside a bounded 2,048-entry LRU cache during indexing.

## Tracking renames and suppressing same-commit moves

A naive commit diff treats renamed files and refactored helpers as deletions. `git-reclaim` applies two defenses inside `src/git_reclaim/indexer.py`.

1. **File renames (`status == "R"`):** Symbols present in both the old and new file keep their existing `symbol_births` row. The row moves from `old_path` to `new_path` without writing to `deleted_symbols`.
2. **Same-commit moves and refactors:** Every extracted `Symbol` computes a SHA-256 `body_hash` over its whitespace-stripped, non-empty lines (`normalize_body_hash`). Before recording a removed symbol as deleted, the indexer checks whether any symbol added in the same commit shares the same `body_hash` or the same `(kind, name)` pair. Matching removals transfer their birth record to the destination symbol and are skipped.

## Incremental indexing and atomic rebuilds

Each commit's mutations (`symbol_births` updates, `deleted_symbols` inserts, and the `indexed_commits` marker) run inside a single SQLite transaction. If a run is interrupted mid-history, the next `git-reclaim index` skips already recorded commits and resumes cleanly.

The `deleted_symbols` table enforces `UNIQUE(deleted_sha, file_path, kind, qualified_name, start_line)` with `INSERT OR IGNORE`. Passing `--rebuild` writes to `<db>.tmp.<pid>` and replaces the target database with `os.replace` only after indexing finishes, keeping the old index usable if a rebuild fails.

## Safe FTS5 search

Raw user input crashes SQLite FTS5 `MATCH` when it contains punctuation such as `foo-bar`, `retry()`, or reserved keywords like `NOT`. `build_fts_query` splits input on whitespace, strips double quotes, wraps each token in quotes, and preserves trailing `*` for prefix matching. All user queries pass through this function before reaching SQLite.

## Known limitations

- **Non-merge commits only:** `git log --no-merges` skips merge commits to avoid attributing branch changes twice. Deletions introduced purely during a conflict resolution inside a merge commit are not indexed.
- **Static AST symbols only:** Symbols generated dynamically at runtime (such as Python `setattr` or JavaScript prototype patching) are not extracted.
- **Blob size cap:** Files larger than 1,048,576 bytes are skipped to bound memory use during indexing.
- **Cross-commit moves:** Moving a function across two separate commits records a deletion in the first commit and a new birth in the second commit.
