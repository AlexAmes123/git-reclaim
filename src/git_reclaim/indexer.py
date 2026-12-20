from __future__ import annotations

import os
import time
from collections import OrderedDict
from pathlib import Path
from typing import Optional

from .ast_extract import extract_symbols
from .git_reader import BlobReader, count_commits, iter_commits
from .languages import LanguageSpec, spec_for_path
from .models import IndexStats, Symbol
from .store import ReclaimStore, atomic_replace_db, temp_db_path

_MAX_CACHE_ENTRIES = 2048


class _SymbolCache:
    def __init__(self, max_size: int = _MAX_CACHE_ENTRIES) -> None:
        self._max_size = max_size
        self._data: OrderedDict[tuple[str, str], list[Symbol]] = OrderedDict()

    def get_or_extract(
        self,
        blob_reader: BlobReader,
        blob_sha: Optional[str],
        spec: LanguageSpec,
    ) -> list[Symbol]:
        if not blob_sha:
            return []
        key = (spec.name, blob_sha)
        cached = self._data.get(key)
        if cached is not None:
            self._data.move_to_end(key)
            return cached
        raw = blob_reader.read_blob(blob_sha)
        if raw is None:
            return []
        syms = extract_symbols(raw, spec)
        self._data[key] = syms
        if len(self._data) > self._max_size:
            self._data.popitem(last=False)
        return syms


def diff_file_symbols(
    old_syms: list[Symbol],
    new_syms: list[Symbol],
) -> tuple[list[Symbol], list[Symbol], list[Symbol]]:
    """Return (added, removed, surviving) comparing old_syms and new_syms by (kind, qualified_name)."""
    old_map: dict[tuple[str, str], Symbol] = {(s.kind, s.qualified_name): s for s in old_syms}
    new_map: dict[tuple[str, str], Symbol] = {(s.kind, s.qualified_name): s for s in new_syms}

    added = [s for k, s in new_map.items() if k not in old_map]
    removed = [s for k, s in old_map.items() if k not in new_map]
    surviving = [s for k, s in new_map.items() if k in old_map]
    return added, removed, surviving


def _index_into_store(
    repo_root: Path,
    store: ReclaimStore,
    max_commits: Optional[int] = None,
) -> IndexStats:
    start = time.monotonic()
    all_shas = count_commits(repo_root, max_commits=max_commits)
    indexed_shas = store.get_indexed_shas()
    skipped = sum(1 for sha in all_shas if sha in indexed_shas)
    commits = iter_commits(repo_root, max_commits=max_commits, skip_shas=indexed_shas)

    cache = _SymbolCache()
    seq = store.max_commit_seq()
    deleted_found = 0

    with BlobReader(repo_root) as blob_reader:
        for commit in commits:
            seq += 1
            added_entries: list[tuple[str, str, Symbol]] = []
            removed_entries: list[tuple[str, str, Symbol]] = []
            rename_transfers: list[tuple[str, str, Symbol]] = []

            for change in commit.changes:
                if change.status == "A" and change.new_path:
                    spec = spec_for_path(change.new_path)
                    if spec is None:
                        continue
                    new_syms = cache.get_or_extract(blob_reader, change.new_blob, spec)
                    for sym in new_syms:
                        added_entries.append((change.new_path, spec.name, sym))
                elif change.status == "D" and change.old_path:
                    spec = spec_for_path(change.old_path)
                    if spec is None:
                        continue
                    old_syms = cache.get_or_extract(blob_reader, change.old_blob, spec)
                    for sym in old_syms:
                        removed_entries.append((change.old_path, spec.name, sym))
                elif change.status in ("M", "R", "C", "T") and change.new_path:
                    old_path = change.old_path or change.new_path
                    new_spec = spec_for_path(change.new_path)
                    old_spec = spec_for_path(old_path)
                    old_syms = (
                        cache.get_or_extract(blob_reader, change.old_blob, old_spec)
                        if old_spec is not None and change.status != "C"
                        else []
                    )
                    new_syms = (
                        cache.get_or_extract(blob_reader, change.new_blob, new_spec)
                        if new_spec is not None
                        else []
                    )
                    if old_spec is not None and new_spec is not None and old_spec.name == new_spec.name:
                        added, removed, surviving = diff_file_symbols(old_syms, new_syms)
                        for sym in added:
                            added_entries.append((change.new_path, new_spec.name, sym))
                        for sym in removed:
                            removed_entries.append((old_path, old_spec.name, sym))
                        if change.status == "R" and old_path != change.new_path:
                            for sym in surviving:
                                rename_transfers.append((old_path, change.new_path, sym))
                    else:
                        if old_spec is not None and change.status != "C":
                            for sym in old_syms:
                                removed_entries.append((old_path, old_spec.name, sym))
                        if new_spec is not None:
                            for sym in new_syms:
                                added_entries.append((change.new_path, new_spec.name, sym))

            added_by_hash: dict[str, tuple[str, Symbol]] = {
                sym.body_hash: (path, sym) for path, _, sym in added_entries
            }
            added_by_kind_name: dict[tuple[str, str], tuple[str, Symbol]] = {
                (sym.kind, sym.name): (path, sym) for path, _, sym in added_entries
            }

            with store.conn:
                # Transfer birth records for surviving symbols in renamed files.
                for old_path, new_path, sym in rename_transfers:
                    birth = store.get_birth(old_path, sym.kind, sym.qualified_name)
                    if birth is not None:
                        store.upsert_birth(new_path, sym.kind, sym.qualified_name, *birth)
                        store.delete_birth(old_path, sym.kind, sym.qualified_name)

                # Record births for newly added symbols.
                for new_path, _lang, sym in added_entries:
                    if store.get_birth(new_path, sym.kind, sym.qualified_name) is None:
                        store.upsert_birth(
                            new_path, sym.kind, sym.qualified_name, commit.sha, commit.authored_at, seq
                        )

                # Classify removed symbols: moved/refactored vs deleted.
                for old_path, lang_name, sym in removed_entries:
                    target = added_by_hash.get(sym.body_hash) or added_by_kind_name.get(
                        (sym.kind, sym.name)
                    )
                    birth = store.get_birth(old_path, sym.kind, sym.qualified_name)
                    if target is not None:
                        target_path, target_sym = target
                        if birth is not None:
                            store.upsert_birth(
                                target_path, target_sym.kind, target_sym.qualified_name, *birth
                            )
                        store.delete_birth(old_path, sym.kind, sym.qualified_name)
                        continue

                    intro_sha: Optional[str] = None
                    intro_at: Optional[int] = None
                    lifespan: Optional[int] = None
                    if birth is not None:
                        intro_sha, intro_at, intro_seq = birth
                        lifespan = max(0, seq - intro_seq)
                        store.delete_birth(old_path, sym.kind, sym.qualified_name)

                    inserted = store.insert_deleted(
                        language=lang_name,
                        kind=sym.kind,
                        name=sym.name,
                        qualified_name=sym.qualified_name,
                        signature=sym.signature,
                        body=sym.body,
                        body_hash=sym.body_hash,
                        file_path=old_path,
                        start_line=sym.start_line,
                        end_line=sym.end_line,
                        deleted_sha=commit.sha,
                        deleted_at=commit.authored_at,
                        deleted_by=commit.author_name,
                        commit_subject=commit.subject,
                        commit_message=commit.message,
                        introduced_sha=intro_sha,
                        introduced_at=intro_at,
                        lifespan_commits=lifespan,
                    )
                    if inserted:
                        deleted_found += 1

                store.record_commit(commit.sha, seq, commit.authored_at)

    elapsed = time.monotonic() - start
    final_stats = store.stats()
    return IndexStats(
        commits_scanned=len(commits),
        commits_skipped=skipped,
        deleted_found=deleted_found,
        languages=dict(final_stats["languages"]),  # type: ignore[arg-type]
        elapsed_seconds=elapsed,
    )


def index_repository(
    repo_root: Path,
    db_path: Path,
    *,
    max_commits: Optional[int] = None,
    rebuild: bool = False,
) -> IndexStats:
    if rebuild:
        tmp_path = temp_db_path(db_path)
        for p in (tmp_path, Path(f"{tmp_path}-wal"), Path(f"{tmp_path}-shm")):
            if p.exists():
                p.unlink()
        try:
            with ReclaimStore(tmp_path) as store:
                stats = _index_into_store(repo_root, store, max_commits=max_commits)
            atomic_replace_db(tmp_path, db_path)
            return stats
        except Exception:
            for p in (tmp_path, Path(f"{tmp_path}-wal"), Path(f"{tmp_path}-shm")):
                if p.exists():
                    try:
                        os.unlink(str(p))
                    except OSError:
                        pass
            raise

    with ReclaimStore(db_path) as store:
        return _index_into_store(repo_root, store, max_commits=max_commits)
