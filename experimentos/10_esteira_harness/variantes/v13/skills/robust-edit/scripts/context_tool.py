#!/usr/bin/env python3
"""Deterministic context helper installed at .git/agent/context.py (stdlib only).

In ONE short call (<25 lines), given a symbol or file path, returns:
  1. Source sites (definitions & call sites across the repo — catches sibling sites)
  2. Matching neighbor test files (exact pytest targets)
  3. Recent git log for the primary target file (free few-shot from repo history)

Usage:
    python3 .git/agent/context.py <symbol> [--file path/to/file.py]
    python3 .git/agent/context.py --file path/to/file.py
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

TEST_MARKERS = ("tests/", "test/", "testing/", "/test_", "_test.py")


def git(*args: str) -> str:
    res = subprocess.run(
        ["git", "-c", "safe.directory=*", *args],
        capture_output=True, text=True, timeout=20,
    )
    return res.stdout if res.returncode == 0 else ""


def is_test(path: str) -> bool:
    p = path.replace("\\", "/")
    name = Path(p).name
    return (any(m in p for m in ("tests/", "test/", "testing/"))
            or name.startswith("test_") or name.endswith("_test.py")
            or name == "conftest.py")


def grep_symbol(sym: str) -> tuple[list[str], list[str]]:
    out = git("grep", "-n", "-F", sym, "--", "*.py")
    src_hits, test_hits = [], []
    for line in out.splitlines():
        parts = line.split(":", 2)
        if len(parts) < 3:
            continue
        path, lineno, text = parts[0], parts[1], parts[2].strip()
        if len(text) > 100:
            text = text[:97] + "..."
        entry = f"{path}:{lineno}: {text}"
        if is_test(path):
            test_hits.append(entry)
        else:
            src_hits.append(entry)
    return src_hits, test_hits


def find_neighbor_tests(target_file: str, symbol: str | None) -> list[str]:
    all_files = [p for p in git("ls-files", "*.py").splitlines() if is_test(p)]
    stem = Path(target_file).stem.lstrip("_")
    scored: list[tuple[int, str]] = []
    for tf in all_files:
        name = Path(tf).name
        score = 0
        if name == f"test_{stem}.py" or name == f"{stem}_test.py":
            score += 10
        elif stem and len(stem) >= 3 and stem in name:
            score += 5
        elif stem and len(stem) >= 3 and stem in tf:
            score += 2
        if score:
            scored.append((score, tf))
    scored.sort(key=lambda x: (-x[0], x[1]))
    results = [tf for _, tf in scored[:4]]
    if symbol and len(results) < 4:
        out = git("grep", "-l", "-F", symbol, "--", "*test*.py", "tests/*.py", "tests/**/*.py")
        for tf in out.splitlines():
            if tf and tf not in results:
                results.append(tf)
                if len(results) >= 4:
                    break
    if stem and len(stem) >= 3 and len(results) < 4:
        out = git("grep", "-l", "-F", stem, "--", "*test*.py", "tests/*.py", "tests/**/*.py")
        for tf in out.splitlines():
            if tf and tf not in results:
                results.append(tf)
                if len(results) >= 4:
                    break
    return results


def recent_history(target_file: str, limit: int = 6) -> list[str]:
    out = git("log", "--oneline", f"-{limit}", "--", target_file)
    return [ln[:110] for ln in out.splitlines() if ln.strip()]


def main() -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("symbol", nargs="?", default=None, help="Function, class, or identifier")
    ap.add_argument("--file", dest="target_file", default=None, help="Target source file")
    args = ap.parse_args()

    if not args.symbol and not args.target_file:
        print("Usage: python3 .git/agent/context.py <symbol> [--file path/to/file.py]")
        return 2

    target = args.target_file
    if args.symbol:
        src_hits, test_hits = grep_symbol(args.symbol)
        print(f"[SOURCE SITES for '{args.symbol}': {len(src_hits)} total]")
        for h in src_hits[:10]:
            print(f"  {h}")
        if len(src_hits) > 10:
            print(f"  ... (+{len(src_hits) - 10} more)")
        if not target and src_hits:
            target = src_hits[0].split(":", 1)[0]
        if test_hits:
            print(f"[TEST SITES: {len(test_hits)} total]")
            for h in test_hits[:5]:
                print(f"  {h}")

    if target:
        tests = find_neighbor_tests(target, args.symbol)
        print(f"[NEIGHBOR TESTS for {target}]")
        if tests:
            for t in tests:
                print(f"  {t}")
        else:
            print("  (none matched by name/symbol)")

        hist = recent_history(target)
        if hist:
            print(f"[GIT LOG {target} (use `git show <sha> -- {target}` for style few-shot)]")
            for h in hist:
                print(f"  {h}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
