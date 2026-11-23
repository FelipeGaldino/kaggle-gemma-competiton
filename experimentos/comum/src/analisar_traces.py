#!/usr/bin/env python3
"""Analisa traces do harness (ATIF) e classifica as falhas do agente.

Uso: .venv/bin/python experimentos/comum/src/analisar_traces.py experimentos/comum/artefatos/resultados_xxx

Le cada trace_<task>.json e calcula:
  - chamadas por ferramenta (e chamadas redundantes: mesmo nome+argumentos)
  - se houve edicao (edit_file/write_file) e em que chamada
  - se chamou submit_patch
  - se fez pergunta ao usuario (anti-padrao: nao ha humano)
  - turnos e duracao
Ao final, imprime a taxonomia de falhas agregada.
"""
import json
import sys
from collections import Counter
from pathlib import Path

PASTA = Path(sys.argv[1] if len(sys.argv) > 1 else "experimentos/comum/artefatos/resultados_agente")
traces = sorted((PASTA / "traces").glob("trace_*.json")) if (PASTA / "traces").exists() else []

if not traces:
    print(f"nenhum trace em {PASTA}/traces")
    sys.exit(1)

taxonomia = Counter()
resumo = []

for arq in traces:
    t = json.loads(arq.read_text())
    passos = t.get("steps", [])
    chamadas = []
    for p in passos:
        for tc in p.get("tool_calls", []):
            chamadas.append((tc.get("function_name"), json.dumps(tc.get("arguments", {}), sort_keys=True)))

    nomes = Counter(n for n, _ in chamadas)
    repetidas = len(chamadas) - len(set(chamadas))
    editou = [i for i, (n, _) in enumerate(chamadas) if n in ("edit_file", "write_file")]
    submeteu = any(n == "submit_patch" for n, _ in chamadas)
    perguntou = any(
        isinstance(p.get("message"), str)
        and any(x in p["message"].lower() for x in ("could you provide", "please provide", "can you"))
        for p in passos
        if p.get("source") == "agent"
    )

    r = {
        "tarefa": arq.stem.replace("trace_", ""),
        "chamadas": len(chamadas),
        "redundantes": repetidas,
        "editou_na_chamada": (editou[0] + 1) if editou else None,
        "submeteu": submeteu,
        "perguntou": perguntou,
        "por_ferramenta": dict(nomes),
    }
    resumo.append(r)

    if not chamadas:
        taxonomia["nao_usou_ferramenta"] += 1
    if repetidas:
        taxonomia["chamadas_repetidas"] += 1
    if not editou:
        taxonomia["nunca_editou"] += 1
    elif editou[0] >= 8:
        taxonomia["editou_tarde(>=9a_chamada)"] += 1
    if not submeteu:
        taxonomia["nao_submeteu_patch"] += 1
    if perguntou:
        taxonomia["perguntou_ao_usuario"] += 1
    if nomes.get("code_analyzer_agent", 0) >= 3:
        taxonomia["analisador_3x_ou_mais"] += 1

print(f"=== {len(resumo)} traces ===")
for r in resumo:
    print(f"{r['tarefa']:22s} chamadas={r['chamadas']:2d} "
          f"repetidas={r['redundantes']:2d} editou_em={r['editou_na_chamada']} "
          f"submeteu={r['submeteu']} perguntou={r['perguntou']}")
    print(f"{'':22s} tools: {r['por_ferramenta']}")

print("\n=== taxonomia de falhas ===")
for k, v in taxonomia.most_common():
    print(f"  {v:3d}x {k}")
