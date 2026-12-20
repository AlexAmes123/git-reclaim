# Changelog

All notable changes to this project appear in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-20

### Added

- Tree-sitter symbol extraction for Python, JavaScript, TypeScript, TSX, Go, and Rust.
- Extraction support for functions, methods, classes, structs, enums, traits, interfaces, type aliases, Python decorated definitions, and Rust trait method signatures.
- Git history reader using `git log --no-merges`, `git diff-tree --root -r --raw --no-abbrev -M -z`, and a persistent `git cat-file --batch` subprocess.
- SQLite FTS5 index with BM25 ranking, query sanitization, commit lifespan tracking, and atomic `--rebuild`.
- Rename transfer and same-commit move suppression using whitespace-normalized SHA-256 body hashes.
- CLI subcommands for `index`, `search`, `show`, `restore`, `stats`, and `serve`.
- Local read-only web UI powered by Python stdlib `ThreadingHTTPServer` and DOM `.textContent` rendering.
- Unit and end-to-end test suite built on Python stdlib `unittest`.
