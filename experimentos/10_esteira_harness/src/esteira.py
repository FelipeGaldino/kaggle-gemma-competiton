#!/usr/bin/env python3
"""Esteira de teste LOCAL: a submissão REAL, no harness OFICIAL, com a GLM.

O que a esteira garante (cada item é um erro que já custou uma rodada):

  pré-voo da API          nenhuma tarefa roda se a GLM não responder (o gate
                          das 16:01 perdeu 7 tarefas para descobrir isso)
  calibração do juiz      o patch OFICIAL (gold) precisa ser aprovado pelo juiz
                          na tarefa; senão ela é `injulgável` e nunca conta
                          contra o modelo
  sandbox fiel            `import <pacote>` resolve para o workspace (no
                          subprocess puro caía na cópia do .venv)
  resgate do patch        erro de API no meio da tarefa não apaga o trabalho
  processo por tarefa     um crash não derruba o painel; dá para retomar
  3 eixos separados       desfecho (juiz) x causa (por que parou) x flags
                          (como se comportou) — ver diagnostico.py
  dois vereditos          juiz local (baseline vs patch) e o exit-code do
                          harness, com a explicação quando divergem

Tudo local; a única rede é a API da GLM (chave `glm` do `.env` da raiz).

Uso:
  # painel inteiro (19 tarefas com snapshot local), variante v8
  ./.venv/bin/python experimentos/10_esteira_harness/src/esteira.py rodar --variante v8

  # fumega: 2 tarefas
  ... rodar --variante v8 --tarefas requests_6592 rich_3469 --nome fumega

  # retomar / re-julgar / refazer o relatório de uma execução existente
  ... relatar --execucao experimentos/10_esteira_harness/resultados/<pasta>

  # ler uma tarefa em texto plano
  ... tarefa --execucao <pasta> --tarefa requests_6644
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

import ambientes  # noqa: E402
import api as api_esteira  # noqa: E402
import diagnostico as dg  # noqa: E402
import evolucao as ev  # noqa: E402
from sandbox_fiel import RAIZ  # noqa: E402

RESULTADOS = RAIZ / "experimentos" / "10_esteira_harness" / "resultados"
TAREFAS_JSONL = RAIZ / "data-tests" / "tasks.jsonl"
SNAPSHOTS = RAIZ / "data-tests" / "snapshots"
JUIZ = RAIZ / "experimentos" / "comum" / "src" / "verificar_patch.py"
VARIANTES = [RAIZ / "experimentos" / "10_esteira_harness" / "variantes",
             RAIZ / "experimentos" / "comum" / "artefatos" / "gate" / "variantes"]
MARCA = "✓" if sys.stdout.encoding.lower() != "ascii" else "S"


# ------------------------------------------------------------------ util ---
def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def carregar_tarefas() -> dict[str, dict]:
    saida: dict[str, dict] = {}
    for linha in TAREFAS_JSONL.read_text().splitlines():
        if linha.strip():
            d = json.loads(linha)
            saida[d["instance_id"]] = d
    return saida


def tarefas_com_snapshot() -> list[str]:
    return sorted(p.stem for p in SNAPSHOTS.glob("*.tgz"))


def resolver_variante(nome: str) -> Path:
    p = Path(nome)
    if (p / "agent.yaml").exists():
        return p.resolve()
    for base in VARIANTES:
        if (base / nome / "agent.yaml").exists():
            return (base / nome).resolve()
    raise SystemExit(f"variante '{nome}' não tem agent.yaml (procurado em: {nome}, "
                     + ", ".join(str(b / nome) for b in VARIANTES) + ")")


def juiz_hash() -> str:
    return hashlib.sha1(JUIZ.read_bytes()).hexdigest()[:8]


def _json(p: Path) -> Any:
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def _escrever(p: Path, dados: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(dados, indent=2, ensure_ascii=False))


def _matar(proc: subprocess.Popen) -> None:
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        proc.kill()


def _rodar_filho(cmd: list[str], log_caminho: Path, teto_s: float,
                 vigiar=None, pausa: float = 5.0) -> tuple[int | None, str]:
    """Roda um filho em sessão própria; `vigiar()` True derruba. Devolve (rc, motivo)."""
    log_caminho.parent.mkdir(parents=True, exist_ok=True)
    with log_caminho.open("a") as arq:
        proc = subprocess.Popen(cmd, stdout=arq, stderr=subprocess.STDOUT,
                                cwd=RAIZ, start_new_session=True, text=True)
        t0 = time.time()
        motivo = ""
        while True:
            rc = proc.poll()
            if rc is not None:
                return rc, ""
            if time.time() - t0 > teto_s:
                motivo = "timeout"
                break
            if vigiar and vigiar():
                motivo = "disjuntor"
                break
            time.sleep(pausa)
        _matar(proc)
        proc.wait(timeout=30)
        return None, motivo


# ------------------------------------------------------------- calibração ---
def calibrar_uma(tarefa: str, overlay: Path | None = None) -> dict[str, Any]:
    """Juiz(gold): o patch oficial resolve na tarefa, neste ambiente?"""
    sys.path.insert(0, str(JUIZ.parent))
    from verificar_patch import verificar

    ambientes.pythonpath_com(overlay)
    registro = carregar_tarefas()[tarefa]
    pasta = Path(tempfile.mkdtemp(prefix="esteira_juiz_"))
    t0 = time.time()
    try:
        v = verificar(SNAPSHOTS / f"{tarefa}.tgz", registro.get("test_patch", ""),
                      registro.get("patch", ""), workspace_base=pasta, manter=False)
    except Exception as exc:  # noqa: BLE001
        v = {"resolved": False, "erro": f"excecao no juiz: {type(exc).__name__}: {exc}"[:300]}
    finally:
        shutil.rmtree(pasta, ignore_errors=True)
    v = _guarda_baseline_pendurado(v)
    return {"tarefa": tarefa, "repo": registro.get("repo", ""), "juiz_hash": juiz_hash(),
            "overlay": bool(overlay), "overlay_path": str(overlay) if overlay else None,
            "segundos": round(time.time() - t0, 1), **v}


def _guarda_baseline_pendurado(v: dict[str, Any]) -> dict[str, Any]:
    """f2p contra um baseline VAZIO é falso positivo: o pytest do baseline
    pendurou (é o próprio bug da tarefa, ex.: rich_3772, 900s de timeout)."""
    if v.get("resolved") and not v.get("baseline_total"):
        v = dict(v)
        v["resolved"] = False
        v["veredito_confiavel"] = False
        v["erro"] = "baseline do juiz pendurou (0 testes no baseline; pytest timeout) — veredito nao confiavel"
    return v


def _arquivo_calibracao(tarefa: str) -> Path:
    return RESULTADOS / "calibracao" / f"{tarefa}.json"


def _valida_calibracao(c: Any, overlay: bool) -> bool:
    return bool(c) and c.get("juiz_hash") == juiz_hash() and bool(c.get("overlay")) == overlay


def calibracao_da(tarefa: str, *, com_overlay: bool = False, forcar: bool = False) -> dict[str, Any]:
    """Calibração em cache, nas duas variantes (`sem_overlay` / `com_overlay`);
    invalida quando o juiz muda."""
    arquivo = _arquivo_calibracao(tarefa)
    dados = _json(arquivo) or {}
    chave = "com_overlay" if com_overlay else "sem_overlay"
    if not forcar and _valida_calibracao(dados.get(chave), com_overlay):
        return dados[chave]
    overlay = None
    if com_overlay:
        overlay = ambientes.overlay_da(tarefa, log=log)
        if overlay is None:
            dados[chave] = {"tarefa": tarefa, "resolved": False, "fail_to_pass": [], "overlay": True,
                            "erro": "overlay de dependencias nao disponivel", "juiz_hash": juiz_hash()}
            _escrever(arquivo, dados)
            return dados[chave]
    log_caminho = RESULTADOS / "calibracao" / "logs" / f"{tarefa}{'_overlay' if com_overlay else ''}.log"
    cmd = [sys.executable, str(Path(__file__).resolve()), "calibrar-uma", "--tarefa", tarefa]
    if overlay:
        cmd += ["--overlay", str(overlay)]
    rc, motivo = _rodar_filho(cmd, log_caminho, teto_s=2400)
    dados = _json(arquivo) or {}
    if not _valida_calibracao(dados.get(chave), com_overlay):
        dados[chave] = {"tarefa": tarefa, "resolved": False, "fail_to_pass": [], "overlay": com_overlay,
                        "erro": f"calibracao nao terminou ({motivo or f'rc={rc}'})", "juiz_hash": juiz_hash()}
        _escrever(arquivo, dados)
    return dados[chave]


def calibracao_efetiva(tarefa: str) -> dict[str, Any] | None:
    """A calibração que vale para a tarefa: com overlay se ela aprova o gold,
    senão a sem overlay."""
    dados = _json(_arquivo_calibracao(tarefa)) or {}
    com, sem = dados.get("com_overlay"), dados.get("sem_overlay")
    if _valida_calibracao(com, True) and com.get("resolved"):
        return com
    return sem if _valida_calibracao(sem, False) else None


def overlay_da_tarefa(tarefa: str) -> Path | None:
    c = calibracao_efetiva(tarefa) or {}
    return Path(c["overlay_path"]) if c.get("overlay") and c.get("overlay_path") else None


def calibrar_painel(tarefas: list[str], *, com_overlay: bool = True, forcar: bool = False) -> dict[str, dict]:
    """Calibra cada tarefa; onde o gold reprova, tenta um ambiente próprio."""
    saida = {}
    for t in tarefas:
        c = calibracao_da(t, forcar=forcar)
        if not c.get("resolved") and com_overlay:
            c2 = calibracao_da(t, com_overlay=True, forcar=forcar)
            if c2.get("resolved"):
                log(f"calibração {t}: gold SÓ aprova com o ambiente próprio (overlay)")
                c = c2
        saida[t] = c
    return saida


# ------------------------------------------------------------------ juiz ---
def julgar_uma(pasta: Path, tarefa: str, overlay: Path | None = None) -> dict[str, Any]:
    """Juiz local (baseline vs patch) no patch do agente — o harness ou o resgatado."""
    sys.path.insert(0, str(JUIZ.parent))
    from verificar_patch import verificar

    ambientes.pythonpath_com(overlay)
    registro = carregar_tarefas()[tarefa]
    patch, origem = "", ""
    pasta_patches = pasta / "harness" / "patches"
    for p in sorted(pasta_patches.glob("*.patch")) if pasta_patches.is_dir() else []:
        patch, origem = p.read_text(), "harness"
    resultado = _json(pasta / "resultado.json") or {}
    resgate = next((r for r in (resultado.get("resgates") or []) if r.get("patch")), None)
    if not patch.strip() and resgate and Path(resgate["patch"]).exists():
        patch, origem = Path(resgate["patch"]).read_text(), "resgate"
    if not patch.strip():
        return {"resolved": False, "erro": None, "fail_to_pass": [], "regressoes": [],
                "ainda_falhando": [], "patch_origem": origem or "nenhum", "patch_vazio": True,
                "overlay": bool(overlay), "juiz_hash": juiz_hash()}
    pasta_juiz = Path(tempfile.mkdtemp(prefix="esteira_juiz_"))
    t0 = time.time()
    try:
        v = verificar(SNAPSHOTS / f"{tarefa}.tgz", registro.get("test_patch", ""), patch,
                      workspace_base=pasta_juiz, manter=False)
    except Exception as exc:  # noqa: BLE001
        v = {"resolved": False, "erro": f"excecao no juiz: {type(exc).__name__}: {exc}"[:300]}
    finally:
        shutil.rmtree(pasta_juiz, ignore_errors=True)
    v = _guarda_baseline_pendurado(v)
    v.update({"patch_origem": origem, "patch_vazio": False, "juiz_hash": juiz_hash(),
              "overlay": bool(overlay), "segundos": round(time.time() - t0, 1)})
    return v


def julgar(pasta: Path, tarefa: str, overlay: Path | None = None, forcar: bool = False) -> dict[str, Any]:
    # tarefa injulgável (o gold não passa no juiz): nem roda o juiz — no
    # rich_3772 o baseline pendura 15 min para dar um veredito sem valor
    cal = calibracao_efetiva(tarefa)
    if cal is not None and not cal.get("resolved"):
        v = {"resolved": False, "fail_to_pass": [], "regressoes": [], "juiz_hash": juiz_hash(),
             "overlay": bool(overlay), "injulgavel": True,
             "erro": f"injulgavel: {cal.get('erro') or 'o patch oficial nao e aprovado pelo juiz local'}"}
        _escrever(pasta / "veredito.json", v)
        return v
    existente = _json(pasta / "veredito.json")
    if existente is not None and not forcar and existente.get("juiz_hash") == juiz_hash() \
            and bool(existente.get("overlay")) == bool(overlay):
        return existente
    cmd = [sys.executable, str(Path(__file__).resolve()), "julgar-uma",
           "--pasta", str(pasta), "--tarefa", tarefa] + (["--overlay", str(overlay)] if overlay else [])
    rc, motivo = _rodar_filho(cmd, pasta / "juiz.log", teto_s=2400)
    v = _json(pasta / "veredito.json")
    if v is None or v.get("juiz_hash") != juiz_hash():
        v = {"resolved": False, "erro": f"juiz nao terminou ({motivo or f'rc={rc}'})", "fail_to_pass": [],
             "regressoes": [], "juiz_hash": juiz_hash(), "overlay": bool(overlay)}
    return v


# ------------------------------------------------------------- relatório ---
def _tabela(cabecalho: list[str], linhas: list[list[Any]]) -> list[str]:
    return ["| " + " | ".join(cabecalho) + " |", "|" + "---|" * len(cabecalho)] + \
           ["| " + " | ".join(str(c) for c in linha) + " |" for linha in linhas]


def relatorio(pasta_exec: Path, variante: str, modelo: str) -> tuple[dict[str, Any], str]:
    """Um diagnóstico por tarefa + relatório.md + resumo.jsonl (todas as repetições)."""
    registros = carregar_tarefas()
    api_tudo = [r for r in (_json_linhas(pasta_exec / "api.jsonl"))]
    por_rep: dict[str, list[dict[str, Any]]] = {}
    for rep in sorted(p for p in pasta_exec.iterdir() if p.is_dir() and p.name.startswith("r")):
        diags = []
        for pasta in sorted(p for p in rep.iterdir() if p.is_dir()):
            tarefa = pasta.name
            if tarefa not in registros:
                continue
            d = dg.diagnosticar(pasta, registro=registros[tarefa],
                                calibracao=calibracao_efetiva(tarefa),
                                api=[r for r in api_tudo if r.get("tarefa") == tarefa])
            d["gen"] = (_json(pasta / "evolucao.json") or {}).get("gen", 0)
            _escrever(pasta / "diagnostico.json", dg._sem_privado(d))
            diags.append(dg._sem_privado(d))
        if diags:
            _jsonl(rep / "resumo.jsonl", diags)
            por_rep[rep.name] = diags

    md: list[str] = [f"# Esteira local — {variante} · {modelo} · {pasta_exec.name}", ""]
    agg_geral: dict[str, Any] = {}
    if len(por_rep) > 1:
        md += ["## Por repetição", ""] + _tabela(
            ["repetição", "juiz", "harness", "julgáveis", "resolvidas"],
            [[rep, a["placar_juiz"], a["placar_harness"], a["julgaveis"], ", ".join(a["resolvidas"]) or "—"]
             for rep, diags in por_rep.items() for a in [dg.agregar(diags)]]) + [""]
        todas = [d for diags in por_rep.values() for d in diags]
        agg_geral = dg.agregar(todas)
        # pass@N: alguma repetição resolveu?
        por_tarefa: dict[str, list[bool]] = {}
        for diags in por_rep.values():
            for d in diags:
                por_tarefa.setdefault(d["tarefa"], []).append(bool(d["resolved_juiz"]))
        injulgaveis = set(agg_geral["injulgaveis"])
        md += [f"**Média por repetição:** {agg_geral['placar_juiz_julgaveis']} julgáveis · "
               f"**pass@{len(por_rep)}:** "
               f"{sum(1 for t, v in por_tarefa.items() if t not in injulgaveis and any(v))}/"
               f"{sum(1 for t in por_tarefa if t not in injulgaveis)}", ""]
    else:
        agg_geral = dg.agregar(next(iter(por_rep.values()), []))

    md += _secao_agregada(agg_geral)

    ev_eventos = _json_linhas(pasta_exec / "evolucao.jsonl")
    if ev_eventos:
        md += ["## Evolução dos prompts (--evoluir)", ""] + _tabela(
            ["gen", "motivada por", "arquivos", "justificativa"],
            [[e.get("gen"), ", ".join(e.get("tarefas_motivadoras") or []) or "—",
              ", ".join(e.get("arquivos") or []), (e.get("justificativa") or "")[:200]]
             for e in ev_eventos])
        md += ["", f"Submissão congelada pro Kaggle: `{pasta_exec / 'variante'}` "
                   f"(gen {ev_eventos[-1].get('gen')}; no harness oficial não há estado "
                   "entre tarefas — a evolução é otimização local).", ""]

    # ficha por tarefa (todas as repetições juntas)
    md += ["", "## Por tarefa", ""]
    for rep, diags in por_rep.items():
        md += [f"### {rep}", ""] + _tabela(
            ["tarefa", "gen", "juiz", "harness", "desfecho", "causa", "verificou?", "flags", "chamadas", "f2p", "s"],
            [[d["tarefa"], d.get("gen", 0), MARCA if d["resolved_juiz"] else "✗",
              (MARCA if d["resolved_harness"] else "✗") + ("*" if d["harness_explicacao"] else ""),
              d["desfecho"], d["causa"],
              {True: "sim", False: "não"}.get(d["verificou_apos_editar"], "—"),
              ", ".join(f for f in d["flags"] if not f.startswith(("checou_", "usou_", "criou_"))) or "—",
              f"{d['tool_calls']}/{d['max_tool_calls'] or '—'}",
              f"{len(d['f2p_feitos'])}/{len(d['f2p_feitos']) + len(d['f2p_faltando'])}" if d["julgavel"] is not False else "—",
              d["segundos_agente"]] for d in diags]) + [""]
    md += ["`*` = o harness reprovou e o juiz aprovou: " + "; ".join(
        f"{d['tarefa']}: {d['harness_explicacao']}" for diags in por_rep.values() for d in diags
        if d["harness_explicacao"]) or "nenhuma divergência desse tipo", ""]
    md += ["## Fichas (o que o agente disse ao terminar)", ""]
    for rep, diags in por_rep.items():
        for d in diags:
            md += [f"### {rep} · {d['tarefa']} — {'✓' if d['resolved_juiz'] else '✗ ' + d['desfecho']}"
                   f" ({d['causa']})", "",
                   f"- arquivos: {', '.join(d['arquivos_fez']) or '—'} (gold: {', '.join(d['arquivos_gold'])})",
                   f"- ambiente: import fiel={d['ambiente']['import_fiel']}, testes={d['ambiente']['testes_estado']}"
                   f" (falham no baseline: {d['ambiente']['testes_falham_no_baseline']})",
                   f"- erros de ferramenta: {', '.join(f'{k} ×{v}' for k, v in d['erros_ferramenta'].items()) or '—'}",
                   f"- mensagem final: {d['mensagem_final'][:400].replace(chr(10), ' ')}", ""]
    (pasta_exec / "relatorio.md").write_text("\n".join(md))
    return agg_geral, "\n".join(md)


def _json_linhas(p: Path) -> list[dict[str, Any]]:
    if not p.exists():
        return []
    saida = []
    for linha in p.read_text().splitlines():
        try:
            saida.append(json.loads(linha))
        except json.JSONDecodeError:
            continue
    return saida


def _jsonl(p: Path, dados: list[dict[str, Any]]) -> None:
    with p.open("w") as arq:
        for d in dados:
            arq.write(json.dumps(d, ensure_ascii=False) + "\n")


def _secao_agregada(a: dict[str, Any]) -> list[str]:
    md = ["## Placar", "",
          f"- **Juiz local (baseline vs patch): {a['placar_juiz_julgaveis']} julgáveis** "
          f"({a['placar_juiz']} no total)",
          f"- Exit-code do harness: {a['placar_harness']} — diverge do juiz em: "
          f"{', '.join(a['harness_vs_juiz_divergentes']) or 'nenhuma'}",
          f"- Resolvidas: {', '.join(a['resolvidas']) or '—'}",
          f"- Injulgáveis (o gold não passa no juiz local): {', '.join(a['injulgaveis']) or 'nenhuma'}",
          "", "## Desfecho do patch (juiz)", ""]
    md += _tabela(["desfecho", "n", "tarefas"],
                  [[k, v, ", ".join(a["tarefas_por_desfecho"].get(k, []))]
                   for k, v in a["desfechos"].items()])
    md += ["", "## Por que o agente parou", ""] + _tabela(["causa", "n"],
                                                           [[k, v] for k, v in a["causas"].items()])
    md += ["", "## Comportamento (flags)", ""] + _tabela(["flag", "n"], [[k, v] for k, v in a["flags"].items()])
    md += ["", "## Erros de ferramenta", ""] + (_tabela(["ferramenta:erro", "n"], [[k, v] for k, v in a["erros_ferramenta"].items()])
                                               if a["erros_ferramenta"] else ["nenhum"])
    md += ["", "## A verificação compensa? (hipótese test-driven)", "",
           f"- editou e verificou antes de entregar: {a['verificou_vs_nao']['verificou_apos_editar']}",
           f"- editou e NÃO verificou: {a['verificou_vs_nao']['nao_verificou']}", "",
           "## API (GLM)", "",
           f"- {a['chamadas_api']} chamadas, {a['erros_api']} com erro; "
           f"{a['tokens_entrada']:,} tokens de entrada, {a['tokens_saida']:,} de saída".replace(",", "."), ""]
    return md


# ------------------------------------------------------------------ rodar ---
def cmd_rodar(args: argparse.Namespace) -> None:
    submissao = resolver_variante(args.variante)
    tarefas = args.tarefas or tarefas_com_snapshot()
    if not tarefas:
        raise SystemExit("nenhuma tarefa com snapshot local em data-tests/snapshots")
    env = api_esteira.carregar_env(RAIZ / ".env")
    chave = api_esteira.chave_glm(env)

    from worker_tarefa import max_tokens_da_variante

    if args.execucao:                       # retoma a MESMA execução
        pasta_exec = Path(args.execucao)
        if not pasta_exec.is_dir():
            raise SystemExit(f"--execucao não existe: {pasta_exec}")
    else:
        estampa = datetime.now().strftime("%Y%m%d_%H%M%S")
        nome_exec = f"{estampa}_{args.variante.replace('/', '_')}" + (f"_{args.nome}" if args.nome else "")
        pasta_exec = RESULTADOS / nome_exec
        pasta_exec.mkdir(parents=True, exist_ok=False)
    log(f"execução: {pasta_exec} ({'retomada' if args.execucao else 'nova'}, {args.paralelo} agente(s) em paralelo)")

    # 1) pré-voo — nada roda se a API não responder
    pre = api_esteira.preflight(args.base_url, chave, args.modelo, max_tokens_da_variante(submissao))
    _escrever(pasta_exec / "preflight.json", pre)
    log(f"pré-voo: {'OK' if pre['ok'] else 'FALHOU'} — {json.dumps(pre, ensure_ascii=False)[:240]}")
    if not pre["ok"]:
        raise SystemExit("API fora do ar: nenhuma tarefa foi iniciada.")

    _escrever(pasta_exec / "execucao.json", {
        "variante": args.variante, "submissao": str(submissao), "modelo": args.modelo,
        "base_url": args.base_url, "tarefas": tarefas, "repeticoes": args.repeticoes,
        "import_fiel": not args.sem_import_fiel, "juiz_hash": juiz_hash(),
        "evoluir": bool(args.evoluir)})

    # 2b) evolução dos prompts: a variante de trabalho é uma CÓPIA dentro da
    #     execução (a original nunca muda); o gen 0 é arquivado como baseline.
    submissao_efetiva = submissao
    if args.evoluir:
        submissao_efetiva = ev.preparar(pasta_exec, submissao)
        log(f"evolução ligada: trabalho em {submissao_efetiva} (gen {ev.gen_atual(pasta_exec)}; "
            "a variante original não é alterada)")

    # 2) calibração do juiz (em cache; refaz quando o juiz muda). Onde o gold
    #    reprova, monta um ambiente de testes próprio da tarefa e recalibra.
    log("calibração do juiz (o gold precisa ser aprovado)…")
    calibracoes = calibrar_painel(tarefas, com_overlay=not args.sem_overlay, forcar=args.recalibrar)
    inj = [t for t, c in calibracoes.items() if not c.get("resolved")]
    log(f"calibração: {len(tarefas) - len(inj)}/{len(tarefas)} julgáveis"
        + (f"; INJULGÁVEIS: {', '.join(inj)}" if inj else ""))
    _escrever(pasta_exec / "calibracao_resumo.json", {
        t: {"resolved": c.get("resolved"), "erro": c.get("erro"), "segundos": c.get("segundos"),
            "overlay": bool(c.get("overlay")), "fail_to_pass": c.get("fail_to_pass")}
        for t, c in calibracoes.items()})

    # 3) tarefas em paralelo: cada worker faz agente (worker) -> juiz -> diagnóstico.
    #    O juiz compartilha venv POR REPOSITÓRIO, então tarefas do mesmo repo
    #    passam por um lock; repos diferentes julgam ao mesmo tempo.
    trava_relatorio = threading.Lock()
    trava_evolucao = threading.Lock()
    trava_repo: dict[str, threading.Lock] = {}
    trava_repo_guarda = threading.Lock()

    def lock_de(repo: str) -> threading.Lock:
        with trava_repo_guarda:
            return trava_repo.setdefault(repo, threading.Lock())

    def uma_tarefa(k: int, tarefa: str) -> str:
        pasta_rep = pasta_exec / f"r{k}"
        pasta_rep.mkdir(exist_ok=True)
        pasta_t = pasta_rep / tarefa
        if _tarefa_completa(pasta_t):
            return f"{tarefa}: já feita"
        if proxy.disjuntor_aberto:
            return f"{tarefa}: pulada (disjuntor aberto)"
        proxy.tarefa_atual = tarefa
        t0 = time.time()
        log(f"[r{k}] {tarefa}: agente…")
        pasta_sbx = Path(tempfile.mkdtemp(prefix="esteira_sbx_"))
        orc = _orcamento(submissao)
        teto = orc["max_time_minutes"] * 60 + 900
        if args.evoluir:      # proveniência: qual geração de prompts a tarefa viu
            ev.registrar_tarefa(pasta_t, ev.gen_atual(pasta_exec), submissao_efetiva / "prompts")
        cmd = [sys.executable, str(AQUI / "worker_tarefa.py"), "--tarefa", tarefa,
               "--submissao", str(submissao_efetiva), "--saida", str(pasta_t), "--api-base", proxy.base,
               "--modelo-servido", args.modelo, "--pasta-sandbox", str(pasta_sbx)]
        if args.sem_import_fiel:
            cmd.append("--sem-import-fiel")
        overlay = overlay_da_tarefa(tarefa)
        if overlay:
            cmd += ["--overlay", str(overlay)]
        rc, motivo = _rodar_filho(cmd, pasta_rep / "logs" / f"{tarefa}.log", teto_s=teto,
                                  vigiar=lambda: proxy.disjuntor_aberto)
        shutil.rmtree(pasta_sbx, ignore_errors=True)
        if motivo == "disjuntor":
            return f"{tarefa}: interrompida (disjuntor aberto)"
        if motivo or rc != 0:
            log(f"[r{k}] {tarefa}: worker {motivo or f'rc={rc}'} (sem resultado válido)")
        else:
            res = _json(pasta_t / "resultado.json") or {}
            h = res.get("harness") or {}
            amb = res.get("ambiente") or {}
            log(f"[r{k}] {tarefa}: harness patch={h.get('agent_patch_size', 0)} B, exit={h.get('test_exit_code')}, "
                f"chamadas={h.get('tool_calls')}, {h.get('duration_seconds', 0):.0f}s"
                + (f", ERRO: {str(h.get('error'))[:110]}" if h.get("error") else "")
                + f" | import fiel={amb.get('import_fiel')}, testes={amb.get('testes', {}).get('estado')}"
                + (f" (overlay {'ok' if amb.get('overlay_na_frente') else 'FORA DE ORDEM'})"
                   if amb.get("overlay") else ""))
        if (_json(pasta_t / "resultado.json") or {}).get("harness"):
            with lock_de(calibracoes[tarefa].get("repo") or tarefa.rsplit("_", 1)[0]):
                log(f"[r{k}] {tarefa}: juiz…")
                v = julgar(pasta_t, tarefa, overlay=overlay)
                log(f"[r{k}] {tarefa}: juiz {'RESOLVIDA' if v.get('resolved') else 'não resolvida'}"
                    + (f" ({str(v.get('erro'))[:100]})" if v.get("erro") else "")
                    + f" · {time.time() - t0:.0f}s no total")
        with trava_relatorio:
            try:
                relatorio(pasta_exec, args.variante, args.modelo)
            except Exception as exc:  # noqa: BLE001
                log(f"    (relatório parcial falhou: {type(exc).__name__}: {exc})")
        if args.evoluir and not proxy.disjuntor_aberto:
            # o treinador roda DEPOIS do relatório (que grava o diagnostico.json
            # de todas as tarefas feitas) e sob lock — uma geração por vez
            with trava_evolucao:
                try:
                    evento = ev.talvez_evoluir(pasta_exec, base_proxy=proxy.base,
                                               modelo=args.modelo, sempre=args.evoluir_sempre,
                                               com_skills=args.evoluir_skills, log=log)
                except Exception as exc:  # noqa: BLE001 — evolução nunca derruba a esteira
                    log(f"    (evolução falhou: {type(exc).__name__}: {exc})")
                else:
                    if evento:
                        resumo = ", ".join(evento["arquivos"] + evento["skill_updates"]
                                           + [f"skill nova: {n}" for n in evento["skills_novas"]])
                        log(f"[evolução] gen {evento['gen']}: {resumo} — "
                            f"{evento['justificativa'][:110]}")
        return tarefa

    parar = False
    from concurrent.futures import ThreadPoolExecutor, as_completed

    with api_esteira.ProxyAPI(args.base_url, chave, modelo=args.modelo,
                              log=pasta_exec / "api.jsonl") as proxy:
        log(f"proxy: {proxy.base} -> {args.base_url} ({args.modelo})")
        fila = [(k, t) for k in range(1, args.repeticoes + 1) for t in tarefas]
        with ThreadPoolExecutor(max_workers=max(1, args.paralelo)) as ex:
            futuros = {ex.submit(uma_tarefa, k, t): (k, t) for k, t in fila}
            for fut in as_completed(futuros):
                try:
                    resultado_t = fut.result()
                    log(f"    ok: {resultado_t}")
                except Exception as exc:  # noqa: BLE001
                    log(f"    falha em {futuros[fut]}: {type(exc).__name__}: {exc}")
                if proxy.disjuntor_aberto:
                    parar = True
                    for f2 in futuros:
                        f2.cancel()
                    break

    agg, _ = relatorio(pasta_exec, args.variante, args.modelo)
    log(f"FIM: juiz {agg['placar_juiz_julgaveis']} julgáveis · harness {agg['placar_harness']} · "
        f"desfechos {agg['desfechos']}")
    log(f"relatório: {pasta_exec / 'relatorio.md'}")


def _tarefa_completa(pasta: Path) -> bool:
    """Resultado do worker existe e, se há patch para julgar, o juiz já rodou."""
    res = _json(pasta / "resultado.json")
    if res is None:
        return False
    if not res.get("harness"):
        return True                      # o worker morreu: não há o que julgar
    return (pasta / "veredito.json").exists()


def _orcamento(submissao: Path) -> dict[str, Any]:
    from worker_tarefa import budget_da_variante

    return budget_da_variante(submissao)


# --------------------------------------------------------------- CLI ---
def cmd_comparar(args: argparse.Namespace) -> str:
    """Placar lado a lado de duas execuções (ex.: congelado × treinado)."""
    def _diags_da(pasta: Path) -> list[dict[str, Any]]:
        diags = []
        for arquivo in sorted(pasta.glob("r*/*/diagnostico.json")):
            try:
                d = json.loads(arquivo.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(d, dict) and d.get("tarefa"):
                diags.append(d)
        return diags

    def _marca(res: bool | None) -> str:
        return {True: MARCA, False: "✗", None: "—"}.get(res, "—")

    a, b = _diags_da(Path(args.a)), _diags_da(Path(args.b))
    if not a or not b:
        raise SystemExit(f"execução sem diagnósticos: {args.a if not a else args.b} "
                         "(rode `relatar --execucao <pasta>` antes)")
    ag, bg = dg.agregar(a), dg.agregar(b)
    md = [f"# Congelado ({Path(args.a).name}) × Treinado ({Path(args.b).name})", "",
          f"- juiz julgáveis: **{ag['placar_juiz_julgaveis']}** × **{bg['placar_juiz_julgaveis']}**",
          f"- harness: {ag['placar_harness']} × {bg['placar_harness']}",
          f"- desfechos A: {ag['desfechos']}",
          f"- desfechos B: {bg['desfechos']}", "",
          "## Tarefa a tarefa (juiz)", ""]
    por_tarefa_a = {d["tarefa"]: d for d in a}
    por_tarefa_b = {d["tarefa"]: d for d in b}
    linhas = [[t, _marca(por_tarefa_a[t].get("resolved_juiz")),
               _marca(por_tarefa_b[t].get("resolved_juiz")),
               f"{por_tarefa_b[t].get('gen', 0)}",
               por_tarefa_b[t].get("desfecho", "—")]
              for t in sorted(set(por_tarefa_a) | set(por_tarefa_b))]
    md += _tabela(["tarefa", "A", "B", "gen B", "desfecho B"], linhas)
    eventos = _json_linhas(Path(args.b) / "evolucao.jsonl")
    if eventos:
        md += ["", "## Gerações do braço treinado", ""] + _tabela(
            ["gen", "motivada por", "mudanças", "justificativa"],
            [[e.get("gen"), ", ".join(e.get("tarefas_motivadoras") or []) or "—",
              ", ".join(e.get("arquivos") + e.get("skill_updates", [])
                        + [f"+skill:{n}" for n in e.get("skills_novas", [])]) or "—",
              (e.get("justificativa") or "")[:160]] for e in eventos])
    print("\n".join(md))
    return "\n".join(md)


def main() -> None:
    ap = argparse.ArgumentParser(description="Esteira local: submissão real x harness oficial x GLM")
    sub = ap.add_subparsers(dest="comando", required=True)

    r = sub.add_parser("rodar", help="pré-voo -> calibração -> agente -> juiz -> diagnóstico")
    r.add_argument("--variante", required=True, help="pasta da submissão ou nome em gate/variantes (v6, v8…)")
    r.add_argument("--tarefas", nargs="*", help="instance_ids (padrão: todas com snapshot local)")
    r.add_argument("--repeticoes", type=int, default=1)
    r.add_argument("--paralelo", type=int, default=3, help="agentes simultâneos (juiz sempre 1 por repo)")
    r.add_argument("--execucao", help="pasta de execução existente para RETOMAR")
    r.add_argument("--nome", help="sufixo do nome da execução")
    r.add_argument("--modelo", default=api_esteira.MODELO_PADRAO)
    r.add_argument("--base-url", default=api_esteira.BASE_URL_PADRAO)
    r.add_argument("--sem-import-fiel", action="store_true", help="reproduz o sandbox antigo (bug do import)")
    r.add_argument("--sem-overlay", action="store_true",
                   help="não monta ambiente de testes próprio onde o juiz não aprova o gold")
    r.add_argument("--recalibrar", action="store_true")
    r.add_argument("--sem-retomar", dest="retomar", action="store_false")
    r.add_argument("--evoluir", action="store_true",
                   help="após cada tarefa julgada, o modelo pode reescrever os prompts da CÓPIA "
                        "local da variante (evolucao.py; a variante original nunca muda)")
    r.add_argument("--evoluir-sempre", action="store_true",
                   help="tenta evoluir após TODA tarefa julgada (padrão: só quando há falha nova)")
    r.add_argument("--evoluir-skills", action="store_true",
                   help="com --evoluir: o treinador também pode atualizar scripts de skills "
                        "existentes e criar UMA skill nova por geração (validada por ast)")
    r.set_defaults(fn=cmd_rodar)

    c = sub.add_parser("calibrar-uma", help="(interno) juiz(gold) de uma tarefa")
    c.add_argument("--tarefa", required=True)
    c.add_argument("--overlay")
    c.set_defaults(fn=cmd_calibrar_uma)

    j = sub.add_parser("julgar-uma", help="(interno) juiz no patch de uma tarefa")
    j.add_argument("--pasta", required=True)
    j.add_argument("--tarefa", required=True)
    j.add_argument("--overlay")
    j.set_defaults(fn=lambda a: _escrever(Path(a.pasta) / "veredito.json", julgar_uma(
        Path(a.pasta), a.tarefa, Path(a.overlay) if a.overlay else None)))

    k = sub.add_parser("calibrar", help="só a calibração do painel (sem gastar API)")
    k.add_argument("--tarefas", nargs="*")
    k.add_argument("--sem-overlay", action="store_true")
    k.add_argument("--forcar", action="store_true")
    k.set_defaults(fn=lambda a: calibrar_painel(a.tarefas or tarefas_com_snapshot(),
                                                com_overlay=not a.sem_overlay, forcar=a.forcar))

    g = sub.add_parser("relatar", help="re-julga o que faltar e refaz diagnóstico + relatório")
    g.add_argument("--execucao", required=True)
    g.add_argument("--variante", default="?")
    g.add_argument("--modelo", default=api_esteira.MODELO_PADRAO)
    g.add_argument("--forcar-juiz", action="store_true")
    g.set_defaults(fn=cmd_relatar)

    t = sub.add_parser("tarefa", help="linha do tempo de uma tarefa em texto plano")
    t.add_argument("--execucao", required=True)
    t.add_argument("--repeticao", default="r1")
    t.add_argument("--tarefa", required=True)
    t.set_defaults(fn=lambda a: print(dg.linha_do_tempo(Path(a.execucao) / a.repeticao / a.tarefa)))

    p = sub.add_parser("preflight", help="testa a API da GLM")
    p.add_argument("--modelo", default=api_esteira.MODELO_PADRAO)
    p.add_argument("--base-url", default=api_esteira.BASE_URL_PADRAO)
    p.set_defaults(fn=lambda a: print(json.dumps(api_esteira.preflight(
        a.base_url, api_esteira.chave_glm(api_esteira.carregar_env(RAIZ / ".env")), a.modelo), indent=2)))

    cp = sub.add_parser("comparar", help="placar lado a lado: congelado × treinado")
    cp.add_argument("--a", required=True, help="pasta da execução A (ex.: congelado)")
    cp.add_argument("--b", required=True, help="pasta da execução B (ex.: treinado)")
    cp.set_defaults(fn=cmd_comparar)

    args = ap.parse_args()
    args.fn(args)


def cmd_calibrar_uma(args: argparse.Namespace) -> None:
    overlay = Path(args.overlay) if args.overlay else None
    arquivo = _arquivo_calibracao(args.tarefa)
    dados = _json(arquivo) or {}
    dados["com_overlay" if overlay else "sem_overlay"] = calibrar_uma(args.tarefa, overlay)
    _escrever(arquivo, dados)


def cmd_relatar(args: argparse.Namespace) -> None:
    pasta_exec = Path(args.execucao)
    registros = carregar_tarefas()
    for rep in sorted(p for p in pasta_exec.iterdir() if p.is_dir() and p.name.startswith("r")):
        for pasta in sorted(p for p in rep.iterdir() if p.is_dir()):
            if pasta.name in registros and (_json(pasta / "resultado.json") or {}).get("harness"):
                julgar(pasta, pasta.name, overlay=overlay_da_tarefa(pasta.name), forcar=args.forcar_juiz)
    agg, _ = relatorio(pasta_exec, args.variante, args.modelo)
    log(f"juiz {agg['placar_juiz_julgaveis']} julgáveis · harness {agg['placar_harness']} · {pasta_exec / 'relatorio.md'}")


if __name__ == "__main__":
    main()
