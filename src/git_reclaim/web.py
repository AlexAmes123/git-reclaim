from __future__ import annotations

import dataclasses
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional
from urllib.parse import parse_qs, urlparse

from .store import ReclaimStore

_HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>git-reclaim</title>
<style>
  :root {
    --bg: #0f1117;
    --panel: #161b22;
    --border: #30363d;
    --text: #e6edf3;
    --muted: #8b949e;
    --accent: #58a6ff;
    --active: #1f2937;
    --code-bg: #0b0e14;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
    background: var(--bg);
    color: var(--text);
    height: 100vh;
    display: flex;
    flex-direction: column;
  }
  header {
    padding: 12px 16px;
    border-bottom: 1px solid var(--border);
    background: var(--panel);
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
  }
  .brand { font-weight: 700; font-size: 16px; margin-right: 8px; color: var(--accent); }
  .stats { font-size: 12px; color: var(--muted); margin-left: auto; }
  input, select, button {
    background: var(--bg);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 6px 10px;
    font-size: 13px;
  }
  input[type="search"] { width: 280px; }
  button { cursor: pointer; }
  button:hover { border-color: var(--accent); }
  main {
    flex: 1;
    display: grid;
    grid-template-columns: 380px 1fr;
    min-height: 0;
  }
  #list {
    border-right: 1px solid var(--border);
    overflow-y: auto;
    padding: 8px;
  }
  .item {
    padding: 10px;
    border-radius: 6px;
    cursor: pointer;
    border: 1px solid transparent;
    margin-bottom: 4px;
  }
  .item:hover { background: var(--panel); }
  .item.selected { background: var(--active); border-color: var(--accent); }
  .item-title { font-weight: 600; font-size: 13px; word-break: break-word; }
  .item-meta { font-size: 12px; color: var(--muted); margin-top: 3px; word-break: break-all; }
  .badge {
    display: inline-block;
    font-size: 11px;
    padding: 1px 6px;
    border-radius: 10px;
    border: 1px solid var(--border);
    color: var(--muted);
    margin-right: 6px;
  }
  #detail {
    overflow-y: auto;
    padding: 18px 22px;
  }
  .detail-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 12px;
    border-bottom: 1px solid var(--border);
    padding-bottom: 12px;
    margin-bottom: 14px;
  }
  .actions { display: flex; gap: 8px; flex-shrink: 0; }
  .meta-grid {
    display: grid;
    grid-template-columns: 110px 1fr;
    gap: 6px 12px;
    font-size: 13px;
    margin-bottom: 14px;
  }
  .meta-label { color: var(--muted); }
  pre {
    background: var(--code-bg);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 14px;
    overflow-x: auto;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 12.5px;
    line-height: 1.5;
    white-space: pre;
    margin: 0;
  }
  .empty { color: var(--muted); padding: 24px; text-align: center; font-size: 13px; }
  @media (max-width: 820px) {
    main { grid-template-columns: 1fr; grid-template-rows: 40% 60%; }
    #list { border-right: none; border-bottom: 1px solid var(--border); }
  }
</style>
</head>
<body>
<header>
  <span class="brand" id="repo-brand">git-reclaim</span>
  <input id="q" type="search" placeholder="Search deleted symbols (press /)" autocomplete="off">
  <select id="lang">
    <option value="">All languages</option>
    <option value="python">python</option>
    <option value="javascript">javascript</option>
    <option value="typescript">typescript</option>
    <option value="tsx">tsx</option>
    <option value="go">go</option>
    <option value="rust">rust</option>
    <option value="csharp">csharp</option>
  </select>
  <select id="kind">
    <option value="">All kinds</option>
    <option value="function">function</option>
    <option value="method">method</option>
    <option value="class">class</option>
    <option value="type">type</option>
  </select>
  <span class="stats" id="stats-bar">Loading...</span>
</header>
<main>
  <section id="list"><div class="empty">Loading results...</div></section>
  <section id="detail"><div class="empty">Select a deleted symbol to inspect its source and commit provenance.</div></section>
</main>
<script>
(function () {
  "use strict";
  const qEl = document.getElementById("q");
  const langEl = document.getElementById("lang");
  const kindEl = document.getElementById("kind");
  const listEl = document.getElementById("list");
  const detailEl = document.getElementById("detail");
  const statsEl = document.getElementById("stats-bar");
  const brandEl = document.getElementById("repo-brand");

  let selectedId = null;
  let timer = null;

  function shellQuote(value) {
    return "'" + String(value).replace(/'/g, "'\\''") + "'";
  }

  function fmtDate(ts) {
    if (!ts) return "unknown";
    return new Date(ts * 1000).toISOString().slice(0, 10);
  }

  function clearNode(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function addMetaRow(grid, label, value) {
    const l = document.createElement("div");
    l.className = "meta-label";
    l.textContent = label;
    const v = document.createElement("div");
    v.textContent = value;
    grid.appendChild(l);
    grid.appendChild(v);
  }

  function renderDetail(sym) {
    clearNode(detailEl);
    const header = document.createElement("div");
    header.className = "detail-header";

    const titleWrap = document.createElement("div");
    const h = document.createElement("h2");
    h.style.margin = "0 0 4px 0";
    h.style.fontSize = "18px";
    h.textContent = sym.qualified_name;
    const sub = document.createElement("div");
    sub.style.fontSize = "12px";
    sub.style.color = "#8b949e";
    sub.textContent = sym.language + " " + sym.kind + " | " + sym.file_path + ":" + sym.start_line + "-" + sym.end_line;
    titleWrap.appendChild(h);
    titleWrap.appendChild(sub);

    const actions = document.createElement("div");
    actions.className = "actions";
    const copyCodeBtn = document.createElement("button");
    copyCodeBtn.textContent = "Copy code";
    copyCodeBtn.addEventListener("click", function () {
      navigator.clipboard.writeText(sym.body).then(function () {
        copyCodeBtn.textContent = "Copied";
        setTimeout(function () { copyCodeBtn.textContent = "Copy code"; }, 1200);
      });
    });
    const copyCmdBtn = document.createElement("button");
    copyCmdBtn.textContent = "Copy restore CLI";
    copyCmdBtn.addEventListener("click", function () {
      const cmd = "git-reclaim restore " + sym.id + " --to " + shellQuote(sym.file_path);
      navigator.clipboard.writeText(cmd).then(function () {
        copyCmdBtn.textContent = "Copied";
        setTimeout(function () { copyCmdBtn.textContent = "Copy restore CLI"; }, 1200);
      });
    });
    actions.appendChild(copyCodeBtn);
    actions.appendChild(copyCmdBtn);

    header.appendChild(titleWrap);
    header.appendChild(actions);
    detailEl.appendChild(header);

    const grid = document.createElement("div");
    grid.className = "meta-grid";
    addMetaRow(grid, "Deleted", sym.deleted_sha.slice(0, 10) + " on " + fmtDate(sym.deleted_at) + " by " + sym.deleted_by);
    if (sym.introduced_sha) {
      const life = sym.lifespan_commits !== null ? sym.lifespan_commits + " commits" : "unknown";
      addMetaRow(grid, "Introduced", sym.introduced_sha.slice(0, 10) + " on " + fmtDate(sym.introduced_at) + " (lifespan: " + life + ")");
    }
    addMetaRow(grid, "Commit", sym.commit_message);
    detailEl.appendChild(grid);

    const pre = document.createElement("pre");
    pre.textContent = sym.body;
    detailEl.appendChild(pre);
  }

  function renderList(items) {
    clearNode(listEl);
    if (!items.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = "No deleted symbols match your filters.";
      listEl.appendChild(empty);
      return;
    }
    items.forEach(function (sym) {
      const card = document.createElement("div");
      card.className = "item" + (sym.id === selectedId ? " selected" : "");
      card.addEventListener("click", function () {
        selectedId = sym.id;
        Array.from(listEl.children).forEach(function (c) { c.classList.remove("selected"); });
        card.classList.add("selected");
        renderDetail(sym);
      });

      const title = document.createElement("div");
      title.className = "item-title";
      const badge = document.createElement("span");
      badge.className = "badge";
      badge.textContent = sym.language + "/" + sym.kind;
      title.appendChild(badge);
      title.appendChild(document.createTextNode(sym.qualified_name));

      const meta = document.createElement("div");
      meta.className = "item-meta";
      meta.textContent = sym.file_path + " | " + fmtDate(sym.deleted_at) + " | " + sym.commit_subject;

      card.appendChild(title);
      card.appendChild(meta);
      listEl.appendChild(card);
    });
    if (selectedId === null && items.length > 0) {
      selectedId = items[0].id;
      listEl.firstChild.classList.add("selected");
      renderDetail(items[0]);
    }
  }

  function loadStats() {
    fetch("/api/stats").then(function (r) { return r.json(); }).then(function (data) {
      brandEl.textContent = "git-reclaim (" + (data.repo || "repo") + ")";
      statsEl.textContent = data.deleted_symbols + " deleted symbols across " + data.commits_indexed + " indexed commits";
    }).catch(function () {
      statsEl.textContent = "Stats unavailable";
    });
  }

  function runSearch() {
    const params = new URLSearchParams();
    if (qEl.value.trim()) params.set("q", qEl.value.trim());
    if (langEl.value) params.set("lang", langEl.value);
    if (kindEl.value) params.set("kind", kindEl.value);
    params.set("limit", "100");
    fetch("/api/search?" + params.toString())
      .then(function (r) { return r.json(); })
      .then(function (items) {
        selectedId = null;
        renderList(items);
      });
  }

  qEl.addEventListener("input", function () {
    clearTimeout(timer);
    timer = setTimeout(runSearch, 150);
  });
  langEl.addEventListener("change", runSearch);
  kindEl.addEventListener("change", runSearch);
  document.addEventListener("keydown", function (e) {
    if (e.key === "/" && document.activeElement !== qEl) {
      e.preventDefault();
      qEl.focus();
    }
  });

  loadStats();
  runSearch();
})();
</script>
</body>
</html>
"""


def _first_param(qs: dict[str, list[str]], key: str) -> Optional[str]:
    vals = qs.get(key)
    if not vals:
        return None
    val = vals[0].strip()
    return val or None


def _allowed_hosts(bind_host: str, bound_port: int) -> set[str]:
    base_hosts = {"127.0.0.1", "localhost", "[::1]"}
    normalized = bind_host.strip().lower()
    if normalized and normalized not in ("0.0.0.0", "::"):
        if ":" in normalized and not normalized.startswith("["):
            base_hosts.add(f"[{normalized}]")
        else:
            base_hosts.add(normalized)
    allowed = {f"{h}:{bound_port}" for h in base_hosts}
    if bound_port == 80:
        allowed.update(base_hosts)
    return allowed


def create_server(
    store: ReclaimStore,
    repo_name: str,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def _send_json(self, payload: object, status: int = HTTPStatus.OK) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _check_host_and_origin(self) -> bool:
            bound_port = self.server.server_address[1]
            allowed = _allowed_hosts(host, bound_port)
            host_header = (self.headers.get("Host") or "").strip().lower()
            if host_header not in allowed:
                self._send_json({"error": "Forbidden host"}, HTTPStatus.FORBIDDEN)
                return False
            origin_header = (self.headers.get("Origin") or "").strip()
            if origin_header:
                parsed_origin = urlparse(origin_header)
                if (
                    parsed_origin.scheme not in ("http", "https")
                    or parsed_origin.netloc.lower() not in allowed
                ):
                    self._send_json({"error": "Forbidden origin"}, HTTPStatus.FORBIDDEN)
                    return False
            return True

        def do_GET(self) -> None:  # noqa: N802
            if not self._check_host_and_origin():
                return

            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/" or path == "/index.html":
                raw = _HTML_PAGE.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            if path == "/api/stats":
                data = store.stats()
                data["repo"] = repo_name
                self._send_json(data)
                return

            if path == "/api/search":
                qs = parse_qs(parsed.query)
                query = _first_param(qs, "q") or ""
                lang = _first_param(qs, "lang")
                kind = _first_param(qs, "kind")
                author = _first_param(qs, "author")
                path_glob = _first_param(qs, "path")
                limit_str = _first_param(qs, "limit")
                try:
                    limit = max(1, min(500, int(limit_str))) if limit_str else 50
                except ValueError:
                    limit = 50
                results = store.search(
                    query,
                    lang=lang,
                    kind=kind,
                    author=author,
                    path_glob=path_glob,
                    limit=limit,
                )
                self._send_json([dataclasses.asdict(r) for r in results])
                return

            if path.startswith("/api/symbol/"):
                id_str = path[len("/api/symbol/") :].strip("/")
                try:
                    sym_id = int(id_str)
                except ValueError:
                    self._send_json({"error": "Invalid symbol ID"}, HTTPStatus.BAD_REQUEST)
                    return
                sym = store.get_by_id(sym_id)
                if sym is None:
                    self._send_json({"error": "Symbol not found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json(dataclasses.asdict(sym))
                return

            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    return ThreadingHTTPServer((host, port), Handler)
