# git-reclaim

[![CI](https://github.com/AlexAmes123/git-reclaim/actions/workflows/ci.yml/badge.svg)](https://github.com/AlexAmes123/git-reclaim/actions/workflows/ci.yml)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)
![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)

`git-reclaim` walks a Git repository's history with Tree-sitter and indexes every deleted function, method, class, and type into a local SQLite FTS5 database. You can search deleted code by name, body text, file path, author, or commit message, inspect its lifespan, and restore it back into the working tree.

## Why use git-reclaim

Standard Git search tools match raw text strings or scan only the current checkout. `git-reclaim` tracks AST symbols across commits, renames, and moves.

| Capability | `git log -S` | `ast-grep` | `git-reclaim` |
| --- | --- | --- | --- |
| Searches deleted code across history | Raw text only | Current checkout only | AST symbol index in SQLite FTS5 |
| Extracts full function or class body | No | Yes | Yes |
| Tracks renames and same-commit moves | Manual | Not applicable | Automatic via normalized body hash |
| Records commit lifespan | Manual | Not applicable | Stored per symbol (`lifespan_commits`) |
| Restores code with provenance header | Manual | No | Built in (`restore` and `restore --to`) |
| Local read-only web UI | No | No | Built in (`serve`) |

## Install

You need Python 3.9 or newer and `git`.

Install directly from GitHub:

```bash
python3 -m venv .venv
.venv/bin/pip install git+https://github.com/AlexAmes123/git-reclaim.git
```

Or clone and install locally for development:

```bash
git clone https://github.com/AlexAmes123/git-reclaim.git
cd git-reclaim
python3 -m venv .venv
.venv/bin/pip install --upgrade pip "setuptools<76" wheel
.venv/bin/pip install --no-build-isolation -e .
```

## Quick demo

These outputs come from indexing a 6-commit sample repository that renames a file, moves a helper across files, deletes one function, and deletes one file. Follow the full commands in [docs/walkthrough.md](docs/walkthrough.md).

```text
$ git-reclaim index
Indexed 6 commits (skipped 0) in 0.22s. New deleted symbols: 2.
Total by language: python=1, javascript=1
Database: /private/path/to/demo/.git/reclaim.sqlite

$ git-reclaim search retry --lang python
[1] python/function retry_charge  billing.py  deleted 2026-01-22 (01bc0f72)  life=4c  Remove retry_charge after switching to SDK

$ git-reclaim show 1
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

$ git-reclaim restore 1
# Restored by git-reclaim from 01bc0f7209 (billing.py, 2026-01-22)
# Deleted by Alex Ames: Remove retry_charge after switching to SDK
def retry_charge(card_id, attempts=3):
    for attempt in range(attempts):
        if attempt == attempts - 1:
            return False
    return True
```

Re-running `git-reclaim index` skips commits already recorded in `.git/reclaim.sqlite`:

```text
$ git-reclaim index
Indexed 0 commits (skipped 6) in 0.04s. New deleted symbols: 0.
Total by language: python=1, javascript=1
Database: /private/path/to/demo/.git/reclaim.sqlite
```

Start the local web viewer to browse and copy deleted symbols in a browser:

```bash
git-reclaim serve --port 8765
```

## Supported languages

| Language | Extensions | Extracted AST nodes | Comment prefix |
| --- | --- | --- | --- |
| Python | `.py` | `function_definition`, `class_definition`, `decorated_definition` | `#` |
| JavaScript | `.js`, `.mjs`, `.cjs`, `.jsx` | `function_declaration`, `class_declaration`, `method_definition`, arrow and function expressions in `variable_declarator` | `//` |
| TypeScript | `.ts`, `.mts`, `.cts` | Same as JavaScript, plus `interface_declaration` and `type_alias_declaration` | `//` |
| TSX | `.tsx` | Same as TypeScript | `//` |
| Go | `.go` | `function_declaration`, `method_declaration`, `type_spec` | `//` |
| Rust | `.rs` | `function_item`, `function_signature_item`, `impl_item` methods, `struct_item`, `enum_item`, `trait_item` | `//` |
| C# | `.cs` | `class_declaration`, `struct_declaration`, `record_declaration`, `interface_declaration`, `enum_declaration`, `delegate_declaration`, `method_declaration`, `constructor_declaration`, top-level `local_function_statement` | `//` |

## Documentation

- [Walkthrough tutorial](docs/walkthrough.md) builds a demo repository and exercises every command step by step.
- [CLI and API reference](docs/cli-reference.md) lists all subcommands, flags, SQLite tables, and HTTP routes.
- [Architecture explanation](docs/architecture.md) covers commit diffing, move suppression, incremental indexing, and known limits.
- [Adding a language guide](docs/adding-a-language.md) shows how to register a new Tree-sitter grammar.
- [Contributing](CONTRIBUTING.md) explains local setup and code conventions.
- [Changelog](CHANGELOG.md) tracks release history.

## License

MIT. See [LICENSE](LICENSE).
