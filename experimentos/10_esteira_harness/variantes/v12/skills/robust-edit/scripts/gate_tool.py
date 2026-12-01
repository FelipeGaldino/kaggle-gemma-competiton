#!/usr/bin/env python3
"""Deterministic verification gate, property guardian, best-so-far checkpoint,
and mechanical Best-of-N candidate picker installed at .git/agent/gate.py.

Stdlib only. Works on ANY Python git repository. Compact output (<22 lines).

Subcommands:
  check [--repro /tmp/repro.py] [--pytest "tests/test_x.py -k foo"] [--save NAME] [--no-baseline]
      1. Syntax check (py_compile) on every modified .py file.
      2. Property guardian score (0..10): warns on CI/test edits, sprawl, excess churn.
      3. Runs --repro and/or --pytest WITH content-gate (verifies modified source module
         was actually imported/loaded during execution — kills fake unrelated green gates).
      4. If --repro passes, atomically stashes patch, runs repro on UNPATCHED baseline
         to verify RED-before -> GREEN-after (catches fake-green repros), and ALWAYS restores.
      5. Automatically updates .git/agent/best.patch whenever this patch outranks previous best.
      6. If --save NAME is given, snapshots candidate patch + score for later `pick`.

  restore-best
      Cleanly restores .git/agent/best.patch onto the working tree.

  pick
      Ranks all saved candidates in .git/agent/cands/ mechanically and applies the winner.
"""
from __future__ import annotations

import argparse
import json
import os
import py_compile
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

AGENT_DIR = Path(".git/agent")
CANDS_DIR = AGENT_DIR / "cands"
BEST_PATCH = AGENT_DIR / "best.patch"
BEST_META = AGENT_DIR / "best.json"

CI_HINTS = (
    "tox.ini", ".github", "setup.cfg", "setup.py", "noxfile", "pyproject.toml",
    "Makefile", ".pre-commit", "pytest.ini", "conftest.py",
)

# Inline wrapper to run a repro script OR pytest and report which workspace .py files
# were actually imported/loaded into sys.modules (zero-overhead content gate).
CONTENT_PROBE = r"""
import os, runpy, sys, json
mode = sys.argv[1]
target_files = set(os.path.realpath(p) for p in json.loads(sys.argv[2]))
args = json.loads(sys.argv[3])
rc = 0
try:
    if mode == "repro":
        sys.argv = [args[0]]
        runpy.run_path(args[0], run_name="__main__")
    else:
        import pytest
        rc = int(pytest.main(args))
except SystemExit as e:
    rc = 0 if e.code in (None, 0) else (e.code if isinstance(e.code, int) else 1)
except BaseException:
    import traceback
    traceback.print_exc()
    rc = 1
finally:
    loaded = set()
    for m in list(sys.modules.values()):
        f = getattr(m, "__file__", None)
        if f:
            loaded.add(os.path.realpath(f))
    hits = sorted(p for p in target_files if p in loaded)
    print(f"__GATE_HIT__={len(hits)}/{len(target_files)}", file=sys.stderr)
sys.exit(rc)
"""


def git(*args: str, input_text: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "safe.directory=*", *args],
        input=input_text, capture_output=True, text=True, timeout=30,
    )


def changed_files() -> tuple[list[str], list[str]]:
    """Returns (tracked_modified, untracked_non_ignored)."""
    mod = [p for p in git("diff", "--name-only").stdout.splitlines() if p.strip()]
    untracked = [
        p for p in git("ls-files", "--others", "--exclude-standard").stdout.splitlines()
        if p.strip()
    ]
    return mod, untracked


def current_patch() -> str:
    return git("diff").stdout


def is_ci_or_test(path: str) -> bool:
    p = path.replace("\\", "/")
    name = Path(p).name
    return (any(m in p for m in ("tests/", "test/", "testing/"))
            or name.startswith("test_") or name.endswith("_test.py")
            or any(h in p or p.startswith(h) for h in CI_HINTS))


def guardian_score(patch: str, files: list[str]) -> tuple[float, list[str], int]:
    """E5 property guardian: 0..10 score + warnings list + added lines count."""
    adds = dels = imports = defs = 0
    for ln in patch.splitlines():
        if ln.startswith("+++") or ln.startswith("---"):
            continue
        if ln.startswith("+"):
            adds += 1
            body = ln[1:]
            if re.match(r"^\s*(import |from \S+ import )", body):
                imports += 1
            if re.match(r"^\s*(async )?def ", body):
                defs += 1
        elif ln.startswith("-"):
            dels += 1
            if re.match(r"^\s*(async )?def ", ln[1:]):
                defs += 1
    score = 10.0
    warns: list[str] = []
    if any(is_ci_or_test(f) for f in files):
        score -= 4.0
        warns.append("CI/test_touched")
    if len(files) > 1:
        score -= 1.5 * (len(files) - 1)
        if len(files) > 2:
            warns.append(f"{len(files)}_files")
    if imports:
        score -= min(3.0, float(imports))
        if imports >= 2:
            warns.append(f"{imports}_new_imports")
    if adds > 15:
        score -= min(3.0, 0.1 * (adds - 15))
        if adds > 30:
            warns.append(f"{adds}_added_lines")
    if defs:
        score -= min(2.0, float(defs))
    if adds == 0 and dels == 0:
        score = 0.0
        warns.append("empty_patch")
    return round(max(0.0, score), 1), warns, adds


def syntax_check(files: list[str]) -> list[str]:
    errs = []
    for f in files:
        if f.endswith(".py") and Path(f).exists():
            try:
                py_compile.compile(f, doraise=True)
            except py_compile.PyCompileError as e:
                errs.append(f"{f}: {e.msg}")
    return errs


def run_with_probe(mode: str, args: list[str], py_targets: list[str], timeout_s: int) -> tuple[int, bool, str]:
    """Runs repro or pytest and returns (exit_code, content_hit, short_tail)."""
    cmd = [sys.executable, "-c", CONTENT_PROBE, mode, json.dumps(py_targets), json.dumps(args)]
    env = os.environ.copy()
    # Ensure workspace/src (or workspace) is importable ahead of stale site-packages
    ws = os.path.realpath(".")
    extra = [ws]
    if (Path(ws) / "src").is_dir():
        extra.insert(0, str(Path(ws) / "src"))
    env["PYTHONPATH"] = os.pathsep.join(extra + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s, env=env)
    except subprocess.TimeoutExpired:
        return 124, False, f"TIMEOUT ({timeout_s}s)"
    hit = False
    stderr_lines = []
    for ln in res.stderr.splitlines():
        if ln.startswith("__GATE_HIT__="):
            num = ln.split("=", 1)[1].split("/", 1)[0]
            hit = int(num) > 0 if num.isdigit() else False
        else:
            stderr_lines.append(ln)
    combined = [ln for ln in (res.stdout.splitlines() + stderr_lines) if ln.strip()]
    tail = " | ".join(ln.strip()[:100] for ln in combined[-3:]) if combined else "(no output)"
    return res.returncode, hit, tail


def check_red_on_baseline(repro: str, mod_files: list[str], untracked: list[str]) -> tuple[int, str]:
    """Atomically reverts tracked edits + stashes untracked files, runs repro, ALWAYS restores."""
    tmp_patch = AGENT_DIR / "_tmp_restore.patch"
    tmp_new = AGENT_DIR / "_tmp_new"
    AGENT_DIR.mkdir(parents=True, exist_ok=True)
    patch = current_patch()
    tmp_patch.write_text(patch)
    moved: list[tuple[Path, Path]] = []
    try:
        if tmp_new.exists():
            shutil.rmtree(tmp_new)
        for u in untracked:
            src = Path(u)
            if src.exists():
                dst = tmp_new / u
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
                moved.append((src, dst))
        if mod_files:
            git("checkout", "--", *mod_files)
        rc, _, tail = run_with_probe("repro", [repro], [], timeout_s=60)
        return rc, tail
    finally:
        # Always restore exact working tree state
        if mod_files:
            git("checkout", "--", *mod_files)
        if patch.strip():
            ap = git("apply", "--whitespace=nowarn", str(tmp_patch))
            if ap.returncode != 0:
                git("apply", "--3way", str(tmp_patch))
        for src, dst in moved:
            if dst.exists():
                src.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(dst), str(src))
        if tmp_patch.exists():
            tmp_patch.unlink()
        if tmp_new.exists():
            shutil.rmtree(tmp_new, ignore_errors=True)


def rank_tuple(meta: dict) -> list:
    return [
        1 if meta.get("syntax_ok") else 0,
        1 if meta.get("red_to_green") else 0,
        1 if meta.get("repro_pass") else 0,
        1 if meta.get("pytest_pass") else 0,
        1 if meta.get("content_hit") else 0,
        float(meta.get("guardian_score", 0.0)),
        -int(meta.get("adds", 999)),
    ]


def cmd_check(args: argparse.Namespace) -> int:
    mod, untracked = changed_files()
    all_changed = mod + untracked
    patch = current_patch()
    if not all_changed or (not patch.strip() and not untracked):
        print("GATE: FAIL — EMPTY_PATCH (no source changes yet).")
        return 1

    syn_errs = syntax_check(all_changed)
    if syn_errs:
        print("GATE: FAIL — SYNTAX_ERROR:")
        for e in syn_errs[:3]:
            print(f"  {e}")
        return 1

    g_score, warns, adds = guardian_score(patch, all_changed)
    py_targets = [f for f in all_changed if f.endswith(".py") and not is_ci_or_test(f)]

    repro_pass = False
    red_to_green = False
    pytest_pass = False
    content_hit = False

    print(f"DIFF: {len(all_changed)} file(s) ({', '.join(all_changed[:4])}), +{adds} lines | GUARDIAN={g_score}/10"
          + (f" WARN={','.join(warns)}" if warns else ""))

    if args.repro:
        if not Path(args.repro).exists():
            print(f"REPRO: ERROR — file not found: {args.repro}")
        else:
            rc_after, hit_r, tail_after = run_with_probe("repro", [args.repro], py_targets, timeout_s=60)
            repro_pass = (rc_after == 0)
            content_hit = content_hit or hit_r
            print(f"REPRO_AFTER: {'PASS' if repro_pass else f'FAIL(rc={rc_after})'} | {tail_after}")
            if repro_pass and not args.no_baseline:
                rc_before, tail_before = check_red_on_baseline(args.repro, mod, untracked)
                if rc_before != 0:
                    red_to_green = True
                    print(f"RED_TO_GREEN: PASS (failed on baseline rc={rc_before}, passes now)")
                else:
                    print("RED_TO_GREEN: FAKE_GREEN! Repro ALREADY PASSES without your patch — tighten repro to fail on the bug first!")

    if args.pytest:
        pt_args = shlex.split(args.pytest)
        if "-x" not in pt_args:
            pt_args.append("-x")
        if "-q" not in pt_args:
            pt_args.append("-q")
        rc_pt, hit_p, tail_pt = run_with_probe("pytest", pt_args, py_targets, timeout_s=120)
        pytest_pass = (rc_pt == 0)
        content_hit = content_hit or hit_p
        print(f"PYTEST: {'PASS' if pytest_pass else f'FAIL(rc={rc_pt})'} | {tail_pt}")

    if args.repro or args.pytest:
        if not py_targets:
            print("GATE: BLOCKED — NO_PYTHON_SOURCE_CHANGED (hidden tests only execute Python library code; "
                  "CI/YAML/config edits always score 0. Revert CI edits and find the library .py bug!)")
            return 1
        print(f"CONTENT_GATE: {'PASS (edited module imported/exercised)' if content_hit else 'FAIL (NONE of your edited .py modules were imported! Test is unrelated to diff!)'}")
    elif not py_targets:
        print("GATE: BLOCKED — NO_PYTHON_SOURCE_CHANGED (only CI/config/non-.py files edited).")
        return 1

    meta = {
        "files": all_changed,
        "adds": adds,
        "syntax_ok": True,
        "guardian_score": g_score,
        "warns": warns,
        "repro_pass": repro_pass,
        "red_to_green": red_to_green,
        "pytest_pass": pytest_pass,
        "content_hit": content_hit,
    }
    meta["rank"] = rank_tuple(meta)

    AGENT_DIR.mkdir(parents=True, exist_ok=True)
    if args.save:
        CANDS_DIR.mkdir(parents=True, exist_ok=True)
        (CANDS_DIR / f"{args.save}.patch").write_text(patch)
        (CANDS_DIR / f"{args.save}.json").write_text(json.dumps(meta, indent=1))
        print(f"SAVED candidate '{args.save}' (rank={meta['rank']})")

    # Update best-so-far automatically (only for tracked diffs; avoids breaking untracked new files)
    if patch.strip() and not untracked:
        prev_rank = None
        if BEST_META.exists():
            try:
                prev_rank = json.loads(BEST_META.read_text()).get("rank")
            except Exception:
                prev_rank = None
        if prev_rank is None or meta["rank"] >= prev_rank:
            BEST_PATCH.write_text(patch)
            BEST_META.write_text(json.dumps(meta, indent=1))
            print("BEST_SO_FAR: updated (.git/agent/best.patch)")
        else:
            print("BEST_SO_FAR: kept previous higher-ranked patch (run `gate.py restore-best` to revert)")

    verdict_ok = (
        (not args.repro or repro_pass)
        and (not args.pytest or pytest_pass)
        and (not (args.repro or args.pytest) or content_hit)
    )
    return 0 if verdict_ok else 1


def apply_saved_patch(patch_file: Path) -> int:
    if not patch_file.exists():
        print(f"ERROR: {patch_file} does not exist.")
        return 1
    mod, _ = changed_files()
    if mod:
        git("checkout", "--", *mod)
    ap = git("apply", "--whitespace=nowarn", str(patch_file))
    if ap.returncode != 0:
        print(f"ERROR applying {patch_file}: {ap.stderr.strip()[:160]}")
        return 1
    stat = git("diff", "--stat").stdout.strip()
    print(f"APPLIED {patch_file.name}:\n{stat}")
    return 0


def cmd_restore_best(_: argparse.Namespace) -> int:
    return apply_saved_patch(BEST_PATCH)


def cmd_pick(_: argparse.Namespace) -> int:
    if not CANDS_DIR.exists():
        print("PICK: no candidates saved.")
        return 1
    cands = []
    for jf in sorted(CANDS_DIR.glob("*.json")):
        pf = jf.with_suffix(".patch")
        if pf.exists():
            m = json.loads(jf.read_text())
            cands.append((jf.stem, pf, m))
    if not cands:
        print("PICK: no candidates saved.")
        return 1
    cands.sort(key=lambda x: x[2].get("rank", []), reverse=True)
    print("[CANDIDATE RANKING]")
    for name, _, m in cands:
        print(f"  {name:10s} r2g={int(m['red_to_green'])} repro={int(m['repro_pass'])} "
              f"pytest={int(m['pytest_pass'])} content={int(m['content_hit'])} "
              f"guard={m['guardian_score']} +{m['adds']}")
    winner_name, winner_patch, _ = cands[0]
    print(f"WINNER: {winner_name}")
    return apply_saved_patch(winner_patch)


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_chk = sub.add_parser("check")
    p_chk.add_argument("--repro", default=None)
    p_chk.add_argument("--pytest", default=None)
    p_chk.add_argument("--save", default=None)
    p_chk.add_argument("--no-baseline", action="store_true")
    p_chk.set_defaults(func=cmd_check)

    p_res = sub.add_parser("restore-best")
    p_res.set_defaults(func=cmd_restore_best)

    p_pk = sub.add_parser("pick")
    p_pk.set_defaults(func=cmd_pick)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
