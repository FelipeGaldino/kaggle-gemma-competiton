"""robust-edit setup: install the editor into the repository's .git directory. Run once, with no arguments.

Afterwards the agent edits files with one run_command:
    python3 .git/agent/edit.py <file> <<'EOF' ... EOF

The repository is /workspace in the Docker sandbox but a temporary directory (/tmp/swegemma_sandbox_*/workspace)
in the subprocess sandbox that Kaggle uses, and ADK runs skill scripts after chdir into a temporary copy of the
skill. So the repository is searched for instead of assuming /workspace.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

HERE = Path("scripts")  # ADK materializes the skill's scripts/ in the current (temporary) directory


def find_workspace() -> Path | None:
    """First git repository among: /workspace, the cwd before ADK's chdir, the parent process's cwd, $HOME."""
    candidates = [Path("/workspace")]
    frame = sys._getframe()
    while frame is not None:  # ADK's skill wrapper keeps the original cwd in a local named _orig_cwd
        if "_orig_cwd" in frame.f_locals:
            candidates.append(Path(frame.f_locals["_orig_cwd"]))
            break
        frame = frame.f_back
    try:
        candidates.append(Path(os.readlink(f"/proc/{os.getppid()}/cwd")))
    except OSError:
        pass
    if os.environ.get("HOME"):
        candidates.append(Path(os.environ["HOME"]))
    candidates.append(Path.cwd())
    return next((c for c in candidates if (c / ".git").is_dir()), None)


def install(repo: Path) -> Path:
    agent_dir = repo / ".git" / "agent"
    agent_dir.mkdir(parents=True, exist_ok=True)
    for src_name, dst_name in (
        ("edit_tool.py", "edit.py"),
        ("context_tool.py", "context.py"),
        ("gate_tool.py", "gate.py"),
    ):
        src = HERE / src_name
        if src.exists():
            shutil.copyfile(src, agent_dir / dst_name)
    return agent_dir / "edit.py"


def main() -> None:
    repo = find_workspace()
    if repo is None:
        print("robust-edit: could not find the repository; the editor was not installed. Use edit_file instead.")
        return
    install(repo)
    print("Toolkit installed in .git/agent/: edit.py, context.py, gate.py.\n"
          "Edit:    python3 .git/agent/edit.py <file> <<'EOF' ... EOF\n"
          "Context: python3 .git/agent/context.py <symbol> [--file <file>]\n"
          "Gate:    python3 .git/agent/gate.py check --repro /tmp/repro.py --pytest '<test_file>' [--save c1]\n"
          "Picker:  python3 .git/agent/gate.py pick | restore-best")


if __name__ == "__main__":
    main()
