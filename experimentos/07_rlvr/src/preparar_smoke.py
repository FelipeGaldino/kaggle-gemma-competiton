#!/usr/bin/env python3
"""Gera o bundle autocontido do smoke test GRPO (experimento 07, Colab).

Layout FLAT — tudo na mesma pasta, para o treinar_grpo.py rodar no Colab
resolvendo imports pela própria pasta:

  smoke_bundle/
  ├── treinar_grpo.py      copia de scripts/ (imports via sys.path proprio)
  ├── treino_utils.py      copia de src/
  ├── reward.py            copia de src/
  ├── verificar_patch.py   copia de comum/src/ COM GUARD (funciona fora do repo)
  ├── tasks.jsonl          subset completo (instance_id, problem_statement, test_patch…)
  ├── snapshots/<id>.tgz   snapshots das tarefas escolhidas
  └── MANIFESTO.json       {tarefas, repo, modelo_smoke, gerado_em}

Escolha das tarefas: reward == 1.0 nos rollouts do gate, repo mais comum entre
elas (uma instalação de venv só no Colab), patch_bytes crescente (mais fáceis).

Uso:
  ./.venv/bin/python experimentos/07_rlvr/src/preparar_smoke.py --n 6
  ./.venv/bin/python experimentos/07_rlvr/src/preparar_smoke.py --rollouts latest --n 6
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

PROPRIO = Path(__file__).resolve().parent  # .../07_rlvr/src
EXPERIMENTO = PROPRIO.parent               # .../07_rlvr
RAIZ = EXPERIMENTO.parent.parent           # raiz do repo
sys.path.insert(0, str(PROPRIO))

from treino_utils import escolher_tarefas_smoke  # noqa: E402

ORIGENS_PADRAO = {
    "treinar_grpo.py": EXPERIMENTO / "scripts" / "treinar_grpo.py",
    "treino_utils.py": PROPRIO / "treino_utils.py",
    "reward.py": PROPRIO / "reward.py",
    "verificar_patch.py": RAIZ / "experimentos" / "comum" / "src" / "verificar_patch.py",
}

# o verificar_patch.py copiado precisa funcionar FORA do repo (sem config.py)
GUARD_ROOT = (
    "try:\n"
    "    ROOT = _achar_raiz()\n"
    "except RuntimeError:\n"
    "    ROOT = Path(__file__).resolve().parent  # bundle flat (Colab): snapshots ao lado"
)


def _com_guard(texto: str) -> str:
    return texto.replace("ROOT = _achar_raiz()", GUARD_ROOT, 1)


def montar_bundle(
    linhas_rollouts: list[dict],
    linhas_tasks: list[dict],
    pasta_snapshots: Path,
    origens: dict[str, Path],
    destino: Path,
    n: int = 6,
) -> list[str]:
    ids = escolher_tarefas_smoke(linhas_rollouts, linhas_tasks, n)
    if not ids:
        raise SystemExit("nenhuma tarefa elegivel (precisa de reward 1.0 nos rollouts)")
    destino.mkdir(parents=True, exist_ok=True)
    (destino / "snapshots").mkdir(exist_ok=True)

    for nome, origem in origens.items():
        texto = origem.read_text()
        if nome == "verificar_patch.py":
            if "ROOT = _achar_raiz()" not in texto:
                raise SystemExit(f"{origem} sem a linha esperada ROOT = _achar_raiz()")
            texto = _com_guard(texto)
        (destino / nome).write_text(texto)

    por_id = {t["instance_id"]: t for t in linhas_tasks}
    with (destino / "tasks.jsonl").open("w") as f:
        for tid in ids:
            f.write(json.dumps(por_id[tid], ensure_ascii=False) + "\n")
    for tid in ids:
        shutil.copy(pasta_snapshots / f"{tid}.tgz", destino / "snapshots" / f"{tid}.tgz")

    repos = {por_id[tid]["repo"] for tid in ids}
    (destino / "MANIFESTO.json").write_text(json.dumps({
        "tarefas": ids,
        "repo": sorted(repos)[0] if repos else "?",
        "modelo_smoke": "google/gemma-4-12b-it",
        "gerado_em": datetime.now().isoformat(timespec="seconds"),
    }, ensure_ascii=False, indent=1))
    return ids


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n", type=int, default=6)
    parser.add_argument("--rollouts", default="latest", help="jsonl de rollouts ou 'latest'")
    parser.add_argument("--saida", default=str(EXPERIMENTO / "dados" / "smoke_bundle"))
    parser.add_argument("--sem-zip", action="store_true")
    args = parser.parse_args()

    dados = EXPERIMENTO / "dados"
    if args.rollouts == "latest":
        candidatos = sorted(dados.glob("rollouts_*.jsonl"))
        if not candidatos:
            raise SystemExit("nenhum rollouts_*.jsonl em dados/ — rode preparar_dados.py rollouts")
        caminho_rollouts = candidatos[-1]
    else:
        caminho_rollouts = Path(args.rollouts)

    testes = RAIZ / "data-tests"
    linhas_rollouts = [json.loads(l) for l in caminho_rollouts.read_text().splitlines()]
    linhas_tasks = []
    for l in (testes / "tasks.jsonl").read_text().splitlines():
        t = json.loads(l)
        t["tem_snapshot"] = (testes / "snapshots" / f"{t['instance_id']}.tgz").exists()
        linhas_tasks.append(t)

    destino = Path(args.saida)
    ids = montar_bundle(linhas_rollouts, linhas_tasks, testes / "snapshots", ORIGENS_PADRAO, destino, n=args.n)
    print(f"ok: {destino} ({len(ids)} tarefas, repo={json.loads((destino / 'MANIFESTO.json').read_text())['repo']})")
    for tid in ids:
        print(f"  - {tid}")

    if not args.sem_zip:
        zip_path = shutil.make_archive(
            str(destino), "zip", root_dir=destino.parent, base_dir=destino.name
        )
        print(f"zip: {zip_path} ({(Path(zip_path)).stat().st_size / 1e6:.1f} MB) — suba para o Drive como rlvr/smoke_bundle.zip")


if __name__ == "__main__":
    main()
