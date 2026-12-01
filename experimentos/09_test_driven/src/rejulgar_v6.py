#!/usr/bin/env python3
"""Re-julgamento dos patches do v6 (gate 20261124_221806) com o JUIZ CORRIGIDO.

Por que existe: os 9/19 do painel antigo foram medidos com o juiz doente
(sem pytest-httpbin no venv; baseline importando codigo de outra execucao).
Aqui NAO roda agente nenhum e NAO gasta API: pegamos os patches que o v6
ja produziu, salvos em comum/artefatos/gate/, e entregamos cada um ao juiz
honesto. A diferenca old->new e a medida de quanto o juiz escondia.

Uso:
    ./.venv/bin/python experimentos/09_test_driven/src/rejulgar_v6.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ / "experimentos" / "comum" / "src"))
from verificar_patch import verificar  # noqa: E402

GATE = RAIZ / "experimentos" / "comum" / "artefatos" / "gate" / "20261124_221806" / "v6"
SAIDA = GATE / "relatorio_rejulgado_juiz_honesto.md"

# veredito do painel antigo (relatorio.md do gate, 24/11)
VELHO_RESOLVIDAS = {
    "requests_6592", "requests_6629", "requests_7309", "requests_7205",
    "requests_6644", "requests_7315", "requests_7427", "httpx_3672",
    "rich_3064",
}


def main() -> None:
    tarefas = {}
    for linha in (RAIZ / "data-tests" / "tasks.jsonl").read_text().splitlines():
        if linha.strip():
            d = json.loads(linha)
            tarefas[d["instance_id"]] = d

    linhas = [
        "# Re-julgamento do v6 com o juiz honesto (corrigido em 28/11)",
        "",
        f"Gerado em {datetime.now():%d/%m/%Y %H:%M}. Patches originais do gate de 24/11;",
        "nenhum agente rodou aqui — só o juiz corrigido re-avaliou cada patch salvo.",
        "",
        "| tarefa | painel antigo (juiz doente) | juiz honesto | f2p | regressões |",
        "|---|---|---|---|---|",
    ]
    novos_resolvidos: list[str] = []
    for pasta in sorted(GATE.iterdir()):
        tid = pasta.name
        if tid not in tarefas or not (pasta / "patches").is_dir():
            continue
        patches = sorted((pasta / "patches").glob("*.patch")) + \
            sorted((pasta / "patches").glob("*.diff"))
        if not patches:
            continue
        patch = patches[0].read_text()
        t = tarefas[tid]
        r = verificar(RAIZ / "data-tests" / "snapshots" / f"{tid}.tgz",
                      t.get("test_patch", ""), patch)
        velho = "✓" if tid in VELHO_RESOLVIDAS else "✗"
        novo = "✓" if r.get("resolved") else "✗"
        if r.get("resolved"):
            novos_resolvidos.append(tid)
        mudou = " **MUDOU**" if velho != novo else ""
        linhas.append(
            f"| {tid} | {velho} | {novo}{mudou} | {len(r.get('fail_to_pass', []))} "
            f"| {len(r.get('regressoes', []))} |")
        print(f"[{tid}] velho={velho} novo={novo} f2p={len(r.get('fail_to_pass', []))} "
              f"reg={len(r.get('regressoes', []))}", flush=True)

    linhas += [
        "",
        f"**Placar antigo: 9/19 · Placar honesto: {len(novos_resolvidos)}/19**",
        "",
        f"Resolvidas pelo juiz honesto: {', '.join(sorted(novos_resolvidos)) or '—'}",
    ]
    SAIDA.write_text("\n".join(linhas))
    print(f"\nrelatorio: {SAIDA}")


if __name__ == "__main__":
    main()
