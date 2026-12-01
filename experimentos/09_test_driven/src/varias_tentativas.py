#!/usr/bin/env python3
"""A sandbox multi-tentativa: roda a MESMA tarefa N vezes, mede a nota local.

A ideia: antes de queimar um slot do Kaggle, rodar a tarefa varias vezes
aqui (temperatura alta = variacao), julgar cada tentativa com o juiz honesto
e responder: qual a taxa de acerto LOCAL desta atividade? Alguma tentativa
resolve? Qual patch e o melhor? As trajetorias vencedoras viram dados SFT
(linha 07); os patches ficam guardados para A/B.

Nota local = pass@N (alguma tentativa resolveu) + taxa (resolvidas/N).
Custo: N x (agente ~2-5 min + juiz ~2-3 min). NAO rodar junto com o painel
(disputa o venv do juiz).

Uso:
    ./.venv/bin/python experimentos/09_test_driven/src/varias_tentativas.py \
        --tarefa requests_6644 --n 3 --temperatura 0.7
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ / "experimentos" / "09_test_driven" / "src"))
from agente_test_driven import rodar_tarefa  # noqa: E402

SAIDA_DIR = RAIZ / "experimentos" / "09_test_driven" / "dados" / "tentativas"


def main() -> None:
    parser = argparse.ArgumentParser(description="Best-of-N local por tarefa")
    parser.add_argument("--tarefa", required=True)
    parser.add_argument("--n", type=int, default=3)
    parser.add_argument("--temperatura", type=float, default=0.7)
    parser.add_argument("--max-voltas", type=int, default=12)
    args = parser.parse_args()

    estampa = datetime.now().strftime("%Y%m%d_%H%M%S")
    pasta = SAIDA_DIR / f"{estampa}_{args.tarefa}_n{args.n}"
    pasta.mkdir(parents=True, exist_ok=True)

    tentativas = []
    for i in range(1, args.n + 1):
        print(f"\n=== tentativa {i}/{args.n} de {args.tarefa} ===", flush=True)
        inicio = time.time()
        try:
            r = rodar_tarefa(args.tarefa, max_voltas=args.max_voltas,
                             temperatura=args.temperatura)
        except Exception as exc:
            r = {"tarefa": args.tarefa, "resolved": False, "erro": str(exc)[:300]}
        r["tentativa"] = i
        r["segundos"] = round(time.time() - inicio, 1)
        tentativas.append(r)
        print(f"--> tentativa {i}: {'✓' if r.get('resolved') else '✗'} "
              f"({r.get('segundos')}s, US${r.get('custo_usd', 0):.4f})", flush=True)
        (pasta / "tentativas.json").write_text(
            json.dumps(tentativas, indent=2, ensure_ascii=False))

    resolvidas = sum(1 for t in tentativas if t.get("resolved"))
    vencedora = next((t for t in tentativas if t.get("resolved")), None)
    resumo = {
        "tarefa": args.tarefa, "n": args.n, "temperatura": args.temperatura,
        "resolvidas": resolvidas,
        "pass_at_n": bool(vencedora),
        "nota_local": f"{resolvidas}/{args.n}",
        "melhor_patch": vencedora.get("pasta") if vencedora else None,
        "custo_total_usd": round(sum(t.get("custo_usd", 0) for t in tentativas), 4),
        "pasta": str(pasta),
    }
    (pasta / "resumo.json").write_text(json.dumps(resumo, indent=2, ensure_ascii=False))
    print(json.dumps(resumo, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
