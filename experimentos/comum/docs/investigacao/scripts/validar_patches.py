#!/usr/bin/env python3
"""Validação ground-truth: `git apply --check` de gold e test_patch contra o
worktree no base_commit (o que o juiz faz). Marca cada tarefa como
JULGAVEL / gold-corrupto / test-corrupto / commit-ausente.

Saída: scripts/saidas/validacao_patches.json + resumo no stdout.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
TASKS = ROOT / "data-tests" / "tasks.jsonl"
REPOS = ROOT / "experimentos" / "comum" / "repos_dominio"
OUT = Path(__file__).parent / "saidas" / "validacao_patches.json"


def git(clone: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(clone), "-c", "safe.directory=*", *args],
                          input=stdin, capture_output=True, text=True, timeout=120)


def valida(t: dict, tmp: Path) -> dict:
    repo = REPOS / t["repo"].split("/")[-1]
    r = {"tarefa": t["instance_id"]}
    co = git(repo, "checkout", "-f", "--detach", t["base_commit"])
    if co.returncode != 0:
        r["status"] = "commit_ausente"
        r["detalhe"] = co.stderr.strip()[-120:]
        return r
    git(repo, "reset", "--hard", "-q")
    git(repo, "clean", "-fdx", "-q")
    # replica EXATAMENTE o pipeline do juiz (as 3 estrategias, incl. GNU patch com fuzz)
    sys.path.insert(0, str(ROOT / "experimentos" / "comum" / "src"))
    from verificar_patch import aplicar_patch  # noqa: E402
    for nome, texto in (("gold", t.get("patch") or ""),
                        ("test_patch", t.get("test_patch") or "")):
        ok, como = aplicar_patch(repo, texto)
        r[f"{nome}_aplica"] = ok
        if not ok:
            r[f"{nome}_erro"] = como[:120]
    r["status"] = ("JULGAVEL(pipeline-juiz)" if r.get("gold_aplica") and r.get("test_patch_aplica")
                   else "gold_nao_aplica" if not r.get("gold_aplica")
                   else "test_nao_aplica")
    return r


def main() -> int:
    tarefas = [json.loads(ln) for ln in open(TASKS, encoding="utf-8")]
    results = {}
    with tempfile.TemporaryDirectory(prefix="valida_patches_") as td:
        tmp = Path(td)
        for i, t in enumerate(tarefas, 1):
            r = valida(t, tmp)
            results[t["instance_id"]] = r
            if i % 10 == 0 or r["status"] != "JULGAVEL":
                print(f"{i:3d}/129 {t['instance_id']:16s} {r['status']}"
                      + (f" ({r.get('detalhe') or r.get('gold_erro') or r.get('test_patch_erro','')})" if r["status"] != "JULGAVEL" else ""),
                      flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=1))
    from collections import Counter
    c = Counter(v["status"] for v in results.values())
    print("\nRESUMO:", dict(c))
    jul = [k for k, v in results.items() if v["status"] == "JULGAVEL"]
    nao = [k for k, v in results.items() if v["status"] != "JULGAVEL"]
    print(f"julgáveis: {len(jul)}")
    if nao:
        print("não julgáveis:", nao)
    print(f"JSON: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
