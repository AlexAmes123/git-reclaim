from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Optional

from .models import CommitRecord, FileChange

_ZERO_SHA = "0" * 40
_MAX_BLOB_BYTES = 1_048_576


def _run_git(repo_root: Path, args: list[str]) -> bytes:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"git {' '.join(args)} failed: {err}")
    return proc.stdout


def resolve_repo_root(path: Path) -> Path:
    out = _run_git(path.resolve(), ["rev-parse", "--show-toplevel"])
    return Path(out.decode("utf-8").strip())


def resolve_git_dir(repo_root: Path) -> Path:
    out = _run_git(repo_root, ["rev-parse", "--git-dir"]).decode("utf-8").strip()
    git_dir = Path(out)
    if not git_dir.is_absolute():
        git_dir = (repo_root / git_dir).resolve()
    return git_dir


def _normalize_blob_sha(raw: str) -> Optional[str]:
    if not raw or raw == _ZERO_SHA or set(raw) == {"0"}:
        return None
    return raw


def parse_diff_tree_z(raw_bytes: bytes) -> tuple[FileChange, ...]:
    if not raw_bytes:
        return ()
    parts = raw_bytes.decode("utf-8", errors="surrogateescape").split("\x00")
    changes: list[FileChange] = []
    i = 0
    n = len(parts)
    while i < n:
        header = parts[i]
        if not header:
            i += 1
            continue
        if not header.startswith(":"):
            i += 1
            continue
        fields = header[1:].split()
        if len(fields) < 5:
            i += 1
            continue
        old_blob = _normalize_blob_sha(fields[2])
        new_blob = _normalize_blob_sha(fields[3])
        status = fields[4]
        status_code = status[0]
        i += 1
        if status_code in ("R", "C"):
            if i + 1 >= n:
                break
            old_path = parts[i]
            new_path = parts[i + 1]
            i += 2
            changes.append(
                FileChange(
                    status=status_code,
                    old_path=old_path,
                    new_path=new_path,
                    old_blob=old_blob,
                    new_blob=new_blob,
                )
            )
        else:
            if i >= n:
                break
            path = parts[i]
            i += 1
            if status_code == "A":
                changes.append(
                    FileChange(
                        status="A",
                        old_path=None,
                        new_path=path,
                        old_blob=None,
                        new_blob=new_blob,
                    )
                )
            elif status_code == "D":
                changes.append(
                    FileChange(
                        status="D",
                        old_path=path,
                        new_path=None,
                        old_blob=old_blob,
                        new_blob=None,
                    )
                )
            else:
                changes.append(
                    FileChange(
                        status=status_code,
                        old_path=path,
                        new_path=path,
                        old_blob=old_blob,
                        new_blob=new_blob,
                    )
                )
    return tuple(changes)


def iter_commits(
    repo_root: Path,
    max_commits: Optional[int] = None,
    skip_shas: Optional[set[str]] = None,
) -> list[CommitRecord]:
    fmt = "%H%x00%P%x00%an%x00%ae%x00%at%x00%s%x00%b%x1e"
    args = ["log", "--no-merges", f"--format={fmt}"]
    if max_commits is not None:
        args.extend(["-n", str(max_commits)])
    else:
        args.append("--reverse")

    raw = _run_git(repo_root, args).decode("utf-8", errors="replace")
    records = [rec for rec in raw.split("\x1e") if rec.strip("\r\n ")]
    if max_commits is not None:
        records.reverse()

    skip = skip_shas or set()
    commits: list[CommitRecord] = []
    for rec in records:
        rec = rec.lstrip("\r\n")
        fields = rec.split("\x00", 6)
        if len(fields) < 7:
            continue
        sha, parents_str, author_name, author_email, authored_at_str, subject, body = fields
        if sha in skip:
            continue
        parent_sha = parents_str.split()[0] if parents_str.strip() else None
        authored_at = int(authored_at_str) if authored_at_str.strip().isdigit() else 0
        message = f"{subject}\n\n{body}".strip() if body.strip() else subject.strip()
        diff_raw = _run_git(
            repo_root,
            ["diff-tree", "--root", "--no-commit-id", "-r", "--raw", "--no-abbrev", "-M", "-z", sha],
        )
        changes = parse_diff_tree_z(diff_raw)
        commits.append(
            CommitRecord(
                sha=sha,
                parent_sha=parent_sha,
                author_name=author_name,
                author_email=author_email,
                authored_at=authored_at,
                subject=subject.strip(),
                message=message,
                changes=changes,
            )
        )
    return commits


def count_commits(repo_root: Path, max_commits: Optional[int] = None) -> list[str]:
    args = ["log", "--no-merges", "--format=%H"]
    if max_commits is not None:
        args.extend(["-n", str(max_commits)])
    else:
        args.append("--reverse")
    raw = _run_git(repo_root, args).decode("utf-8", errors="replace")
    shas = [line.strip() for line in raw.splitlines() if line.strip()]
    if max_commits is not None:
        shas.reverse()
    return shas


class BlobReader:
    def __init__(self, repo_root: Path) -> None:
        self._repo_root = repo_root
        self._proc: Optional[subprocess.Popen[bytes]] = None

    def __enter__(self) -> BlobReader:
        self._proc = subprocess.Popen(
            ["git", "-C", str(self._repo_root), "cat-file", "--batch"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        if self._proc is None:
            return
        try:
            if self._proc.stdin is not None:
                self._proc.stdin.close()
        except OSError:
            pass
        try:
            self._proc.terminate()
            self._proc.wait(timeout=3)
        except Exception:
            self._proc.kill()
        for stream in (self._proc.stdout, self._proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass
        self._proc = None

    def read_blob(self, sha: Optional[str]) -> Optional[bytes]:
        if not sha or self._proc is None or self._proc.stdin is None or self._proc.stdout is None:
            return None
        self._proc.stdin.write(f"{sha}\n".encode("ascii"))
        self._proc.stdin.flush()
        header = self._proc.stdout.readline()
        if not header:
            return None
        header_text = header.decode("ascii", errors="replace").strip()
        if header_text.endswith("missing"):
            return None
        parts = header_text.split()
        if len(parts) != 3:
            return None
        obj_type = parts[1]
        try:
            size = int(parts[2])
        except ValueError:
            return None
        data = self._proc.stdout.read(size)
        # Consume trailing newline emitted by cat-file --batch
        self._proc.stdout.read(1)
        if obj_type != "blob" or size > _MAX_BLOB_BYTES or b"\x00" in data:
            return None
        return data
