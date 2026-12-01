#!/usr/bin/env python3
"""Varredura de calibração das 129 tarefas (GRÁTIS, sem API): para cada tarefa,
o gold precisa passar no juiz local (sem overlay; senão, com overlay).
Saída: saidas/calibracao_129.json com o conjunto definitivo de julgáveis.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / "experimentos" / "10_esteira_harness" / "src"))
import esteira  # noqa: E402

OUT = Path(__file__).parent / "saidas" / "calibracao_129.json"


def main() -> int:
    tarefas = [json.loads(ln)["instance_id"] for ln in open(ROOT / "data-tests" / "tasks.jsonl", encoding="utf-8")]
    resultados = {}
    t0 = time.time()
    for i, tid in enumerate(tarefas, 1):
        try:
            sem = esteira.calibracao_da(tid, com_overlay=False)
            julgavel = bool(sem.get("resolved"))
            via = "sem_overlay"
            if not julgavel:
                com = esteira.calibracao_da(tid, com_overlay=True)
                julgavel = bool(com.get("resolved"))
                via = "com_overlay"
                resultados[tid] = {**{k: v for k, v in com.items() if k != "log"}, "julgavel": julgavel, "via": via}
            else:
                resultados[tid] = {**{k: v for k, v in sem.items() if k != "log"}, "julgavel": True, "via": via}
        except Exception as exc:  # noqa: BLE001
            resultados[tid] = {"julgavel": False, "via": "erro", "erro": f"{type(exc).__name__}: {exc}"[:200]}
        estado = "✓" if resultados[tid]["julgavel"] else "✗"
        print(f"{i:3d}/129 {tid:16s} {estado} via={resultados[tid]['via']} "
              f"({time.time()-t0:.0f}s acumulado)", flush=True)
        OUT.write_text(json.dumps(resultados, ensure_ascii=False, indent=1))
    jul = [t for t in tarefas if resultados[t]["julgavel"]]
    print(f"\nJULGÁVEIS: {len(jul)}/129")
    print(f"não julgáveis: {[t for t in tarefas if not resultados[t]['julgavel']]}")
    print(f"JSON: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
