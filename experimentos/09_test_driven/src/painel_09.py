#!/usr/bin/env python3
"""Painel local do agente test-driven (09) nas MESMAS 19 tarefas do gate antigo.

Igual ao gate do 24/11 em tudo — mesmas tarefas, mesmo criterio — exceto:
(a) o agente agora e o test-driven (09), nao o ADK cego;
(b) o juiz e o corrigido de 28/11 (honesto).

Roda sequencial (1 tarefa por vez: os requests compartilham venv de juiz e
dois force-reinstall concorrentes se disputariam). Gasta API GLM (~US$0,05
no painel inteiro com os precos do flash) e leva ~1,5-2h.

Uso:
    ./.venv/bin/python experimentos/09_test_driven/src/painel_09.py
"""

from __future__ import annotations

import json
import sys
import traceback
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ / "experimentos" / "09_test_driven" / "src"))
from agente_test_driven import rodar_tarefa  # noqa: E402

TAREFAS_GATE = [
    "requests_6592", "requests_6629", "requests_7309", "requests_7205",
    "requests_6589", "requests_6644", "requests_6757", "requests_7315",
    "requests_7328", "requests_7427", "requests_7433", "requests_7502",
    "requests_7505", "httpx_3672", "rich_3064", "rich_3469", "rich_3772",
    "fastapi_12942", "fastapi_5077",
]

VELHO_RESOLVIDAS = {
    "requests_6592", "requests_6629", "requests_7309", "requests_7205",
    "requests_6644", "requests_7315", "requests_7427", "httpx_3672", "rich_3064",
}
VELHO_TAREFA = "comum/artefatos/gate/20261124_221806/relatorio.md"

import argparse

parser = argparse.ArgumentParser(description="Painel do agente test-driven")
parser.add_argument("--prefixo", default="painel_09",
                    help="prefixo dos arquivos de saida (ex.: painel_09b)")
parser.add_argument("--max-voltas", type=int, default=12)
args = parser.parse_args()
PREFIXO = args.prefixo
MAX_VOLTAS = args.max_voltas

SAIDA_MD = RAIZ / "experimentos" / "09_test_driven" / f"{PREFIXO}_resultado.md"
SAIDA_JSON = RAIZ / "experimentos" / "09_test_driven" / f"{PREFIXO}_resultado.json"


def main() -> None:
    registros = []
    for i, tid in enumerate(TAREFAS_GATE, 1):
        print(f"\n=== [{i}/{len(TAREFAS_GATE)}] {tid} ===", flush=True)
        try:
            r = rodar_tarefa(tid, max_voltas=MAX_VOLTAS)
        except Exception:
            r = {"tarefa": tid, "resolved": False, "erro": traceback.format_exc()[-400:]}
            print(r["erro"], flush=True)
        r["velho_resolvida"] = tid in VELHO_RESOLVIDAS
        registros.append(r)
        marca = "✓" if r.get("resolved") else "✗"
        velho = "✓" if r["velho_resolvida"] else "✗"
        print(f"--> {tid}: {marca} (velho {velho}) voltas={r.get('voltas')} "
              f"custo=US${r.get('custo_usd', 0):.4f}", flush=True)
        # persiste a cada tarefa: se algo morrer no meio, temos o partial
        SAIDA_JSON.write_text(json.dumps(registros, indent=2, ensure_ascii=False))

    resolvidas = [r["tarefa"] for r in registros if r.get("resolved")]
    custo = sum(r.get("custo_usd", 0) for r in registros)
    linhas = [
        "# Painel 09 — agente test-driven, juiz honesto (28/11)",
        "",
        "Mesmas 19 tarefas do gate de 24/11 · modelo glm-5.3-flash · 8 voltas/tarefa",
        "",
        "| tarefa | painel antigo (v6 cego) | esta rodada (test-driven, juiz honesto) | voltas | custo US$ | verificou antes de entregar |",
        "|---|---|---|---|---|---|",
    ]
    for r in registros:
        novo = "✓" if r.get("resolved") else "✗"
        velho = "✓" if r["velho_resolvida"] else "✗"
        delta = "" if novo == velho else (" **+**" if novo == "✓" else " **−**")
        verif = "sim" if r.get("verificou_antes_de_entregar") else "não"
        linhas.append(
            f"| {r['tarefa']} | {velho} | {novo}{delta} | {r.get('voltas', '—')} "
            f"| {r.get('custo_usd', 0):.4f} | {verif} |")
    linhas += [
        "",
        f"**Antigo: 9/19 · Painel 09: {len(resolvidas)}/19** · custo total US${custo:.4f}",
        "",
        f"Resolvidas: {', '.join(sorted(resolvidas)) or '—'}",
        "",
        "Comparações com delta pequeno continuam sujeitas ao ruído do modelo "
        "(±2-3 tarefas no scorer real; aqui, 1 tarefa = 5,3 p.p. do painel).",
    ]
    SAIDA_MD.write_text("\n".join(linhas))
    print(f"\nPLACAR 09: {len(resolvidas)}/19 · relatorio: {SAIDA_MD}", flush=True)


if __name__ == "__main__":
    main()
