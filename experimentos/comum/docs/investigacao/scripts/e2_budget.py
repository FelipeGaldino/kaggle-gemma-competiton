#!/usr/bin/env python3
"""E2 — re-simulação do corte do scorer (teto de chamadas + minutos) sobre os
traces do experimento 09/09b, sem chamar nenhuma API.

Método:
- Cada volta do agente 09 = 1 chamada LLM que produz EXATAMENTE 1 ação
  (LER/RODAR/EDITAR; PRONTO encerra sem executar ferramenta) — ver
  rodar_tarefa() em experimentos/09_test_driven/src/agente_test_driven.py.
  Logo: chamadas de ferramenta = nº de eventos `acao` no log_voltas.jsonl.
- Os eventos do 09 NÃO têm timestamp. O relógio vem do filesystem (APFS):
  * t0        = birthtime de log_voltas.jsonl  (= evento "inicio", pós-setup)
  * t_patch   = mtime de patch_final.patch     (= fim do loop do agente,
                 escrito logo após o break do PRONTO/exaustão, ANTES do juiz)
  * t_fim     = mtime de log_voltas.jsonl      (= depois do juiz)
- A 1ª edição em segundos é proxy: min(mtime) dos arquivos editados no
  sandbox (EDITAR reescreve o arquivo; mtime = última edição daquele arquivo)
  → superestima levemente o instante da 1ª edição (estimativa pessimista).

Saída: JSON com a tabela por tarefa + resumos, consumido pelo relatório md.
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[4] / "09_test_driven"
SAIDA = Path(__file__).resolve().parents[1] / "e2_budget_dados.json"

TEMPO_S = {"5min": 300.0, "7min": 420.0}
TETOS = [(30, "7min"), (40, "5min"), (40, "7min")]


def stat_times(pasta: Path) -> dict:
    log = pasta / "log_voltas.jsonl"
    patch = pasta / "patch_final.patch"
    t0 = log.stat().st_birthtime
    t_patch = patch.stat().st_mtime
    t_fim = log.stat().st_mtime
    return {"t0": t0, "t_patch": t_patch, "t_fim": t_fim,
            "tempo_agente_s": t_patch - t0,      # loop do agente até o patch
            "tempo_juiz_s": t_fim - t_patch}


def proxy_primeira_edicao(pasta: Path, patch: str) -> float | None:
    """min(mtime) dos arquivos editados dentro do sandbox (proxy pessimista)."""
    ws = pasta / "sandbox" / "workspace"
    arquivos = [ln[6:] for ln in patch.splitlines() if ln.startswith("+++ b/")]
    mtimes = []
    for a in arquivos:
        f = ws / a
        if f.exists():
            mtimes.append(f.stat().st_mtime)
    return min(mtimes) if mtimes else None


def parse_log(pasta: Path) -> dict:
    eventos = []
    with (pasta / "log_voltas.jsonl").open() as arq:
        for linha in arq:
            try:
                eventos.append(json.loads(linha))
            except json.JSONDecodeError:
                pass
    acoes = [e for e in eventos if e.get("evento") == "acao"]
    ferramentas = [e for e in acoes if e.get("acao") in ("LER", "RODAR", "EDITAR")]
    invalidos = [e for e in acoes if e.get("acao") not in ("LER", "RODAR", "EDITAR")]
    edits = [e for e in acoes if e.get("acao") == "EDITAR"]
    edits_ok = [e for e in edits if "OK em" in (e.get("saida_abaixo") or "")]
    fim = next((e for e in eventos if e.get("evento") == "fim"), {})
    inicio = next((e for e in eventos if e.get("evento") == "inicio"), {})
    return {
        "max_voltas": inicio.get("max_voltas"),
        "voltas": fim.get("voltas"),
        "motivo_fim": fim.get("motivo_fim", ""),
        "chamadas_ferramenta": len(ferramentas),
        "por_tipo": {t: sum(1 for e in ferramentas if e.get("acao") == t)
                     for t in ("LER", "RODAR", "EDITAR")},
        "comandos_invalidos": len(invalidos),
        "primeira_edicao_chamada": min((e["volta"] for e in edits_ok), default=None),
        "edicoes_totais": len(edits),
        "edicoes_ok": len(edits_ok),
        "submeteu": fim.get("motivo_fim") == "PRONTO",
        "submit_chamada": (fim.get("voltas") if fim.get("motivo_fim") == "PRONTO"
                           else None),  # PRONTO aceito é sempre a última volta
    }


def linha_tarefa(rec: dict, rotulo: str) -> dict:
    pasta = Path(rec["pasta"])
    lg = parse_log(pasta)
    ts = stat_times(pasta)
    patch = (pasta / "patch_final.patch").read_text()
    t_edit = proxy_primeira_edicao(pasta, patch)
    t0 = ts["t0"]
    t_submit = ts["t_patch"] - t0 if lg["submeteu"] else None
    # patch "real" = hunk de produção aplicado com sucesso. Na rodada 09
    # (antes do fix de 28/11 em patch_do_workspace) o patch podia ser o diff
    # cheio contaminado (symlinks/tests) — ex.: 272 B em requests_6757/7502
    # sem NENHUM EDITAR bem-sucedido. O critério edits_ok não sofre isso.
    patch_real = lg["edicoes_ok"] > 0
    sobrevive = {}
    for cap_c, cap_t_nome in TETOS:
        cap_t = TEMPO_S[cap_t_nome]
        chave = f"{cap_c}/{cap_t_nome}"
        sobrevive[chave] = {
            # A: trajetória roda até o fim natural dentro dos tetos
            "completo": bool(lg["chamadas_ferramenta"] <= cap_c
                             and ts["tempo_agente_s"] <= cap_t),
            # B: exigência de submit explícito (PRONTO) dentro dos tetos
            "submit": bool(lg["submeteu"] and t_submit is not None
                           and t_submit <= cap_t
                           and (lg["submit_chamada"] or 10**9) <= cap_c),
            # C: entrega antecipada — patch não-vazio disponível no corte
            "patch": bool(patch_real
                          and lg["primeira_edicao_chamada"] is not None
                          and lg["primeira_edicao_chamada"] <= cap_c
                          and t_edit is not None and (t_edit - t0) <= cap_t),
        }
    return {
        "rodada": rotulo,
        "tarefa": rec["tarefa"],
        "pasta": pasta.name,
        "resolved": rec.get("resolved"),
        "voltas": lg["voltas"],
        "max_voltas": lg["max_voltas"],
        "motivo_fim": lg["motivo_fim"] or "(exaustão de voltas)",
        "chamadas_ferramenta": lg["chamadas_ferramenta"],
        "ler": lg["por_tipo"]["LER"], "rodar": lg["por_tipo"]["RODAR"],
        "editar": lg["por_tipo"]["EDITAR"], "invalidos": lg["comandos_invalidos"],
        "edicoes_ok": lg["edicoes_ok"],
        "patch_bytes": rec.get("patch_bytes"),
        "patch_real": patch_real,
        "primeira_edicao_chamada": lg["primeira_edicao_chamada"],
        "submeteu": lg["submeteu"], "submit_chamada": lg["submit_chamada"],
        "tempo_agente_s": round(ts["tempo_agente_s"], 1),
        "tempo_juiz_s": round(ts["tempo_juiz_s"], 1),
        "t_submit_s": round(t_submit, 1) if t_submit is not None else None,
        "t_primeira_edicao_s": (round(t_edit - t0, 1) if t_edit is not None else None),
        "sobrevive": sobrevive,
    }


def main() -> None:
    registros = []
    for rotulo, arq in (("09 (8 voltas)", "painel_09_resultado.json"),
                        ("09b (12 voltas)", "painel_09b_resultado.json")):
        for rec in json.loads((RAIZ / arq).read_text()):
            registros.append(linha_tarefa(rec, rotulo))

    resumo = {}
    for chave in [f"{c}/{t}" for c, t in TETOS]:
        for criterio in ("completo", "submit", "patch"):
            for rotulo in ("09 (8 voltas)", "09b (12 voltas)"):
                sub = [r for r in registros if r["rodada"] == rotulo]
                n = len(sub)
                ok = sum(1 for r in sub if r["sobrevive"][chave][criterio])
                ok_res = [r["tarefa"] for r in sub
                          if r["resolved"] and r["sobrevive"][chave][criterio]]
                resumo[f"{rotulo}|{chave}|{criterio}"] = {
                    "sobrevivem": ok, "total": n, "pct": round(100 * ok / n, 1),
                    "resolvidas_que_sobrevivem": len(ok_res),
                    "resolvidas_total": sum(1 for r in sub if r["resolved"]),
                    "tarefas_mortas": [r["tarefa"] for r in sub
                                       if not r["sobrevive"][chave][criterio]],
                }

    # estatísticas auxiliares
    for rotulo in ("09 (8 voltas)", "09b (12 voltas)"):
        sub = [r for r in registros if r["rodada"] == rotulo]
        calls = sorted(r["chamadas_ferramenta"] for r in sub)
        tempos = sorted(r["tempo_agente_s"] for r in sub)
        subs = [r["t_submit_s"] for r in sub if r["t_submit_s"] is not None]
        resumo[f"{rotulo}|_dist"] = {
            "chamadas_min_med_max": (calls[0], calls[len(calls)//2], calls[-1]),
            "tempo_agente_min_med_max": (round(tempos[0], 1),
                                         round(tempos[len(tempos)//2], 1),
                                         round(tempos[-1], 1)),
            "submits_s_ordenados": [round(s, 1) for s in sorted(subs)],
            "n_submeteram": len(subs),
        }

    SAIDA.write_text(json.dumps(
        {"gerado_em": datetime.now().isoformat(timespec="seconds"),
         "registros": registros, "resumo": resumo}, indent=2, ensure_ascii=False))
    print(f"ok -> {SAIDA}")

    # console resumido
    for rotulo in ("09 (8 voltas)", "09b (12 voltas)"):
        print(f"\n== {rotulo}")
        print(resumo[f"{rotulo}|_dist"])
        for chave in [f"{c}/{t}" for c, t in TETOS]:
            partes = []
            for criterio in ("completo", "submit", "patch"):
                e = resumo[f"{rotulo}|{chave}|{criterio}"]
                partes.append(f"{criterio} {e['sobrevivem']}/{e['total']}")
            e = resumo[f"{rotulo}|{chave}|submit"]
            print(f"  teto {chave}: " + " | ".join(partes)
                  + f" | resolvidas sobrevivendo (submit): "
                  f"{e['resolvidas_que_sobrevivem']}/{e['resolvidas_total']}")

    # linhas markdown das tabelas
    for tab, teste in (("TABELA 09b", "09b"), ("TABELA 09", "09 (")):
        print(f"\n<!-- {tab} -->")
        for r in registros:
            if not r["rodada"].startswith(teste):
                continue
            s = r["sobrevive"]["30/7min"]
            edit_c = (f"c{r['primeira_edicao_chamada']}"
                      if r["primeira_edicao_chamada"] is not None else "—")
            sub_t = (f"{r['t_submit_s']:.0f}s (c{r['submit_chamada']})"
                     if r["t_submit_s"] is not None else "—")
            tri = " · ".join(("✓" if s[k] else "✗")
                             for k in ("completo", "submit", "patch"))
            res = "✓" if r["resolved"] else "✗"
            print(f"| {r['tarefa']} | {r['chamadas_ferramenta']} "
                  f"| {r['tempo_agente_s']:.0f} | {edit_c} | {sub_t} | {tri} | {res} |")


if __name__ == "__main__":
    main()
