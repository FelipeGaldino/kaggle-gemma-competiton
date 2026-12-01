#!/usr/bin/env python3
"""Fábrica de snapshots: gera data-tests/snapshots/<task>.tgz para tarefas do
conjunto que ainda não têm snapshot, a partir dos clones em
experimentos/comum/repos_dominio/ (checkout do base_commit + tar czf .).

Paridade com os snapshots oficiais verificada (E-expansão, 30/11):
  - tracked files == `git ls-tree -r <base_commit>` (1:1)
  - entradas de diretório incluídas (tar de worktree real)
  - .git completo e packed (clone padrão)

Uso:
  ./.venv/bin/python fabricar_snapshots.py --repo fastapi --n 6     # lote curto
  ./.venv/bin/python fabricar_snapshots.py --repo fastapi           # todas do repo
  ./.venv/bin/python fabricar_snapshots.py --tudo                   # todos os repos
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
TASKS = ROOT / "data-tests" / "tasks.jsonl"
SNAPS = ROOT / "data-tests" / "snapshots"
REPOS = ROOT / "experimentos" / "comum" / "repos_dominio"
REPO_MAP = {"fastapi": "fastapi", "rich": "rich", "requests": "requests", "httpx": "httpx"}


def carregar_tarefas(repo: str | None, limite: int | None) -> list[dict]:
    saida = []
    for ln in open(TASKS, encoding="utf-8"):
        t = json.loads(ln)
        repo_curto = t["repo"].split("/")[-1]
        if repo and repo_curto != repo:
            continue
        if (SNAPS / f"{t['instance_id']}.tgz").exists():
            continue
        saida.append(t)
        if limite and len(saida) >= limite:
            break
    return saida


def fabricar(t: dict) -> tuple[bool, str]:
    repo_curto = t["repo"].split("/")[-1]
    clone = REPOS / REPO_MAP[repo_curto]
    alvo = SNAPS / f"{t['instance_id']}.tgz"
    t0 = time.time()

    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(clone), *args],
                              capture_output=True, text=True, timeout=300)

    for cmd in (["checkout", "-f", "--detach", t["base_commit"]],
                ["reset", "--hard", "-q"], ["clean", "-fdx", "-q"]):
        r = git(*cmd)
        if r.returncode != 0:
            return False, f"git {cmd[0]} falhou: {r.stderr.strip()[-160:]}"
    with tarfile.open(alvo, "w:gz") as tf:
        tf.add(clone, arcname=".")
    mb = alvo.stat().st_size / 1e6
    return True, f"{mb:.0f}MB em {time.time()-t0:.0f}s"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", choices=list(REPO_MAP), default=None)
    ap.add_argument("--n", type=int, default=None, help="máximo de snapshots neste lote")
    ap.add_argument("--tudo", action="store_true")
    args = ap.parse_args()
    if not (args.repo or args.tudo):
        ap.error("use --repo <nome> ou --tudo")

    repos = list(REPO_MAP) if args.tudo else [args.repo]
    total_ok = total_fail = 0
    for repo in repos:
        tarefas = carregar_tarefas(repo, args.n)
        if not tarefas:
            print(f"[{repo}] nada a fazer")
            continue
        print(f"[{repo}] {len(tarefas)} snapshot(s) a fabricar")
        for i, t in enumerate(tarefas, 1):
            ok, msg = fabricar(t)
            total_ok += ok
            total_fail += not ok
            print(f"  {i:3d}/{len(tarefas)} {t['instance_id']:16s} "
                  f"{'OK' if ok else 'FALHOU'} {msg}", flush=True)
    print(f"\nfim: {total_ok} ok, {total_fail} falhas")
    return 0 if total_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
