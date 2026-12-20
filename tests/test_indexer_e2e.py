from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from git_reclaim.git_reader import parse_diff_tree_z
from git_reclaim.indexer import index_repository
from git_reclaim.store import ReclaimStore, default_db_path


def _git(repo: Path, *args: str) -> None:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr}")


class TestIndexerE2E(unittest.TestCase):
    def test_parse_diff_tree_z_rename_and_modify(self) -> None:
        raw = (
            b":100644 100644 1111111111111111111111111111111111111111 "
            b"2222222222222222222222222222222222222222 R095\x00old.py\x00new.py\x00"
            b":100644 000000 3333333333333333333333333333333333333333 "
            b"0000000000000000000000000000000000000000 D\x00gone.py\x00"
        )
        changes = parse_diff_tree_z(raw)
        self.assertEqual(len(changes), 2)
        self.assertEqual(changes[0].status, "R")
        self.assertEqual(changes[0].old_path, "old.py")
        self.assertEqual(changes[0].new_path, "new.py")
        self.assertEqual(changes[1].status, "D")
        self.assertEqual(changes[1].old_path, "gone.py")
        self.assertIsNone(changes[1].new_path)

    def test_full_lifecycle_renames_moves_deletions_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _git(repo, "init", "-b", "main")
            _git(repo, "config", "user.name", "Test User")
            _git(repo, "config", "user.email", "test@example.com")

            # Commit 1: root commit with two python functions
            (repo / "utils.py").write_text(
                "def calculate_discount(price, pct):\n"
                "    return price * (1 - pct)\n\n"
                "def moved_helper(x):\n"
                "    return x * 2 + 1\n",
                encoding="utf-8",
            )
            _git(repo, "add", "utils.py")
            _git(repo, "commit", "-m", "Initial utils")

            # Commit 2: add a JS module
            (repo / "legacy.js").write_text(
                "export function parseLegacyToken(raw) {\n"
                "  return raw.trim().split(':');\n"
                "}\n",
                encoding="utf-8",
            )
            _git(repo, "add", "legacy.js")
            _git(repo, "commit", "-m", "Add legacy token parser")

            # Commit 3: rename utils.py -> helpers.py (no deletion should be recorded)
            _git(repo, "mv", "utils.py", "helpers.py")
            _git(repo, "commit", "-m", "Rename utils to helpers")

            # Commit 4: move moved_helper from helpers.py to math_ops.py in same commit
            # (must be suppressed as a move, not recorded as deletion)
            (repo / "helpers.py").write_text(
                "def calculate_discount(price, pct):\n"
                "    return price * (1 - pct)\n",
                encoding="utf-8",
            )
            (repo / "math_ops.py").write_text(
                "def moved_helper(x):\n"
                "    return x * 2 + 1\n",
                encoding="utf-8",
            )
            _git(repo, "add", "helpers.py", "math_ops.py")
            _git(repo, "commit", "-m", "Move moved_helper to math_ops")

            # Commit 5: delete calculate_discount from helpers.py (real deletion)
            (repo / "helpers.py").write_text(
                "def active_fn():\n"
                "    return True\n",
                encoding="utf-8",
            )
            _git(repo, "add", "helpers.py")
            _git(repo, "commit", "-m", "Remove calculate_discount")

            # Commit 6: delete entire legacy.js file (real deletion)
            _git(repo, "rm", "legacy.js")
            _git(repo, "commit", "-m", "Drop legacy.js")

            db_path = default_db_path(repo)
            stats1 = index_repository(repo, db_path)
            self.assertEqual(stats1.commits_scanned, 6)
            self.assertEqual(stats1.commits_skipped, 0)
            self.assertEqual(stats1.deleted_found, 2)

            with ReclaimStore(db_path) as store:
                all_deleted = store.search("", limit=50)
                names = {s.name for s in all_deleted}
                self.assertEqual(names, {"calculate_discount", "parseLegacyToken"})

                disc = store.search("calculate_discount")[0]
                self.assertEqual(disc.file_path, "helpers.py")
                self.assertEqual(disc.language, "python")
                self.assertEqual(disc.lifespan_commits, 4)  # born seq 1, deleted seq 5

                legacy = store.search("parseLegacyToken")[0]
                self.assertEqual(legacy.file_path, "legacy.js")
                self.assertEqual(legacy.language, "javascript")
                self.assertEqual(legacy.lifespan_commits, 4)  # born seq 2, deleted seq 6

            # Re-index must be idempotent: 0 commits scanned, 6 skipped, same count
            stats2 = index_repository(repo, db_path)
            self.assertEqual(stats2.commits_scanned, 0)
            self.assertEqual(stats2.commits_skipped, 6)
            self.assertEqual(stats2.deleted_found, 0)

            # Rebuild atomically must produce the exact same result
            stats3 = index_repository(repo, db_path, rebuild=True)
            self.assertEqual(stats3.commits_scanned, 6)
            self.assertEqual(stats3.deleted_found, 2)

    def test_csharp_indexing_and_alias_search(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "cs_repo"
            repo.mkdir()
            _git(repo, "init", "-b", "main")
            _git(repo, "config", "user.name", "Test User")
            _git(repo, "config", "user.email", "test@example.com")

            (repo / "Billing.cs").write_text(
                "namespace Billing;\n\n"
                "public record LegacyInvoice(int Id, decimal Total);\n\n"
                "public class PaymentService\n"
                "{\n"
                "    public bool RetryCharge(string cardId)\n"
                "    {\n"
                "        return cardId.Length > 0;\n"
                "    }\n"
                "}\n",
                encoding="utf-8",
            )
            _git(repo, "add", "Billing.cs")
            _git(repo, "commit", "-m", "Add C# billing code")

            (repo / "Billing.cs").write_text(
                "namespace Billing;\n\n"
                "public class PaymentService\n"
                "{\n"
                "    public bool Charge(string cardId) => true;\n"
                "}\n",
                encoding="utf-8",
            )
            _git(repo, "add", "Billing.cs")
            _git(repo, "commit", "-m", "Remove LegacyInvoice and RetryCharge")

            db_path = default_db_path(repo)
            stats = index_repository(repo, db_path)
            self.assertEqual(stats.commits_scanned, 2)
            self.assertEqual(stats.deleted_found, 2)

            with ReclaimStore(db_path) as store:
                via_alias = store.search("", lang="c#")
                via_short = store.search("", lang="cs")
                via_name = store.search("RetryCharge", lang="csharp")

                self.assertEqual(len(via_alias), 2)
                self.assertEqual({s.name for s in via_short}, {"LegacyInvoice", "RetryCharge"})
                self.assertGreaterEqual(len(via_name), 1)
                self.assertEqual(via_name[0].name, "RetryCharge")
                self.assertEqual(via_name[0].language, "csharp")
                self.assertEqual(via_name[0].lifespan_commits, 1)


if __name__ == "__main__":
    unittest.main()
