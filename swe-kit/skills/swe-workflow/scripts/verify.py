#!/usr/bin/env python3
"""swe-kit: verificacao rapida de um workspace SWE (usado pela skill e pelo plugin).

Uso: python3 verify.py [arquivo_teste] [-k keyword]
  1. py_compile em cada .py alterado (git diff --name-only)
  2. git status --porcelain: avisa arquivos nao rastreados e protegidos tocados
  3. pytest alvo opcional (arquivo + -k) com timeout

Codigo de saida: 0 se tudo ok; 1 se py_compile falhou; 2 se pytest falhou.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys

PROTEGIDOS_BASE = {"conftest.py", "pytest.ini", "tox.ini", "opencode.json"}
DIRS_TESTE = {"tests", "test", "testing"}


def protegido(caminho: str) -> bool:
    norm = caminho.replace("\\", "/")
    partes = norm.split("/")
    base = partes[-1]
    if base in PROTEGIDOS_BASE:
        return True
    if base.startswith("test_") or base.endswith("_test.py"):
        return True
    return any(p in DIRS_TESTE for p in partes[:-1])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pytest_file", nargs="?", help="arquivo de teste unico (opcional)")
    ap.add_argument("-k", dest="keyword", help="filtro -k do pytest")
    ap.add_argument("--timeout", type=int, default=120)
    args = ap.parse_args()

    rc = 0

    # 1. arquivos alterados e protegidos
    diff = subprocess.run(["git", "diff", "--name-only"], capture_output=True, text=True).stdout
    pys = [l.strip() for l in diff.splitlines() if l.strip().endswith(".py")]
    porc = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True).stdout
    tocados_protegidos = [l[3:].strip() for l in porc.splitlines() if l.strip() and protegido(l[3:].strip())]
    nao_rastreados = [l[3:].strip() for l in porc.splitlines() if l.startswith("??") and ".junit" not in l]

    if tocados_protegidos:
        print(f"PROTEGIDOS TOCADOS ({len(tocados_protegidos)}) — reverter: git checkout -- <arquivo>")
        for t in tocados_protegidos:
            print(f"  {t}")
        rc = rc or 1
    if nao_rastreados:
        print(f"NAO RASTREADOS ({len(nao_rastreados)}) — apague ou mova para /tmp:")
        for t in nao_rastreados:
            print(f"  {t}")

    # 2. py_compile
    if pys:
        r = subprocess.run([sys.executable, "-m", "py_compile", *pys], capture_output=True, text=True)
        if r.returncode == 0:
            print(f"py_compile OK ({len(pys)} arquivo(s))")
        else:
            print(f"py_compile FALHOU:\n{(r.stderr or r.stdout)[-800:]}")
            return 1
    else:
        print("nenhum .py alterado — NUNCA termine sem edicao")

    # 3. pytest alvo
    if args.pytest_file:
        cmd = [sys.executable, "-m", "pytest", args.pytest_file, "-q", "--no-header", "-x",
               f"--timeout={args.timeout}"]
        if args.keyword:
            cmd += ["-k", args.keyword]
        r = subprocess.run(cmd, capture_output=True, text=True)
        saida = (r.stdout + r.stderr)[-1200:]
        print(f"pytest ({args.pytest_file}{' -k ' + args.keyword if args.keyword else ''}):")
        print(saida)
        if r.returncode != 0:
            return 2
    return rc


if __name__ == "__main__":
    sys.exit(main())
