from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .git_reader import resolve_repo_root
from .indexer import index_repository
from .languages import spec_for_name
from .models import DeletedSymbol
from .store import ReclaimStore, default_db_path
from .web import create_server


def _format_ts(ts: Optional[int]) -> str:
    if ts is None:
        return "unknown"
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


def _resolve_repo_and_db(repo_arg: str, db_arg: Optional[str]) -> tuple[Path, Path]:
    repo_root = resolve_repo_root(Path(repo_arg))
    db_path = Path(db_arg).resolve() if db_arg else default_db_path(repo_root)
    return repo_root, db_path


def _symbol_to_dict(sym: DeletedSymbol) -> dict[str, object]:
    return dataclasses.asdict(sym)


def _provenance_header(sym: DeletedSymbol) -> str:
    spec = spec_for_name(sym.language)
    prefix = spec.comment_prefix if spec else "#"
    date_str = _format_ts(sym.deleted_at)
    return (
        f"{prefix} Restored by git-reclaim from {sym.deleted_sha[:10]} ({sym.file_path}, {date_str})\n"
        f"{prefix} Deleted by {sym.deleted_by}: {sym.commit_subject}\n"
    )


def _cmd_index(args: argparse.Namespace) -> int:
    repo_root, db_path = _resolve_repo_and_db(args.repo, args.db)
    stats = index_repository(
        repo_root,
        db_path,
        max_commits=args.max_commits,
        rebuild=args.rebuild,
    )
    print(
        f"Indexed {stats.commits_scanned} commits "
        f"(skipped {stats.commits_skipped}) in {stats.elapsed_seconds:.2f}s. "
        f"New deleted symbols: {stats.deleted_found}."
    )
    if stats.languages:
        breakdown = ", ".join(f"{k}={v}" for k, v in stats.languages.items())
        print(f"Total by language: {breakdown}")
    print(f"Database: {db_path}")
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    _repo_root, db_path = _resolve_repo_and_db(args.repo, args.db)
    with ReclaimStore(db_path) as store:
        results = store.search(
            args.query,
            lang=args.lang,
            kind=args.kind,
            author=args.author,
            path_glob=args.path,
            limit=args.limit,
        )
    if args.json:
        print(json.dumps([_symbol_to_dict(r) for r in results], indent=2))
        return 0
    if not results:
        print("No matching deleted symbols found.")
        return 0
    for r in results:
        life = f"{r.lifespan_commits}c" if r.lifespan_commits is not None else "?"
        print(
            f"[{r.id}] {r.language}/{r.kind} {r.qualified_name}  "
            f"{r.file_path}  deleted {_format_ts(r.deleted_at)} ({r.deleted_sha[:8]})  "
            f"life={life}  {r.commit_subject}"
        )
    return 0


def _cmd_show(args: argparse.Namespace) -> int:
    _repo_root, db_path = _resolve_repo_and_db(args.repo, args.db)
    with ReclaimStore(db_path) as store:
        sym = store.get_by_id(args.id)
    if sym is None:
        print(f"Deleted symbol {args.id} not found.", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(_symbol_to_dict(sym), indent=2))
        return 0
    life = f"{sym.lifespan_commits} commits" if sym.lifespan_commits is not None else "unknown"
    print(f"ID:         {sym.id}")
    print(f"Symbol:     {sym.qualified_name} ({sym.language} {sym.kind})")
    print(f"Signature:  {sym.signature}")
    print(f"File:       {sym.file_path}:{sym.start_line}-{sym.end_line}")
    print(f"Deleted:    {sym.deleted_sha} on {_format_ts(sym.deleted_at)} by {sym.deleted_by}")
    if sym.introduced_sha:
        print(f"Introduced: {sym.introduced_sha} on {_format_ts(sym.introduced_at)} (lifespan: {life})")
    print(f"Commit:     {sym.commit_message}")
    print("-" * 60)
    print(sym.body)
    return 0


def _cmd_restore(args: argparse.Namespace) -> int:
    repo_root, db_path = _resolve_repo_and_db(args.repo, args.db)
    with ReclaimStore(db_path) as store:
        sym = store.get_by_id(args.id)
    if sym is None:
        print(f"Deleted symbol {args.id} not found.", file=sys.stderr)
        return 1

    payload = sym.body if args.raw else f"{_provenance_header(sym)}{sym.body}"
    if not payload.endswith("\n"):
        payload += "\n"

    if not args.to:
        sys.stdout.write(payload)
        return 0

    target = Path(args.to)
    if not target.is_absolute():
        target = repo_root / target
    target = target.resolve()

    if not args.allow_outside:
        repo_resolved = repo_root.resolve()
        try:
            target.relative_to(repo_resolved)
        except ValueError:
            print(
                f"Refusing to write outside repository root ({repo_resolved}). "
                f"Pass --allow-outside to override.",
                file=sys.stderr,
            )
            return 1

    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.stat().st_size > 0:
        with target.open("a", encoding="utf-8") as fh:
            fh.write("\n" + payload)
    else:
        target.write_text(payload, encoding="utf-8")

    print(f"Restored {sym.qualified_name} (id={sym.id}) to {target}")
    return 0


def _cmd_stats(args: argparse.Namespace) -> int:
    _repo_root, db_path = _resolve_repo_and_db(args.repo, args.db)
    with ReclaimStore(db_path) as store:
        data = store.stats()
    if args.json:
        print(json.dumps(data, indent=2))
        return 0
    print(f"Database:        {data['db_path']}")
    print(f"Commits indexed: {data['commits_indexed']}")
    print(f"Deleted symbols: {data['deleted_symbols']}")
    langs = data["languages"]
    if isinstance(langs, dict) and langs:
        print("Languages:       " + ", ".join(f"{k}={v}" for k, v in langs.items()))
    kinds = data["kinds"]
    if isinstance(kinds, dict) and kinds:
        print("Kinds:           " + ", ".join(f"{k}={v}" for k, v in kinds.items()))
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    repo_root, db_path = _resolve_repo_and_db(args.repo, args.db)
    with ReclaimStore(db_path) as store:
        server = create_server(store, repo_root.name, args.host, args.port)
        actual_host, actual_port = server.server_address[:2]
        print(f"git-reclaim serving {repo_root.name} at http://{actual_host}:{actual_port}")
        print("Press Ctrl+C to stop.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="git-reclaim",
        description="Index and search deleted functions, methods, classes, and types across Git history.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_index = sub.add_parser("index", help="Index deleted symbols from Git history")
    p_index.add_argument("repo", nargs="?", default=".", help="Path to Git repository (default: .)")
    p_index.add_argument("--db", help="Custom SQLite index path")
    p_index.add_argument("--max-commits", type=int, help="Only scan the most recent N non-merge commits")
    p_index.add_argument("--rebuild", action="store_true", help="Rebuild the index atomically from scratch")
    p_index.set_defaults(func=_cmd_index)

    p_search = sub.add_parser("search", help="Search deleted symbols with SQLite FTS5")
    p_search.add_argument("query", nargs="?", default="", help="Full-text search query")
    p_search.add_argument("--repo", default=".", help="Path to Git repository (default: .)")
    p_search.add_argument("--db", help="Custom SQLite index path")
    p_search.add_argument(
        "--lang",
        help="Filter by language (python, javascript, typescript, tsx, go, rust, csharp; aliases: c#, cs)",
    )
    p_search.add_argument("--kind", help="Filter by kind (function, method, class, type)")
    p_search.add_argument("--author", help="Filter by deleting author substring")
    p_search.add_argument("--path", help="Filter by file path GLOB pattern")
    p_search.add_argument("--limit", type=int, default=20, help="Maximum results (default: 20)")
    p_search.add_argument("--json", action="store_true", help="Output JSON")
    p_search.set_defaults(func=_cmd_search)

    p_show = sub.add_parser("show", help="Show full source and commit provenance of a deleted symbol")
    p_show.add_argument("id", type=int, help="Deleted symbol ID")
    p_show.add_argument("--repo", default=".", help="Path to Git repository (default: .)")
    p_show.add_argument("--db", help="Custom SQLite index path")
    p_show.add_argument("--json", action="store_true", help="Output JSON")
    p_show.set_defaults(func=_cmd_show)

    p_restore = sub.add_parser("restore", help="Print or append a deleted symbol back into a file")
    p_restore.add_argument("id", type=int, help="Deleted symbol ID")
    p_restore.add_argument("--repo", default=".", help="Path to Git repository (default: .)")
    p_restore.add_argument("--db", help="Custom SQLite index path")
    p_restore.add_argument("--to", help="Append restored code to this file path")
    p_restore.add_argument("--raw", action="store_true", help="Omit provenance comment header")
    p_restore.add_argument("--allow-outside", action="store_true", help="Allow --to path outside repo root")
    p_restore.set_defaults(func=_cmd_restore)

    p_stats = sub.add_parser("stats", help="Show index statistics")
    p_stats.add_argument("--repo", default=".", help="Path to Git repository (default: .)")
    p_stats.add_argument("--db", help="Custom SQLite index path")
    p_stats.add_argument("--json", action="store_true", help="Output JSON")
    p_stats.set_defaults(func=_cmd_stats)

    p_serve = sub.add_parser("serve", help="Start the local read-only web UI")
    p_serve.add_argument("--repo", default=".", help="Path to Git repository (default: .)")
    p_serve.add_argument("--db", help="Custom SQLite index path")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    p_serve.set_defaults(func=_cmd_serve)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
