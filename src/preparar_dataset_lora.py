#!/usr/bin/env python3
"""Monta o dataset de SFT para o LoRA a partir das tarefas publicas.

Para cada tarefa:
  1. extrai o snapshot (repositorio congelado no base_commit)
  2. aplica o patch de referencia (gold) num diretorio temporario
  3. para cada arquivo alterado, extrai o bloco antigo -> bloco novo
  4. gera um exemplo: (problema + trecho do arquivo) -> (novo bloco)

Saida: artefatos/lora/dataset.jsonl  (formato chat: messages user/assistant)

Uso:
  .venv/bin/python src/preparar_dataset_lora.py                # todas as tarefas com snapshot
  .venv/bin/python src/preparar_dataset_lora.py --max 3        # so 3 (teste local)
  .venv/bin/python src/preparar_dataset_lora.py --contexto 10  # linhas de contexto
"""
import argparse
import difflib
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import TAREFAS, DADOS, ARTEFATOS

SNAP_DIR = DADOS / "snapshots"
SAIDA = ARTEFATOS / "lora" / "dataset.jsonl"

SISTEMA = (
    "You are an expert Python software engineer. You fix GitHub issues with minimal, "
    "correct code changes that match the repository's existing style. "
    "Never modify tests. Output only the replacement code block, with no commentary."
)


def extrair(tarefa: dict, tmp: Path) -> Path | None:
    snap = SNAP_DIR / f"{tarefa['instance_id']}.tgz"
    if not snap.exists():
        return None
    destino = tmp / tarefa["instance_id"]
    destino.mkdir(parents=True, exist_ok=True)
    with tarfile.open(snap) as t:
        t.extractall(destino)
    return destino


def aplicar_gold(repo: Path, patch: str) -> bool:
    # o patch do dataset pode vir sem newline final; normaliza antes de aplicar
    p = repo / "gold.patch"
    p.write_text(patch if patch.endswith("\n") else patch + "\n")
    for args in (["git", "apply", "gold.patch"],
                 ["git", "apply", "--3way", "gold.patch"],
                 ["patch", "-p1", "-i", "gold.patch"]):
        r = subprocess.run(args, cwd=repo, capture_output=True, text=True)
        if r.returncode == 0:
            p.unlink(missing_ok=True)
            return True
    p.unlink(missing_ok=True)
    return False


def arquivos_alterados(repo: Path) -> list[str]:
    r = subprocess.run(["git", "diff", "--name-only"], cwd=repo,
                       capture_output=True, text=True)
    if r.returncode != 0:
        return []
    return [x for x in r.stdout.splitlines() if x.endswith(".py")]


def bloco_base(repo: Path, caminho: str, tmp: Path) -> str:
    r = subprocess.run(["git", "show", f"HEAD:{caminho}"], cwd=repo,
                       capture_output=True, text=True)
    return r.stdout


def recortar(base: str, novo: str, contexto: int) -> tuple[str, str] | None:
    """Retorna (bloco_antigo, bloco_novo) com contexto ao redor da mudanca."""
    lb, ln = base.splitlines(), novo.splitlines()
    sm = difflib.SequenceMatcher(None, lb, ln, autojunk=False)
    ops = [op for op in sm.get_opcodes() if op[0] != "equal"]
    if not ops:
        return None
    i1 = max(0, ops[0][1] - contexto)
    i2 = min(len(lb), ops[-1][2] + contexto)
    j1 = max(0, ops[0][3] - contexto)
    j2 = min(len(ln), ops[-1][4] + contexto)
    antigo = "\n".join(lb[i1:i2])
    novo_bloco = "\n".join(ln[j1:j2])
    if not antigo.strip() or antigo == novo_bloco:
        return None
    return antigo, novo_bloco


def montar_exemplo(tarefa: dict, caminho: str, antigo: str, novo: str) -> dict:
    problema = tarefa["problem_statement"].strip()
    dicas = (tarefa.get("hints_text") or "").strip()
    partes = [
        f"Repository: {tarefa['repo']}",
        "Issue:",
        problema[:6000],
    ]
    if dicas:
        partes += ["", "Hints:", dicas[:1500]]
    partes += [
        "",
        f"File to change: {caminho}",
        "Replace this block:",
        "```python",
        antigo,
        "```",
    ]
    return {
        "meta": {"task": tarefa["instance_id"], "repo": tarefa["repo"],
                 "file": caminho},
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "\n".join(partes)},
            {"role": "assistant", "content": "```python\n" + novo + "\n```"},
        ],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=0, help="limite de tarefas")
    ap.add_argument("--contexto", type=int, default=8)
    ap.add_argument("--saida", default=str(SAIDA))
    args = ap.parse_args()

    tarefas = [json.loads(l) for l in TAREFAS.open()]
    saida = Path(args.saida)
    saida.parent.mkdir(parents=True, exist_ok=True)

    exemplos, puladas = [], []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for i, t in enumerate(tarefas):
            if args.max and len(exemplos) >= args.max:
                break
            repo = extrair(t, tmp)
            if repo is None:
                puladas.append((t["instance_id"], "sem snapshot"))
                continue
            if not aplicar_gold(repo, t["patch"]):
                puladas.append((t["instance_id"], "gold nao aplica"))
                continue
            for caminho in arquivos_alterados(repo):
                novo = (repo / caminho).read_text(errors="replace")
                base = bloco_base(repo, caminho, tmp)
                par = recortar(base, novo, args.contexto)
                if par:
                    exemplos.append(montar_exemplo(t, caminho, *par))
            if (i + 1) % 10 == 0:
                print(f"  {i+1}/{len(tarefas)} tarefas, {len(exemplos)} exemplos")

    with saida.open("w") as f:
        for e in exemplos:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")

    print(f"\nok: {len(exemplos)} exemplos -> {saida}")
    if puladas:
        print(f"puladas ({len(puladas)}):")
        for nome, motivo in puladas[:10]:
            print(f"  {nome}: {motivo}")


if __name__ == "__main__":
    main()
