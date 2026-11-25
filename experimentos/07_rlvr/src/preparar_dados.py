#!/usr/bin/env python3
"""Prepara os dados de treino do experimento 07 a partir do que ja existe.

Modos:
  prompts   -> JSONL com as 129 tarefas publicas (prompt de treino + meta)
               saida: dados/tarefas_prompts.jsonl
  rollouts  -> JSONL com (tarefa, patch do agente, reward) a partir de runs do gate
               saida: dados/rollouts_<pasta>.jsonl  (semente para SFT/analise)

Uso:
  ./.venv/bin/python experimentos/07_rlvr/src/preparar_dados.py prompts
  ./.venv/bin/python experimentos/07_rlvr/src/preparar_dados.py rollouts \
      --gate-run experimentos/comum/artefatos/gate/20261124_221806 --variante v6
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from reward import reward_de_run_gate  # noqa: E402

TESTES = RAIZ / "data-tests"
DADOS = Path(__file__).resolve().parents[1] / "dados"
GATE = RAIZ / "experimentos" / "comum" / "artefatos" / "gate"


def prompts(saida: Path) -> None:
    linhas = [json.loads(l) for l in (TESTES / "tasks.jsonl").read_text().splitlines()]
    DADOS.mkdir(parents=True, exist_ok=True)
    with saida.open("w") as f:
        for t in linhas:
            f.write(json.dumps({
                "task_id": t["instance_id"],
                "repo": t["repo"],
                "prompt": t.get("problem_statement", ""),
                "tem_snapshot": (TESTES / "snapshots" / f"{t['instance_id']}.tgz").exists(),
            }, ensure_ascii=False) + "\n")
    print(f"ok: {saida} ({len(linhas)} tarefas)")


def rollouts(pasta_run: Path, variante: str | None, saida: Path) -> None:
    # recupera rewards (e descarta erros de verificacao)
    rewards = reward_de_run_gate(pasta_run, variante)
    tarefas_prompts = {json.loads(l)["instance_id"]: json.loads(l)
                       for l in (TESTES / "tasks.jsonl").read_text().splitlines()}
    DADOS.mkdir(parents=True, exist_ok=True)
    n = 0
    with saida.open("w") as f:
        for var, bloco in rewards.items():
            for t in bloco["por_tarefa"]:
                tid = t["task"]
                patch = Path(pasta_run / var / tid / "patches" / f"{tid}.patch")
                patch_texto = patch.read_text() if patch.exists() and patch.stat().st_size else ""
                meta = tarefas_prompts.get(tid, {})
                f.write(json.dumps({
                    "task_id": tid,
                    "variante": var,
                    "reward": t["reward"],
                    "patch_bytes": len(patch_texto),
                    "patch": patch_texto,
                    "repo": meta.get("repo"),
                    "prompt": meta.get("problem_statement", "")[:2000],
                }, ensure_ascii=False) + "\n")
                n += 1
    print(f"ok: {saida} ({n} rollouts)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modo", choices=["prompts", "rollouts"])
    parser.add_argument("--gate-run", help="pasta do run (modo rollouts)")
    parser.add_argument("--variante", help="nome da variante (modo rollouts)")
    parser.add_argument("--saida", help="arquivo de saida (default por modo)")
    args = parser.parse_args()
    if args.modo == "prompts":
        prompts(DADOS / "tarefas_prompts.jsonl")
    else:
        if not args.gate_run:
            sys.exit("modo rollouts exige --gate-run")
        pasta = Path(args.gate_run)
        nome = "rollouts_" + pasta.name + (f"_{args.variante}" if args.variante else "") + ".jsonl"
        rollouts(pasta, args.variante, DADOS / nome)
