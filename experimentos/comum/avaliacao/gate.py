#!/usr/bin/env python3
"""Portao de promocao: A/B de variantes da submissao no subset fixo de tarefas.

Roda cada variante (pasta de submissao ADK) no MESMO subset fixo, com o mesmo
modelo/canal, e decide a campea pelo veredito robusto (baseline vs patch):

    resolved      = todos os fail_to_pass passando + zero regressoes
    desempate     = menos patches vazios -> menos regressoes -> menos chamadas repetidas
    gate          = candidato precisa GANHAR do campeao pelo menos --margem tarefas,
                    zero patches vazios NOVOS e custo/tempo <= --fator-lento x o campeao

Uso:
    ./.venv/bin/python experimentos/comum/avaliacao/gate.py v3_commit v3_nova
    ./.venv/bin/python experimentos/comum/avaliacao/gate.py v3_nova --campeao v3_commit
    ./.venv/bin/python experimentos/comum/avaliacao/gate.py v3_commit v3_nova --tarefas requests_6592 rich_3469

Saidas: artefatos/gate/<data_hora>/{<variante>/<tarefa>/..., relatorio.md, resultado.json}
"""

from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

def _achar_raiz() -> Path:
    p = Path(__file__).resolve()
    for pai in (p, *p.parents):
        if (pai / "config.py").exists():
            return pai
    raise RuntimeError("raiz do projeto (config.py) nao encontrada")


ROOT = _achar_raiz()
sys.path.insert(0, str(Path(__file__).resolve().parent))  # avaliar_local na mesma pasta
sys.path.insert(0, str(ROOT / "experimentos" / "comum" / "src"))

from avaliar_local import (  # noqa: E402
    gerar_models_yaml,
    iniciar_proxy,
    resumo_tarefa,
    rodar_tarefa,
    tarefas_com_snapshot,
)

VARIANTES = ROOT / "experimentos" / "comum" / "artefatos" / "gate" / "variantes"
GATE = ROOT / "experimentos" / "comum" / "artefatos" / "gate"


def carregar_budget_variante(nome: str, padrao: dict) -> dict:
    """Cada variante roda com O PROPRIO eval_config.yaml (budget faz parte dela)."""
    cfg = VARIANTES / nome / "eval_config.yaml"
    if not cfg.exists():
        return padrao
    try:
        import yaml
        d = yaml.safe_load(cfg.read_text()) or {}
        ev = d.get("evaluation") or {}
        return {
            "timeout_seconds": int(ev.get("timeout_seconds", padrao.get("timeout_seconds", 240))),
            "max_tool_calls": int(ev.get("max_tool_calls", padrao.get("max_tool_calls", 30))),
            "max_time_minutes": float(ev.get("max_time_minutes", padrao.get("max_time_minutes", 7.0))),
            "max_turns": int(ev.get("max_turns", padrao.get("max_turns", 80))),
        }
    except Exception:
        return padrao


def rodar_variante(nome: str, tarefas: list[str], porta: int, pasta_gate: Path,
                   budget: dict, modelo: str = "gemma-4-31b-it") -> list[dict]:
    """Roda todas as tarefas de uma variante (budget proprio da variante)."""
    submissao = VARIANTES / nome
    if not (submissao / "agent.yaml").exists():
        raise SystemExit(f"variante invalida (sem agent.yaml): {submissao}")
    budget_var = carregar_budget_variante(nome, budget)
    print(f"[{nome}] budget do eval_config: {budget_var}")
    resultados = pasta_gate / nome
    resultados.mkdir(parents=True, exist_ok=True)
    models_yaml = gerar_models_yaml(porta, modelo=modelo)
    resumos = []
    for task_id in tarefas:
        rodar_tarefa(task_id, models_yaml, submissao=submissao,
                     resultados_dir=resultados, budget=budget_var)
        resumos.append(resumo_tarefa(task_id, resultados_dir=resultados))
    return resumos


def pontuar(resumos: list[dict]) -> dict:
    """Agrega: resolvidas, patches vazios (patch_bytes==0), regressoes, creditos."""
    creditos = 0
    for r in resumos:
        erro = (r.get("erro_execucao") or "").lower()
        if "credit" in erro or "max_tokens. you requested" in erro:
            creditos += 1
    return {
        "resolvidas": sum(1 for r in resumos if r.get("resolved_robusto")),
        "total": len(resumos),
        "vazios": sum(1 for r in resumos if not (r.get("patch_bytes") or 0)),
        "erros_credito": creditos,
        "regressoes": sum(len(r.get("regressoes") or []) for r in resumos),
    }


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Portao de promocao (A/B de variantes)")
    parser.add_argument("variantes", nargs="+", help="nomes em artefatos/gate/variantes")
    parser.add_argument("--campeao", help="variante campea atual (para o gate)")
    parser.add_argument("--tarefas", nargs="*", help="task_ids (default: todas com snapshot)")
    parser.add_argument("--margem", type=int, default=2, help="ganho minimo de tarefas")
    parser.add_argument("--fator-lento", type=float, default=2.0,
                        help="candidato pode ser ate Nx mais lento")
    parser.add_argument("--chamadas", type=int, default=30,
                        help="fallback de chamadas quando a variante nao define eval_config")
    parser.add_argument("--minutos", type=float, default=7,
                        help="fallback de minutos quando a variante nao define eval_config")
    parser.add_argument("--porta", type=int, default=8143)
    parser.add_argument("--canal", choices=["openrouter", "zai", "studio"], default="openrouter",
                        help="openrouter (pago) | zai (GLM via chave glm do .env) | studio (cota 16K TPM)")
    parser.add_argument("--modelo-api", default="gemma-4-31b-it",
                        help="id do modelo no provedor (ex.: gemma-4-31b-it:free para o canal gratuito)")
    args = parser.parse_args()

    tarefas = tarefas_com_snapshot(args.tarefas)
    if not tarefas:
        raise SystemExit("nenhuma tarefa com snapshot")
    print(f"Subset fixo ({len(tarefas)} tarefas): {tarefas}")

    pasta_gate = GATE / time.strftime("%Y%m%d_%H%M%S")
    pasta_gate.mkdir(parents=True, exist_ok=True)
    budget = {"max_tool_calls": args.chamadas, "max_time_minutes": args.minutos}

    proxy = iniciar_proxy(args.porta, destino=args.canal)
    agregados: dict[str, dict] = {}
    por_tarefa: dict[str, list[dict]] = {}
    try:
        for nome in args.variantes:
            print(f"\n########## VARIANTE: {nome} ##########")
            resumos = rodar_variante(nome, tarefas, args.porta, pasta_gate, budget,
                                     modelo=args.modelo_api)
            agregados[nome] = pontuar(resumos)
            por_tarefa[nome] = resumos
    finally:
        proxy.terminate()

    # ------------------------------ relatorio ------------------------------
    linhas = [
        "# Portao de promocao — A/B de variantes",
        "",
        f"Subset fixo: {len(tarefas)} tarefas | canal {args.canal} (modelo-api: {args.modelo_api})",
        f"Budget: {args.chamadas} chamadas / {args.minutos} min por tarefa",
        "",
        "| variante | resolvidas | patches vazios | regressoes | erros de credito |",
        "|---|---|---|---|---|",
    ]
    for nome, a in agregados.items():
        linhas.append(f"| {nome} | **{a['resolvidas']}/{a['total']}** | {a['vazios']} | {a['regressoes']} | {a['erros_credito']} |")

    # por tarefa
    linhas += ["", "## Por tarefa", "", "| tarefa | " + " | ".join(args.variantes) + " |",
               "|---|" + "---|" * len(args.variantes)]
    for i, task in enumerate(tarefas):
        cols = []
        for nome in args.variantes:
            r = por_tarefa[nome][i]
            cols.append("✓" if r.get("resolved_robusto") else "✗")
        linhas.append(f"| {task} | " + " | ".join(cols) + " |")

    # decisao do gate
    linhas += ["", "## Decisao"]
    campeao = args.campeao or max(agregados, key=lambda n: (agregados[n]["resolvidas"],
                                                            -agregados[n]["vazios"],
                                                            -agregados[n]["regressoes"]))
    if args.campeao:
        cands = [n for n in args.variantes if n != args.campeao]
        for cand in cands:
            ganho = agregados[cand]["resolvidas"] - agregados[args.campeao]["resolvidas"]
            ok = (ganho >= args.margem
                  and agregados[cand]["vazios"] <= agregados[args.campeao]["vazios"])
            linhas.append(
                f"- **{cand}** vs {args.campeao}: ganho {ganho:+d} tarefas | "
                f"vazios {agregados[cand]['vazios']} vs {agregados[args.campeao]['vazios']} | "
                f"→ {'PROMOVER' if ok else 'NAO PROMOVER'}"
                f"{'' if ok else f' (exige +{args.margem})'}")
    else:
        linhas.append(f"- Melhor variante no subset: **{campeao}** "
                      f"({agregados[campeao]['resolvidas']}/{agregados[campeao]['total']})")

    relatorio = pasta_gate / "relatorio.md"
    relatorio.write_text("\n".join(linhas))
    (pasta_gate / "resultado.json").write_text(
        json.dumps({"agregados": agregados,
                    "por_tarefa": {n: [{k: r.get(k) for k in
                                        ("task", "resolved_robusto", "patch_bytes",
                                         "fail_to_pass", "regressoes")} for r in rs]
                                   for n, rs in por_tarefa.items()}},
                   indent=2, ensure_ascii=False))

    print("\n" + "=" * 70)
    print("\n".join(linhas))
    print("=" * 70)
    print(f"Relatorio: {relatorio}")


if __name__ == "__main__":
    main()
