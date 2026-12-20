from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from git_reclaim.store import ReclaimStore, build_fts_query


class TestStore(unittest.TestCase):
    def test_build_fts_query_sanitizes_special_chars(self) -> None:
        self.assertEqual(build_fts_query(""), "")
        self.assertEqual(build_fts_query("   "), "")
        self.assertEqual(build_fts_query("foo-bar"), '"foo-bar"')
        self.assertEqual(build_fts_query("retry() a:b NOT"), '"retry()" "a:b" "NOT"')
        self.assertEqual(build_fts_query("comp*"), '"comp"*')
        self.assertEqual(build_fts_query('he"llo'), '"hello"')

    def test_insert_search_filters_and_special_queries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "reclaim.sqlite"
            with ReclaimStore(db) as store:
                with store.conn:
                    store.insert_deleted(
                        language="python",
                        kind="function",
                        name="retry_with_backoff",
                        qualified_name="retry_with_backoff",
                        signature="def retry_with_backoff(fn, attempts=3):",
                        body="def retry_with_backoff(fn, attempts=3):\n    return fn()",
                        body_hash="h1",
                        file_path="src/net/http.py",
                        start_line=10,
                        end_line=15,
                        deleted_sha="aaa",
                        deleted_at=1700000100,
                        deleted_by="Alice",
                        commit_subject="Remove legacy HTTP retry helper",
                        commit_message="Remove legacy HTTP retry helper\n\nSwitched to httpx",
                        introduced_sha="000",
                        introduced_at=1700000000,
                        lifespan_commits=4,
                    )
                    store.insert_deleted(
                        language="go",
                        kind="method",
                        name="Flush",
                        qualified_name="Writer.Flush",
                        signature="func (w *Writer) Flush() error",
                        body="func (w *Writer) Flush() error {\n\treturn nil\n}",
                        body_hash="h2",
                        file_path="pkg/io/writer.go",
                        start_line=40,
                        end_line=43,
                        deleted_sha="bbb",
                        deleted_at=1700000200,
                        deleted_by="Bob",
                        commit_subject="Drop unused Writer.Flush",
                        commit_message="Drop unused Writer.Flush",
                        introduced_sha="111",
                        introduced_at=1700000050,
                        lifespan_commits=2,
                    )

                # Special chars must not raise OperationalError
                res = store.search("foo-bar retry() NOT")
                self.assertEqual(res, [])

                res = store.search("retry_with_backoff")
                self.assertEqual(len(res), 1)
                self.assertEqual(res[0].name, "retry_with_backoff")
                self.assertEqual(res[0].lifespan_commits, 4)

                # Filters
                self.assertEqual(len(store.search("", lang="go")), 1)
                self.assertEqual(len(store.search("", kind="method")), 1)
                self.assertEqual(len(store.search("", author="ali")), 1)
                self.assertEqual(len(store.search("", path_glob="src/*.py")), 1)
                self.assertEqual(len(store.search("", path_glob="nope/*")), 0)

                # Duplicate insert is ignored (idempotent)
                with store.conn:
                    inserted = store.insert_deleted(
                        language="python",
                        kind="function",
                        name="retry_with_backoff",
                        qualified_name="retry_with_backoff",
                        signature="def retry_with_backoff(fn, attempts=3):",
                        body="def retry_with_backoff(fn, attempts=3):\n    return fn()",
                        body_hash="h1",
                        file_path="src/net/http.py",
                        start_line=10,
                        end_line=15,
                        deleted_sha="aaa",
                        deleted_at=1700000100,
                        deleted_by="Alice",
                        commit_subject="Remove legacy HTTP retry helper",
                        commit_message="Remove legacy HTTP retry helper\n\nSwitched to httpx",
                        introduced_sha="000",
                        introduced_at=1700000000,
                        lifespan_commits=4,
                    )
                self.assertFalse(inserted)
                self.assertEqual(store.stats()["deleted_symbols"], 2)


if __name__ == "__main__":
    unittest.main()
