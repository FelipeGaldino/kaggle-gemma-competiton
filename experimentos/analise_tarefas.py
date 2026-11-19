#!/usr/bin/env python3
"""Analisa tasks.jsonl: repos, tamanhos de patch, tipos de mudanca.

Gera artefatos/analise_tarefas.json e imprime um resumo.
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import TAREFAS, ARTEFATOS

tarefas = [json.loads(l) for l in TAREFAS.open()]

resumo = {
    "total": len(tarefas),
    "por_repo": Counter(t["repo"] for t in tarefas),
    "tamanho_patch_linhas": [],
    "arquivos_por_patch": [],
    "tipo_mudanca": Counter(),
}

for t in tarefas:
    patch = t["patch"]
    linhas = len(patch.splitlines())
    resumo["tamanho_patch_linhas"].append(linhas)
    # arquivos tocados: linhas +++ b/caminho
    arquivos = set(re.findall(r"^\+\+\+ b/(.+)$", patch, re.M))
    resumo["arquivos_por_patch"].append(len(arquivos))
    adicionadas = len(re.findall(r"^\+[^+]", patch, re.M))
    removidas = len(re.findall(r"^-[^-]", patch, re.M))
    if linhas == 0:
        tipo = "vazio"
    elif re.search(r"^\+\+\+ b/.+", patch, re.M) and "/tests/" in patch:
        tipo = "mistura(testes+codigo)"
    else:
        tipo = "codigo"
    resumo["tipo_mudanca"][tipo] += 1

linhas_ordenadas = sorted(resumo["tamanho_patch_linhas"])
n = len(linhas_ordenadas)
estat = {
    "mediana": linhas_ordenadas[n // 2],
    "p75": linhas_ordenadas[int(n * 0.75)],
    "p90": linhas_ordenadas[int(n * 0.90)],
    "max": linhas_ordenadas[-1],
}
arq_ordenados = sorted(resumo["arquivos_por_patch"])
estat["arquivos_mediana"] = arq_ordenados[n // 2]
estat["arquivos_p90"] = arq_ordenados[int(n * 0.90)]

ARTEFATOS.mkdir(exist_ok=True)
(ARTEFATOS / "analise_tarefas.json").write_text(
    json.dumps({**{k: v for k, v in resumo.items() if k != "tamanho_patch_linhas"},
                "estatisticas_patch": estat}, indent=1, default=str)
)

print(f"total: {resumo['total']} tarefas")
print("por repositorio:", dict(resumo["por_repo"]))
print("tipos:", dict(resumo["tipo_mudanca"]))
print(f"patch (linhas): mediana={estat['mediana']} p75={estat['p75']} "
      f"p90={estat['p90']} max={estat['max']}")
print(f"arquivos por patch: mediana={estat['arquivos_mediana']} p90={estat['arquivos_p90']}")
