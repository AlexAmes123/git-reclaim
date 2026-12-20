from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Optional

from .git_reader import resolve_git_dir
from .languages import normalize_language
from .models import DeletedSymbol

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS indexed_commits (
    sha TEXT PRIMARY KEY,
    seq INTEGER NOT NULL,
    authored_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS symbol_births (
    file_path TEXT NOT NULL,
    kind TEXT NOT NULL,
    qualified_name TEXT NOT NULL,
    introduced_sha TEXT NOT NULL,
    introduced_at INTEGER NOT NULL,
    introduced_seq INTEGER NOT NULL,
    PRIMARY KEY (file_path, kind, qualified_name)
);

CREATE TABLE IF NOT EXISTS deleted_symbols (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    language TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    qualified_name TEXT NOT NULL,
    signature TEXT NOT NULL,
    body TEXT NOT NULL,
    body_hash TEXT NOT NULL,
    file_path TEXT NOT NULL,
    start_line INTEGER NOT NULL,
    end_line INTEGER NOT NULL,
    deleted_sha TEXT NOT NULL,
    deleted_at INTEGER NOT NULL,
    deleted_by TEXT NOT NULL,
    commit_subject TEXT NOT NULL,
    commit_message TEXT NOT NULL,
    introduced_sha TEXT,
    introduced_at INTEGER,
    lifespan_commits INTEGER,
    UNIQUE(deleted_sha, file_path, kind, qualified_name, start_line)
);

CREATE VIRTUAL TABLE IF NOT EXISTS deleted_symbols_fts USING fts5(
    name,
    qualified_name,
    signature,
    body,
    file_path,
    commit_subject,
    commit_message,
    content='deleted_symbols',
    content_rowid='id'
);

CREATE TRIGGER IF NOT EXISTS deleted_symbols_ai AFTER INSERT ON deleted_symbols BEGIN
    INSERT INTO deleted_symbols_fts(
        rowid, name, qualified_name, signature, body, file_path, commit_subject, commit_message
    ) VALUES (
        new.id, new.name, new.qualified_name, new.signature, new.body,
        new.file_path, new.commit_subject, new.commit_message
    );
END;

CREATE TRIGGER IF NOT EXISTS deleted_symbols_ad AFTER DELETE ON deleted_symbols BEGIN
    INSERT INTO deleted_symbols_fts(
        deleted_symbols_fts, rowid, name, qualified_name, signature, body,
        file_path, commit_subject, commit_message
    ) VALUES (
        'delete', old.id, old.name, old.qualified_name, old.signature, old.body,
        old.file_path, old.commit_subject, old.commit_message
    );
END;

CREATE TRIGGER IF NOT EXISTS deleted_symbols_au AFTER UPDATE ON deleted_symbols BEGIN
    INSERT INTO deleted_symbols_fts(
        deleted_symbols_fts, rowid, name, qualified_name, signature, body,
        file_path, commit_subject, commit_message
    ) VALUES (
        'delete', old.id, old.name, old.qualified_name, old.signature, old.body,
        old.file_path, old.commit_subject, old.commit_message
    );
    INSERT INTO deleted_symbols_fts(
        rowid, name, qualified_name, signature, body, file_path, commit_subject, commit_message
    ) VALUES (
        new.id, new.name, new.qualified_name, new.signature, new.body,
        new.file_path, new.commit_subject, new.commit_message
    );
END;
"""


def default_db_path(repo_root: Path) -> Path:
    return resolve_git_dir(repo_root) / "reclaim.sqlite"


def build_fts_query(raw: str) -> str:
    tokens = raw.strip().split()
    if not tokens:
        return ""
    safe: list[str] = []
    for tok in tokens:
        prefix = tok.endswith("*") and len(tok) > 1
        core = tok[:-1] if prefix else tok
        core = core.replace('"', "").strip()
        if not core:
            continue
        if prefix:
            safe.append(f'"{core}"*')
        else:
            safe.append(f'"{core}"')
    return " ".join(safe)


def _row_to_deleted(row: sqlite3.Row) -> DeletedSymbol:
    return DeletedSymbol(
        id=int(row["id"]),
        language=str(row["language"]),
        kind=str(row["kind"]),
        name=str(row["name"]),
        qualified_name=str(row["qualified_name"]),
        signature=str(row["signature"]),
        body=str(row["body"]),
        body_hash=str(row["body_hash"]),
        file_path=str(row["file_path"]),
        start_line=int(row["start_line"]),
        end_line=int(row["end_line"]),
        deleted_sha=str(row["deleted_sha"]),
        deleted_at=int(row["deleted_at"]),
        deleted_by=str(row["deleted_by"]),
        commit_subject=str(row["commit_subject"]),
        commit_message=str(row["commit_message"]),
        introduced_sha=row["introduced_sha"],
        introduced_at=row["introduced_at"],
        lifespan_commits=row["lifespan_commits"],
    )


class ReclaimStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA foreign_keys=ON;")
        self.conn.executescript(_SCHEMA_SQL)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> ReclaimStore:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def get_indexed_shas(self) -> set[str]:
        rows = self.conn.execute("SELECT sha FROM indexed_commits").fetchall()
        return {str(r["sha"]) for r in rows}

    def max_commit_seq(self) -> int:
        row = self.conn.execute("SELECT COALESCE(MAX(seq), 0) AS m FROM indexed_commits").fetchone()
        return int(row["m"]) if row else 0

    def get_birth(self, file_path: str, kind: str, qualified_name: str) -> Optional[tuple[str, int, int]]:
        row = self.conn.execute(
            """
            SELECT introduced_sha, introduced_at, introduced_seq
            FROM symbol_births
            WHERE file_path = ? AND kind = ? AND qualified_name = ?
            """,
            (file_path, kind, qualified_name),
        ).fetchone()
        if row is None:
            return None
        return (str(row["introduced_sha"]), int(row["introduced_at"]), int(row["introduced_seq"]))

    def upsert_birth(
        self,
        file_path: str,
        kind: str,
        qualified_name: str,
        introduced_sha: str,
        introduced_at: int,
        introduced_seq: int,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO symbol_births (
                file_path, kind, qualified_name, introduced_sha, introduced_at, introduced_seq
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(file_path, kind, qualified_name) DO UPDATE SET
                introduced_sha = excluded.introduced_sha,
                introduced_at = excluded.introduced_at,
                introduced_seq = excluded.introduced_seq
            """,
            (file_path, kind, qualified_name, introduced_sha, introduced_at, introduced_seq),
        )

    def delete_birth(self, file_path: str, kind: str, qualified_name: str) -> None:
        self.conn.execute(
            "DELETE FROM symbol_births WHERE file_path = ? AND kind = ? AND qualified_name = ?",
            (file_path, kind, qualified_name),
        )

    def insert_deleted(
        self,
        *,
        language: str,
        kind: str,
        name: str,
        qualified_name: str,
        signature: str,
        body: str,
        body_hash: str,
        file_path: str,
        start_line: int,
        end_line: int,
        deleted_sha: str,
        deleted_at: int,
        deleted_by: str,
        commit_subject: str,
        commit_message: str,
        introduced_sha: Optional[str],
        introduced_at: Optional[int],
        lifespan_commits: Optional[int],
    ) -> bool:
        cur = self.conn.execute(
            """
            INSERT OR IGNORE INTO deleted_symbols (
                language, kind, name, qualified_name, signature, body, body_hash,
                file_path, start_line, end_line, deleted_sha, deleted_at, deleted_by,
                commit_subject, commit_message, introduced_sha, introduced_at, lifespan_commits
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                language,
                kind,
                name,
                qualified_name,
                signature,
                body,
                body_hash,
                file_path,
                start_line,
                end_line,
                deleted_sha,
                deleted_at,
                deleted_by,
                commit_subject,
                commit_message,
                introduced_sha,
                introduced_at,
                lifespan_commits,
            ),
        )
        return cur.rowcount > 0

    def record_commit(self, sha: str, seq: int, authored_at: int) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO indexed_commits (sha, seq, authored_at) VALUES (?, ?, ?)",
            (sha, seq, authored_at),
        )

    def get_by_id(self, symbol_id: int) -> Optional[DeletedSymbol]:
        row = self.conn.execute(
            "SELECT * FROM deleted_symbols WHERE id = ?",
            (symbol_id,),
        ).fetchone()
        return _row_to_deleted(row) if row is not None else None

    def search(
        self,
        query: str = "",
        *,
        lang: Optional[str] = None,
        kind: Optional[str] = None,
        author: Optional[str] = None,
        path_glob: Optional[str] = None,
        limit: int = 20,
    ) -> list[DeletedSymbol]:
        clauses: list[str] = []
        params: list[object] = []

        if lang:
            clauses.append("d.language = ?")
            params.append(normalize_language(lang))
        if kind:
            clauses.append("d.kind = ?")
            params.append(kind.lower())
        if author:
            clauses.append("LOWER(d.deleted_by) LIKE ?")
            params.append(f"%{author.lower()}%")
        if path_glob:
            clauses.append("d.file_path GLOB ?")
            params.append(path_glob)

        fts_query = build_fts_query(query)
        if fts_query:
            where = "deleted_symbols_fts MATCH ?"
            params_all: list[object] = [fts_query]
            if clauses:
                where += " AND " + " AND ".join(clauses)
                params_all.extend(params)
            params_all.append(limit)
            sql = f"""
                SELECT d.*
                FROM deleted_symbols_fts
                JOIN deleted_symbols d ON d.id = deleted_symbols_fts.rowid
                WHERE {where}
                ORDER BY bm25(deleted_symbols_fts, 10.0, 8.0, 4.0, 1.0, 3.0, 2.0, 1.5), d.deleted_at DESC
                LIMIT ?
            """
            rows = self.conn.execute(sql, params_all).fetchall()
        else:
            where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
            params_all = [*params, limit]
            sql = f"""
                SELECT d.*
                FROM deleted_symbols d
                {where}
                ORDER BY d.deleted_at DESC, d.id DESC
                LIMIT ?
            """
            rows = self.conn.execute(sql, params_all).fetchall()

        return [_row_to_deleted(r) for r in rows]

    def stats(self) -> dict[str, object]:
        commits_row = self.conn.execute("SELECT COUNT(*) AS c FROM indexed_commits").fetchone()
        deleted_row = self.conn.execute("SELECT COUNT(*) AS c FROM deleted_symbols").fetchone()
        lang_rows = self.conn.execute(
            "SELECT language, COUNT(*) AS c FROM deleted_symbols GROUP BY language ORDER BY c DESC"
        ).fetchall()
        kind_rows = self.conn.execute(
            "SELECT kind, COUNT(*) AS c FROM deleted_symbols GROUP BY kind ORDER BY c DESC"
        ).fetchall()
        return {
            "db_path": str(self.db_path),
            "commits_indexed": int(commits_row["c"]) if commits_row else 0,
            "deleted_symbols": int(deleted_row["c"]) if deleted_row else 0,
            "languages": {str(r["language"]): int(r["c"]) for r in lang_rows},
            "kinds": {str(r["kind"]): int(r["c"]) for r in kind_rows},
        }


def temp_db_path(target: Path) -> Path:
    return target.with_name(f"{target.name}.tmp.{os.getpid()}")


def atomic_replace_db(tmp_path: Path, target_path: Path) -> None:
    os.replace(str(tmp_path), str(target_path))
    for suffix in ("-wal", "-shm"):
        stale = Path(str(target_path) + suffix)
        tmp_side = Path(str(tmp_path) + suffix)
        if tmp_side.exists():
            os.replace(str(tmp_side), str(stale))
        elif stale.exists():
            stale.unlink()
