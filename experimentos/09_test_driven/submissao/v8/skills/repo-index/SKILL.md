---
name: repo-index
description: Real-time full-text index of the target repository in SQLite FTS5. Run its setup once at the start (it builds the index); then query candidate locations with keywords and get top-5 file:line ranges with symbols.
---

# repo-index

Setup (once, right after robust-edit setup): `run_skill_script` with skill_name `repo-index` and file_path `scripts/setup_index.py`, no other arguments. It installs the indexer at `.git/agent/index.py` (invisible to the patch) and builds a SQLite FTS5 index of every `.py` chunk (function/class with exact line ranges). If FTS5 is unavailable it falls back to a built-in BM25-style ranker. Typical build time: seconds.

Query candidate locations with ONE `run_command` (keep keywords short; symbols, error names, module names):

    python3 .git/agent/index.py query "unordered too_early status_codes"

- Output: top-5 hits as `file:start-end :: symbol :: snippet`, best-first, capped to ~15 lines.
- Feed the hits straight into `read_file` (exact `start_line`/`end_line`) — no broad grep needed.
- If the top hits look wrong, fall back to `git grep -n -F` and the graph tools.
- Never edit `.git/agent/` contents and never re-run setup: the index stays invisible to the patch.

Only `.py` files are indexed (docs, examples and caches are skipped). The index is a snapshot: after your own edits, trust the files you changed, not stale hits.
