#!/usr/bin/env python3
"""Gera um relatorio de DIAGNOSTICO por tarefa: o que o harness fez de errado.

Alem da taxonomia do analisar_traces.py, este script cruza:
  - trace ATIF (passos, chamadas, mensagens)          -> o agente tentou...
  - resultado.json (veredito baseline vs patch)        -> ...e o patch valeu?
  - resultado.json (verificacao_erro / pytest_saida)   -> ...por que falhou?

Saidas por tarefa (em <pasta>/diagnostico/):
  diagnostico_<task>.json  (estruturado, com a lista de problemas G1..G8)
E no fim imprime um resumo agregado por gargalo.

Uso:
  ./.venv/bin/python src/diagnosticar_harness.py artefatos/avaliacao
  ./.venv/bin/python src/diagnosticar_harness.py artefatos/gate/20261120_222047/v3_nova
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

# Gargalos do GARGALOS_HARNESS.md (usados para classificar cada problema achado)
GARGALOS = {
    "G1": "edicao falha (indentacao/ancora/FileEditError)",
    "G2": "patch vazio ou submit sem edicao",
    "G3": "travou/pergunta/repetiu chamadas",
    "G4": "orcamento: editou tarde ou acabou o tempo",
    "G5": "docs_src/fastapi nao reconhecido (busca vazia)",
    "G6": "erro de ambiente/verifier (symlink, deps, exit code)",
    "G7": "parser/tool call malformado",
}

PERGUNTAS = ("could you provide", "please provide", "can you", "could you tell",
             "do you want", "should i proceed")


def classificar(trace: dict, resultado: dict, patch_bytes_tr: int | None = None,
                resolved: bool | None = None) -> list[dict]:
    """Devolve a lista de problemas diagnosticos de uma tarefa.

    `patch_bytes_tr` / `resolved`: fonte confiavel (task_results.jsonl do fluxo
    avaliacao). Quando presentes, prevalecem sobre `resultado` (resultado.json do
    fluxo opencode, que nem sempre existe nessa pasta).
    """
    problemas: list[dict] = []

    def add(gid: str, detalhe: str, severidade: str = "media") -> None:
        problemas.append({"gargalo": gid, "descricao": GARGALOS.get(gid, gid),
                          "detalhe": detalhe[:300], "severidade": severidade})

    passos = trace.get("steps", [])
    chamadas = []
    erros_ferramenta = []
    mensagens_agente = []
    for p in passos:
        if p.get("source") == "agent" and isinstance(p.get("message"), str):
            mensagens_agente.append(p["message"])
        for tc in p.get("tool_calls", []):
            chamadas.append(tc)
        obs = p.get("observation") or {}
        if isinstance(obs, dict) and obs.get("status") == "error":
            erros_ferramenta.append(str(obs.get("error_type", "")) + ": " +
                                    str(obs.get("error_message", ""))[:180])

    nomes = [c.get("function_name", "") for c in chamadas]
    edit_idx = [i for i, n in enumerate(nomes) if n in ("edit_file", "write_file")]
    submeteu = "submit_patch" in nomes
    if patch_bytes_tr is not None:
        patch_bytes = int(patch_bytes_tr)
    else:
        patch_bytes = int(resultado.get("patch_bytes") or 0)

    # G2: patch vazio (nenhuma alteracao no final)
    if patch_bytes == 0:
        add("G2", f"patch final 0 bytes; chamadas={len(chamadas)}; editou={bool(edit_idx)}; "
                  f"submeteu={submeteu}", "alta")

    # G2: submeteu com patch vazio
    if submeteu and patch_bytes == 0:
        add("G2", "chamou submit_patch com patch ainda vazio", "alta")

    # G1: patch existe mas nao resolveu (edicao tecnicamente ok, semantica errada/incompleta)
    #     ou erros explicitos de edit_file
    edit_erros = [e for e in erros_ferramenta if "FileEditError" in e]
    if edit_erros:
        add("G1", f"{len(edit_erros)} falha(s) de edit_file: {edit_erros[0]}", "alta")
    if patch_bytes > 0 and resolved is False:
        add("G1", f"patch {patch_bytes}B aplicado mas nao resolveu (semantica "
                  f"incompleta/errada vs testes ocultos)", "alta")

    # G3: repeticao de chamadas identicas
    vistos = Counter()
    for c in chamadas:
        chave = c.get("function_name", "") + json.dumps(c.get("arguments", {}), sort_keys=True)
        vistos[chave] += 1
    repetidas = sum(v - 1 for v in vistos.values() if v > 1)
    if repetidas >= 2:
        add("G3", f"{repetidas} chamada(s) repetida(s) com mesmos argumentos", "media")

    # G3: perguntou ao usuario
    if any(any(q in m.lower() for q in PERGUNTAS) for m in mensagens_agente):
        add("G3", "mensagem com pergunta ao usuario (nao ha humano)", "media")

    # G4: editou tarde / sem editar
    if edit_idx and edit_idx[0] >= 15:
        add("G4", f"primeira edicao na chamada {edit_idx[0] + 1} (meta: ate a 15)", "media")
    if not edit_idx and patch_bytes > 0:
        add("G4", "patch existe mas nenhuma chamada de edicao registrada (fallback do diff?)", "baixa")

    # G4: terminou sem submit_patch
    if patch_bytes > 0 and not submeteu:
        add("G4", "terminou sem submit_patch (foi salvo pelo fallback do diff)", "baixa")

    # G5: buscas vazias em repos fastapi/docs
    repo = str(trace.get("repo", "") or resultado.get("repo", ""))
    grep_vazios = 0
    for c in chamadas:
        if c.get("function_name") in ("run_command", "shell"):
            cmd = json.dumps(c.get("arguments", {}))
            if ("grep" in cmd or "ls " in cmd) and any(
                    o.get("status") == "error" or not str(o.get("content", "")).strip()
                    for o in [c.get("observation") or {}]):
                grep_vazios += 1
    if "fastapi" in repo.lower() and patch_bytes == 0 and grep_vazios >= 2:
        add("G5", f"{grep_vazios} busca(s) vazia(s) em tarefa fastapi/docs_src", "media")

    # G6: erro de ambiente (symlink, deps, exit code)
    verr = str(resultado.get("verificacao_erro") or "")
    if verr and ("not a normal file" in verr or "ModuleNotFoundError" in verr
                 or "no such file" in verr.lower()):
        add("G6", f"erro de ambiente na verificacao: {verr}", "baixa")

    # G7: tool call malformado
    if any("ToolError" in e or "malformed" in e.lower() or "invalid" in e.lower()
           for e in erros_ferramenta):
        add("G7", "chamada de ferramenta malformada (parser)", "alta")

    if not problemas:
        add("OK", "nenhum padrao de falha detectado neste trace", "ok")
    return problemas


def diagnosticar(pasta: Path) -> dict:
    traces = sorted((pasta / "traces").glob("trace_*.json")) if (pasta / "traces").is_dir() else []
    if not traces:
        # formato gate: <variante>/<task>/traces
        traces = sorted(pasta.glob("*/traces/trace_*.json"))
    saida: dict = {"pasta": str(pasta), "tarefas": {}}
    agregado: Counter = Counter()
    for arq in traces:
        task_id = arq.stem.replace("trace_", "")
        t_pasta = arq.parent.parent
        trace = json.loads(arq.read_text())

        # fonte confiavel (fluxo avaliacao): task_results.jsonl
        patch_bytes = None
        resolved = None
        tr = t_pasta / "task_results.jsonl"
        if tr.exists():
            try:
                linhas = [json.loads(l) for l in tr.read_text().splitlines() if l.strip()]
                if linhas:
                    d = linhas[-1]
                    patch_bytes = d.get("agent_patch_size")
                    resolved = d.get("resolved")
            except Exception:
                pass

        resultado = {}
        rj = t_pasta / "resultado.json"
        if rj.exists():
            try:
                resultado = json.loads(rj.read_text())
            except Exception:
                pass
        if resolved is None and "pytest_ok" in resultado:
            resolved = bool(resultado.get("pytest_ok"))
        problemas = classificar(trace, resultado, patch_bytes_tr=patch_bytes, resolved=resolved)
        (t_pasta / "diagnostico").mkdir(exist_ok=True)
        (t_pasta / "diagnostico" / f"diagnostico_{task_id}.json").write_text(
            json.dumps({"task": task_id, "problemas": problemas}, indent=2, ensure_ascii=False))
        saida["tarefas"][task_id] = problemas
        for p in problemas:
            agregado[p["gargalo"]] += 1
    saida["agregado"] = dict(agregado)
    return saida


def main() -> None:
    pasta = Path(sys.argv[1] if len(sys.argv) > 1 else "experimentos/comum/artefatos/avaliacao")
    saida = diagnosticar(pasta)
    out = pasta / "diagnostico_harness.json"
    out.write_text(json.dumps(saida, indent=2, ensure_ascii=False))
    print(f"=== diagnostico de {pasta} ===")
    print(f"tarefas analisadas: {len(saida['tarefas'])}")
    print("\n=== problemas por gargalo ===")
    for gid, n in sorted(saida["agregado"].items(), key=lambda kv: -kv[1]):
        print(f"  {gid}: {n}x  {GARGALOS.get(gid, '')}")
    print(f"\nrelatorio: {out}")


if __name__ == "__main__":
    main()
