from __future__ import annotations

import http.client
import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from git_reclaim.store import ReclaimStore, default_db_path
from git_reclaim.web import create_server


def _git(repo: Path, *args: str) -> None:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr}")


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "git_reclaim", *args],
        capture_output=True,
        text=True,
        check=False,
    )


class TestCliAndWeb(unittest.TestCase):
    def test_cli_workflow_and_web_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "demo"
            repo.mkdir()
            _git(repo, "init", "-b", "main")
            _git(repo, "config", "user.name", "Ada")
            _git(repo, "config", "user.email", "ada@example.com")

            (repo / "app.py").write_text(
                "def old_greeter(name):\n"
                "    return f'hi {name}'\n",
                encoding="utf-8",
            )
            _git(repo, "add", "app.py")
            _git(repo, "commit", "-m", "Add old_greeter")

            (repo / "app.py").write_text(
                "def new_greeter(name):\n"
                "    return f'hello {name}'\n",
                encoding="utf-8",
            )
            _git(repo, "add", "app.py")
            _git(repo, "commit", "-m", "Replace old_greeter")

            # index
            res = _cli("index", str(repo))
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("Indexed 2 commits", res.stdout)

            # stats --json
            res = _cli("stats", "--repo", str(repo), "--json")
            self.assertEqual(res.returncode, 0, res.stderr)
            stats = json.loads(res.stdout)
            self.assertEqual(stats["commits_indexed"], 2)
            self.assertEqual(stats["deleted_symbols"], 1)

            # search --json
            res = _cli("search", "old_greeter", "--repo", str(repo), "--json")
            self.assertEqual(res.returncode, 0, res.stderr)
            found = json.loads(res.stdout)
            self.assertEqual(len(found), 1)
            sym_id = found[0]["id"]

            # show
            res = _cli("show", str(sym_id), "--repo", str(repo))
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("old_greeter", res.stdout)
            self.assertIn("Replace old_greeter", res.stdout)

            # restore to stdout (with provenance comment)
            res = _cli("restore", str(sym_id), "--repo", str(repo))
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue(res.stdout.startswith("# Restored by git-reclaim"))
            self.assertIn("def old_greeter(name):", res.stdout)

            # restore --to file inside repo appends cleanly
            target = repo / "restored.py"
            res = _cli("restore", str(sym_id), "--repo", str(repo), "--to", str(target), "--raw")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(target.read_text(encoding="utf-8"), "def old_greeter(name):\n    return f'hi {name}'\n")

            # restore --to outside repo is refused without --allow-outside
            outside = Path(tmp) / "outside.py"
            res = _cli("restore", str(sym_id), "--repo", str(repo), "--to", str(outside))
            self.assertNotEqual(res.returncode, 0)
            self.assertFalse(outside.exists())

            # web server API checks
            db_path = default_db_path(repo)
            with ReclaimStore(db_path) as store:
                server = create_server(store, "demo", "127.0.0.1", 0)
                port = server.server_address[1]
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    base = f"http://127.0.0.1:{port}"
                    html = urllib.request.urlopen(f"{base}/").read().decode("utf-8")
                    self.assertIn("<title>git-reclaim</title>", html)

                    api_stats = json.loads(urllib.request.urlopen(f"{base}/api/stats").read())
                    self.assertEqual(api_stats["deleted_symbols"], 1)

                    api_search = json.loads(urllib.request.urlopen(f"{base}/api/search?q=old_greeter").read())
                    self.assertEqual(len(api_search), 1)
                    self.assertEqual(api_search[0]["name"], "old_greeter")

                    api_sym = json.loads(urllib.request.urlopen(f"{base}/api/symbol/{sym_id}").read())
                    self.assertEqual(api_sym["qualified_name"], "old_greeter")

                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        urllib.request.urlopen(f"{base}/api/symbol/999999")
                    self.assertEqual(ctx.exception.code, 404)

                    # DNS rebinding and cross-origin checks
                    for bad_headers in [
                        {"Host": f"evil.example:{port}"},
                        {"Host": "evil.example"},
                        {"Host": f"127.0.0.1:{port}", "Origin": "https://evil.example"},
                        {"Host": f"127.0.0.1:{port}", "Origin": "http://evil.example:8765"},
                    ]:
                        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        try:
                            conn.request("GET", "/api/stats", headers=bad_headers)
                            resp = conn.getresponse()
                            resp.read()
                            self.assertEqual(resp.status, 403, f"expected 403 for {bad_headers}")
                        finally:
                            conn.close()

                    for ok_headers in [
                        {"Host": f"localhost:{port}"},
                        {"Host": f"[::1]:{port}"},
                        {"Host": f"127.0.0.1:{port}", "Origin": f"http://127.0.0.1:{port}"},
                        {"Host": f"localhost:{port}", "Origin": f"http://localhost:{port}"},
                    ]:
                        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        try:
                            conn.request("GET", "/api/stats", headers=ok_headers)
                            resp = conn.getresponse()
                            resp.read()
                            self.assertEqual(resp.status, 200, f"expected 200 for {ok_headers}")
                        finally:
                            conn.close()
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
