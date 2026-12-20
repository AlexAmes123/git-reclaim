# Walkthrough tutorial

In this tutorial, you build a small multi-language Git repository with a rename, a cross-file move, a deleted function, and a deleted file. You then index it with `git-reclaim`, search the archive, inspect provenance, restore the deleted function, and query the index as JSON.

## Prerequisites

- `git` installed on your `PATH`.
- `git-reclaim` installed in a virtual environment or on your `PATH`.

## 1. Create a sample repository

Create a new directory and initialize a Git repository.

```bash
mkdir reclaim-demo
cd reclaim-demo
git init -b main
git config user.name "Alex Ames"
git config user.email "alex@example.com"
```

Add `payment.py` with two functions and commit it as the root commit.

```bash
cat <<'EOF' > payment.py
def retry_charge(card_id, attempts=3):
    for attempt in range(attempts):
        if attempt == attempts - 1:
            return False
    return True

def format_cents(cents):
    return f"${cents / 100:.2f}"
EOF
git add payment.py
GIT_AUTHOR_DATE="2026-01-10T12:00:00Z" GIT_COMMITTER_DATE="2026-01-10T12:00:00Z" git commit -m "Add payment helpers"
```

Add a JavaScript file and commit it.

```bash
cat <<'EOF' > legacy_auth.js
export function parseLegacyToken(raw) {
  return raw.trim().split(":");
}
EOF
git add legacy_auth.js
GIT_AUTHOR_DATE="2026-01-12T12:00:00Z" GIT_COMMITTER_DATE="2026-01-12T12:00:00Z" git commit -m "Add legacy token parser"
```

## 2. Rename, move, and delete symbols

Rename `payment.py` to `billing.py`. `git-reclaim` transfers birth metadata across the rename instead of recording false deletions.

```bash
git mv payment.py billing.py
GIT_AUTHOR_DATE="2026-01-15T12:00:00Z" GIT_COMMITTER_DATE="2026-01-15T12:00:00Z" git commit -m "Rename payment.py to billing.py"
```

Move `format_cents` from `billing.py` into `money.py` in the same commit. `git-reclaim` suppresses this move because the normalized body hash matches an added symbol in the same commit.

```bash
cat <<'EOF' > billing.py
def retry_charge(card_id, attempts=3):
    for attempt in range(attempts):
        if attempt == attempts - 1:
            return False
    return True
EOF
cat <<'EOF' > money.py
def format_cents(cents):
    return f"${cents / 100:.2f}"
EOF
git add billing.py money.py
GIT_AUTHOR_DATE="2026-01-18T12:00:00Z" GIT_COMMITTER_DATE="2026-01-18T12:00:00Z" git commit -m "Move format_cents to money.py"
```

Delete `retry_charge` from `billing.py`.

```bash
cat <<'EOF' > billing.py
def charge(card_id):
    return True
EOF
git add billing.py
GIT_AUTHOR_DATE="2026-01-22T12:00:00Z" GIT_COMMITTER_DATE="2026-01-22T12:00:00Z" git commit -m "Remove retry_charge after switching to SDK"
```

Delete the entire `legacy_auth.js` file.

```bash
git rm legacy_auth.js
GIT_AUTHOR_DATE="2026-01-25T12:00:00Z" GIT_COMMITTER_DATE="2026-01-25T12:00:00Z" git commit -m "Drop legacy_auth.js"
```

## 3. Index the repository

Run `git-reclaim index` inside `reclaim-demo`.

```bash
git-reclaim index
```

You see 6 scanned commits and exactly 2 deleted symbols. Neither the rename nor the cross-file move produced a false deletion.

```text
Indexed 6 commits (skipped 0) in 0.22s. New deleted symbols: 2.
Total by language: python=1, javascript=1
Database: /private/path/to/demo/.git/reclaim.sqlite
```

Run `git-reclaim index` a second time to verify incremental indexing.

```bash
git-reclaim index
```

You see 0 scanned commits and 6 skipped commits.

```text
Indexed 0 commits (skipped 6) in 0.04s. New deleted symbols: 0.
Total by language: python=1, javascript=1
Database: /private/path/to/demo/.git/reclaim.sqlite
```

Check the summary counts with `stats`.

```bash
git-reclaim stats
```

```text
Database:        /private/path/to/demo/.git/reclaim.sqlite
Commits indexed: 6
Deleted symbols: 2
Languages:       python=1, javascript=1
Kinds:           function=2
```

## 4. Search deleted symbols

List all deleted symbols newest first by omitting the query.

```bash
git-reclaim search
```

```text
[2] javascript/function parseLegacyToken  legacy_auth.js  deleted 2026-01-25 (a84d0136)  life=4c  Drop legacy_auth.js
[1] python/function retry_charge  billing.py  deleted 2026-01-22 (01bc0f72)  life=4c  Remove retry_charge after switching to SDK
```

Filter by search text and language.

```bash
git-reclaim search retry --lang python
```

```text
[1] python/function retry_charge  billing.py  deleted 2026-01-22 (01bc0f72)  life=4c  Remove retry_charge after switching to SDK
```

Request JSON output for scripts or tooling.

```bash
git-reclaim search parseLegacyToken --json
```

```json
[
  {
    "id": 2,
    "language": "javascript",
    "kind": "function",
    "name": "parseLegacyToken",
    "qualified_name": "parseLegacyToken",
    "signature": "function parseLegacyToken(raw) {",
    "body": "function parseLegacyToken(raw) {\n  return raw.trim().split(\":\");\n}",
    "body_hash": "88e856e5f076948c0fb6e75a0a92560e7e5c6cd0b18fdc0ef035d6c4e8dfe8a2",
    "file_path": "legacy_auth.js",
    "start_line": 1,
    "end_line": 3,
    "deleted_sha": "a84d0136d933322e0fb615c398b01d10db29651e",
    "deleted_at": 1769342400,
    "deleted_by": "Alex Ames",
    "commit_subject": "Drop legacy_auth.js",
    "commit_message": "Drop legacy_auth.js",
    "introduced_sha": "ea1c2a49a587a26962ab6b7df211807aa29d0af0",
    "introduced_at": 1768219200,
    "lifespan_commits": 4
  }
]
```

## 5. Inspect provenance and restore code

Inspect the full source and commit history of symbol `1`.

```bash
git-reclaim show 1
```

You see both the deleting commit and the introducing commit, plus the lifespan across commits.

```text
ID:         1
Symbol:     retry_charge (python function)
Signature:  def retry_charge(card_id, attempts=3):
File:       billing.py:1-5
Deleted:    01bc0f7209e306f7be2ca1dea65950bba796d823 on 2026-01-22 by Alex Ames
Introduced: 2add92aa2dc4beca5df76c8d55ba1185994d23ac on 2026-01-10 (lifespan: 4 commits)
Commit:     Remove retry_charge after switching to SDK
------------------------------------------------------------
def retry_charge(card_id, attempts=3):
    for attempt in range(attempts):
        if attempt == attempts - 1:
            return False
    return True
```

Print the restored code to standard output with a provenance comment header.

```bash
git-reclaim restore 1
```

```text
# Restored by git-reclaim from 01bc0f7209 (billing.py, 2026-01-22)
# Deleted by Alex Ames: Remove retry_charge after switching to SDK
def retry_charge(card_id, attempts=3):
    for attempt in range(attempts):
        if attempt == attempts - 1:
            return False
    return True
```

Append the restored code directly to `billing.py`.

```bash
git-reclaim restore 1 --to billing.py
```

```text
Restored retry_charge (id=1) to /private/path/to/demo/billing.py
```

Inspect `billing.py` to confirm the existing `charge` function stayed intact and `retry_charge` was appended below a blank line.

```python
def charge(card_id):
    return True

# Restored by git-reclaim from 01bc0f7209 (billing.py, 2026-01-22)
# Deleted by Alex Ames: Remove retry_charge after switching to SDK
def retry_charge(card_id, attempts=3):
    for attempt in range(attempts):
        if attempt == attempts - 1:
            return False
    return True
```

## 6. Browse in the local web UI

Start the local read-only server.

```bash
git-reclaim serve --port 8765
```

Open `http://127.0.0.1:8765` in your browser. Press `/` to focus the search box, filter by language or kind, and use **Copy code** or **Copy restore CLI**.

## Next steps

- Read [CLI and API reference](cli-reference.md) for every flag, table, and HTTP route.
- Read [Architecture explanation](architecture.md) to learn how `git-reclaim` avoids false deletions.
