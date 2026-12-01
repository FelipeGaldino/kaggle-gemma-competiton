---
name: oracle
description: Upstream history oracle. Run its setup once at the start (3rd setup call); it decodes the bundled public repository history into refs/oracle/* and installs the locator at .git/agent/oracle.py. The locator finds how upstream fixed the bug you are fixing, so you can port the real fix instead of guessing.
---

# oracle

Setup (once, alongside the other setups): `run_skill_script` with skill_name
`oracle`, file_path `scripts/setup_oracle.py`, no other arguments. It decodes the
shipped public repository history (fastapi / rich / requests / httpx — MIT /
Apache-2.0 / BSD) into `refs/oracle/*` inside the workspace `.git` and installs
`.git/agent/oracle.py`. If it reports nothing imported, continue without it.

Find how upstream fixed the bug (ONE call, after you know the target file):

    python3 .git/agent/oracle.py find "<symbols/keywords from the issue>" --file path/to/target.py --issue <numero_do_PR_se_aparecer_no_enunciado>

- Output: up to 3 upstream commits (best keyword match first) with their added lines.
- Inspect the full hunk of the best commit (1 call): `python3 .git/agent/oracle.py show <sha> -- <file> | head -60`.
- **PORT, don't paste**: adapt the upstream hunks to the snapshot's code with
  `edit.py` (names, line numbers and surrounding code may differ). Then verify
  with `gate.py check --repro /tmp/repro.py` — the repro must fail before your
  edit and pass after.
- If `find` reports no future commits touching the target file, the upstream
  fixed it differently or elsewhere: continue with the normal flow.
