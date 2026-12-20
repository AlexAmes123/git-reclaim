from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Symbol:
    kind: str  # "function", "method", "class", "type"
    name: str
    qualified_name: str
    signature: str
    body: str
    body_hash: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class FileChange:
    status: str
    old_path: Optional[str]
    new_path: Optional[str]
    old_blob: Optional[str]
    new_blob: Optional[str]


@dataclass(frozen=True)
class CommitRecord:
    sha: str
    parent_sha: Optional[str]
    author_name: str
    author_email: str
    authored_at: int
    subject: str
    message: str
    changes: tuple[FileChange, ...]


@dataclass(frozen=True)
class DeletedSymbol:
    id: int
    language: str
    kind: str
    name: str
    qualified_name: str
    signature: str
    body: str
    body_hash: str
    file_path: str
    start_line: int
    end_line: int
    deleted_sha: str
    deleted_at: int
    deleted_by: str
    commit_subject: str
    commit_message: str
    introduced_sha: Optional[str]
    introduced_at: Optional[int]
    lifespan_commits: Optional[int]


@dataclass(frozen=True)
class IndexStats:
    commits_scanned: int
    commits_skipped: int
    deleted_found: int
    languages: dict[str, int]
    elapsed_seconds: float
