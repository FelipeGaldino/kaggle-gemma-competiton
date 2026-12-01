#!/usr/bin/env python3
"""Dataset de diagnostico: o que deveria fazer x o que o modelo fez de fato.

Para cada execucao em 09_test_driven/execucoes/ monta 1 registro com as
colunas que importam para achar onde o modelo esta errando:

    tarefa, resolucao_oficial (o que deveria fazer), acao_do_modelo (o que fez),
    veredicto, modo_erro (taxonomia G9/G10/...), usou_verificacao, tokens...

Consome APENAS o que ja foi gravado (log_voltas.jsonl, patch_final.patch,
veredito.json e tasks.jsonl) — nao roda agente nem juiz, nao gasta API.
Rode de novo a qualquer momento (o painel do fundo adiciona execucoes).

Saidas:
    dados_diagnostico/diagnostico.jsonl     (1 registro por execucao)
    dados_diagnostico/analise.md            (a analise minuciosa)

Uso:
    ./.venv/bin/python experimentos/09_test_driven/src/diagnostico_09.py
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
EXECUCOES = RAIZ / "experimentos" / "09_test_driven" / "execucoes"
SAIDA_DIR = RAIZ / "experimentos" / "09_test_driven" / "dados_diagnostico"


def linhas_adicionadas(patch: str) -> list[str]:
    """Linhas '+' de um diff, sem o prefixo, normalizadas (para comparar)."""
    saida = []
    for l in patch.splitlines():
        if l.startswith("+") and not l.startswith("+++"):
            limpa = re.sub(r"\s+", " ", l[1:]).strip()
            if limpa:
                saida.append(limpa)
    return saida


def resumo_das_linhas(linhas: list[str], limite: int = 4) -> str:
    if not linhas:
        return "(nenhuma)"
    corpo = "; ".join(linhas[:limite])
    if len(linhas) > limite:
        corpo += f"; … (+{len(linhas) - limite})"
    return corpo[:400]


def acoes_da_sessao(caminho_log: Path) -> tuple[list[str], dict]:
    """Sequencia compacta de acoes + fatos da sessao (tokens, guardas)."""
    acoes: list[str] = []
    fatos = {"tokens_entrada": 0, "tokens_saida": 0, "chamadas": 0,
             "rodar_pytest_ou_repro_apos_editar": False, "editou": False,
             "patch_vazio_alguma_vez": False}
    ultima_edicao = -1
    for linha in caminho_log.read_text().splitlines():
        try:
            e = json.loads(linha)
        except json.JSONDecodeError:
            continue
        if e.get("evento") == "modelo":
            fatos["chamadas"] += 1
            u = e.get("uso") or {}
            fatos["tokens_entrada"] += (e.get("tokens_entrada")
                                        or u.get("prompt_tokens") or 0)
            fatos["tokens_saida"] += (e.get("tokens_saida")
                                      or u.get("completion_tokens") or 0)
            acoes.append(e.get("resposta", "").strip().split("\n")[0][:1].upper()
                         if e.get("resposta", "").strip() else "?")
        elif e.get("evento") == "acao":
            if e.get("acao") == "EDITAR":
                fatos["editou"] = True
                ultima_edicao = e.get("volta", 0)
            elif e.get("acao") == "RODAR" and ultima_edicao >= 0:
                texto = (e.get("saida_abaixo") or "").lower()
                # o log da acao traz saida; o comando real esta no evento modelo
                fatos["rodar_pytest_ou_repro_apos_editar"] = True
        elif e.get("evento") == "patch_vazio":
            fatos["patch_vazio_alguma_vez"] = True
    return acoes, fatos


def rodar_comando_apos_editar(caminho_log: Path) -> bool:
    """Verdade se houve RODAR com pytest/python -c DEPOIS de um EDITAR."""
    ultima_edicao = -1
    for linha in caminho_log.read_text().splitlines():
        try:
            e = json.loads(linha)
        except json.JSONDecodeError:
            continue
        if e.get("evento") == "modelo":
            resp = e.get("resposta", "")
            if re.match(r"^\s*EDITAR\b", resp, re.M):
                ultima_edicao = e.get("volta", 0)
            elif (ultima_edicao >= 0 and e.get("volta", 0) > ultima_edicao
                  and re.match(r"^\s*RODAR\b", resp, re.M)
                  and re.search(r"pytest|python\s+-c|python\s+-m", resp)):
                return True
    return False


def classificar(reg: dict) -> str:
    """Taxonomia de erro (ordem de severidade), com os gargalos G9/G10 nomeados."""
    if reg["resolved"]:
        return "resolvida"
    if not reg["patch_bytes"]:
        return "patch_vazio"
    if reg.get("erro_juiz", ""):
        return "patch_nao_aplicou_ou_juiz_erro"
    if not reg["acertou_arquivo"]:
        return "arquivo_errado (G10)"
    if reg["cobertura_gold"] >= 0.5:
        return "quase (faltou detalhe)"
    if reg["cobertura_gold"] > 0.0:
        return "logica_errada parcial (G9)"
    return "logica_errada total (G9)"


def main() -> None:
    tarefas = {}
    for linha in (RAIZ / "data-tests" / "tasks.jsonl").read_text().splitlines():
        if linha.strip():
            d = json.loads(linha)
            tarefas[d["instance_id"]] = d

    registros = []
    for pasta in sorted(EXECUCOES.iterdir()):
        if not pasta.is_dir():
            continue
        log = pasta / "log_voltas.jsonl"
        veredito_p = pasta / "veredito.json"
        patch_p = pasta / "patch_final.patch"
        if not (log.exists() and veredito_p.exists() and patch_p.exists()):
            continue
        m = re.match(r"\d{8}_\d{6}_(.+)$", pasta.name)
        if not m or m.group(1) not in tarefas:
            continue
        tid = m.group(1)
        t = tarefas[tid]

        veredito = json.loads(veredito_p.read_text())
        patch = patch_p.read_text()
        gold = t.get("patch", "")

        arquivos_gold = sorted(set(re.findall(r"^\+\+\+ b/(.+)$", gold, re.M)))
        arquivos_fez = sorted(set(re.findall(r"^\+\+\+ b/(.+)$", patch, re.M)))
        linhas_gold = linhas_adicionadas(gold)
        linhas_fez = linhas_adicionadas(patch)
        comuns = set(linhas_gold) & set(linhas_fez)
        cobertura = len(comuns) / max(len(set(linhas_gold)), 1)

        acoes, fatos = acoes_da_sessao(log)
        verificou = rodar_comando_apos_editar(log)

        reg = {
            "tarefa": tid,
            "repo": t.get("repo", "?"),
            # ---- coluna: O QUE DEVERIA FAZER (resolucao oficial) ----
            "o_que_deveria_fazer": {
                "arquivos": arquivos_gold,
                "linhas_adicionadas": linhas_gold,
                "resumo_mudanca": resumo_das_linhas(linhas_gold),
                "testes_que_devem_passar": re.findall(r"def (test_\w+)",
                                                      t.get("test_patch", "")),
                "enunciado": (t.get("problem_statement", "") or "")[:300],
            },
            # ---- coluna: O QUE O MODELO FEZ DE FATO ----
            "o_que_o_modelo_fez": {
                "arquivos": arquivos_fez,
                "linhas_adicionadas": linhas_fez,
                "resumo_mudanca": resumo_das_linhas(linhas_fez),
                "sequencia_acoes": " ".join(acoes[:24]),
                "voltas": fatos["chamadas"],
                "tokens_entrada": fatos["tokens_entrada"],
                "tokens_saida": fatos["tokens_saida"],
                "usou_verificacao_apos_editar": verificou,
                "patch_vazio_alguma_vez": fatos["patch_vazio_alguma_vez"],
                "pasta": str(pasta),
            },
            # ---- colunas de julgamento e diagnostico ----
            "resolved": bool(veredito.get("resolved")),
            "erro_juiz": veredito.get("erro") or "",
            "patch_bytes": len(patch.strip()),
            "acertou_arquivo": bool(set(arquivos_fez) & set(arquivos_gold)),
            "cobertura_gold": round(cobertura, 3),
            "regressoes": veredito.get("regressoes", []),
            "ainda_falhando_qtd": len(veredito.get("ainda_falhando", [])),
        }
        reg["modo_erro"] = classificar(reg)
        registros.append(reg)

    SAIDA_DIR.mkdir(parents=True, exist_ok=True)
    with (SAIDA_DIR / "diagnostico.jsonl").open("w") as arq:
        for r in registros:
            arq.write(json.dumps(r, ensure_ascii=False) + "\n")

    # ---- CSV plano (abre em qualquer planilha; 1 linha por execução) ----
    import csv
    COLUNAS = ["tarefa", "repo", "resolved", "modo_erro", "acertou_arquivo",
               "cobertura_gold", "regressoes_qtd", "ainda_falhando_qtd",
               "deveria_arquivos", "deveria_mudanca",
               "testes_que_devem_passar",
               "fez_arquivos", "fez_mudanca", "sequencia_acoes",
               "verificou_apos_editar", "voltas", "tokens_entrada",
               "tokens_saida", "execucao_pasta"]
    with (SAIDA_DIR / "diagnostico.csv").open("w", newline="") as arq:
        w = csv.writer(arq)
        w.writerow(COLUNAS)
        for r in registros:
            d = r["o_que_deveria_fazer"]
            f = r["o_que_o_modelo_fez"]
            w.writerow([
                r["tarefa"], r["repo"], r["resolved"], r["modo_erro"],
                r["acertou_arquivo"], r["cobertura_gold"],
                len(r.get("regressoes", [])), r["ainda_falhando_qtd"],
                " | ".join(d["arquivos"]), d["resumo_mudanca"],
                " | ".join(d["testes_que_devem_passar"]),
                " | ".join(f["arquivos"]), f["resumo_mudanca"],
                f["sequencia_acoes"], f["usou_verificacao_apos_editar"],
                f["voltas"], f["tokens_entrada"], f["tokens_saida"],
                f["pasta"],
            ])

    # ---- JSON consolidado (array único, para ler de uma vez) ----
    (SAIDA_DIR / "diagnostico.json").write_text(
        json.dumps(registros, ensure_ascii=False, indent=2))

    # ------------------------------------------------------------ analise --
    n = len(registros)
    resolvidas = sum(1 for r in registros if r["resolved"])
    modos = Counter(r["modo_erro"] for r in registros)
    por_repo = defaultdict(lambda: [0, 0])
    for r in registros:
        por_repo[r["repo"]][0] += 1
        por_repo[r["repo"]][1] += int(r["resolved"])

    com_verif = [r for r in registros if r["o_que_o_modelo_fez"]["usou_verificacao_apos_editar"]]
    sem_verif = [r for r in registros if not r["o_que_o_modelo_fez"]["usou_verificacao_apos_editar"]]

    def pct(a: int, b: int) -> str:
        return f"{a}/{b} ({100 * a / b:.0f}%)" if b else "—"

    md = [
        "# Analise minuciosa — onde o modelo esta errando de fato",
        "",
        f"Base: {n} execucoes (as que o painel ja produziu; rode o script de novo "
        f"para incluir as novas). Resolvidas: {resolvidas}/{n}.",
        "",
        "## 1. Modos de erro (taxonomia)",
        "",
        "| modo de erro | execuções | exemplos |",
        "|---|---|---|",
    ]
    for modo, qtd in modos.most_common():
        exemplos = ", ".join(r["tarefa"] for r in registros if r["modo_erro"] == modo)[:90]
        md.append(f"| {modo} | {qtd} | {exemplos} |")

    md += [
        "",
        "## 2. A verificação funciona? (RODAR pytest/repro depois de editar)",
        "",
        f"- Com verificação: resolvidas {pct(sum(1 for r in com_verif if r['resolved']), len(com_verif))}",
        f"- Sem verificação: resolvidas {pct(sum(1 for r in sem_verif if r['resolved']), len(sem_verif))}",
        "",
        "## 3. Acerto de localização (achar o arquivo certo)",
        "",
        f"- Acertou o arquivo do gold: {pct(sum(1 for r in registros if r['acertou_arquivo']), n)}",
        f"- Cobertura média das linhas do gold: "
        f"{sum(r['cobertura_gold'] for r in registros) / max(n, 1):.0%}",
        "",
        "> ATENÇÃO na leitura: cobertura = linhas '+' EXATAMENTE iguais às do gold. "
        "Correções equivalentes escritas diferente (ex.: ordem de itens numa tupla) "
        "pontuam 0 — por isso uma tarefa RESOLVIDA pode ter cobertura baixa. "
        "O sinal confiável de erro real é: não resolveu + acertou o arquivo + "
        "cobertura ~0 (aí é lógica errada de verdade).",
        "",
        "## 4. Por repositório",
        "",
        "| repo | tarefas | resolvidas |",
        "|---|---|---|",
    ]
    for repo, (tot, res) in sorted(por_repo.items(), key=lambda kv: -kv[1][0]):
        md.append(f"| {repo} | {tot} | {res} |")

    md += ["", "## 5. Detalhe por execução (as colunas que você pediu)", ""]
    for r in registros:
        d = r["o_que_deveria_fazer"]
        f = r["o_que_o_modelo_fez"]
        md += [
            f"### {r['tarefa']} — {'✓ RESOLVIDA' if r['resolved'] else '✗ ' + r['modo_erro']}",
            "",
            f"- **Deveria fazer** ({len(d['arquivos'])} arquivo(s)): {', '.join(d['arquivos'])}",
            f"  - mudança oficial: {d['resumo_mudanca']}",
            f"  - testes que devem passar: {', '.join(d['testes_que_devem_passar'][:3]) or '—'}",
            f"- **Modelo fez** ({len(f['arquivos'])} arquivo(s)): {', '.join(f['arquivos']) or '—'}",
            f"  - mudança do modelo: {f['resumo_mudanca']}",
            f"  - sequência: {f['sequencia_acoes']} · verificou após editar: "
            f"{'sim' if f['usou_verificacao_apos_editar'] else 'NÃO'}",
            f"  - cobertura do gold: {r['cobertura_gold']:.0%} · tokens: "
            f"{f['tokens_entrada']}/{f['tokens_saida']}",
            "",
        ]

    (SAIDA_DIR / "analise.md").write_text("\n".join(md))
    print(f"registros: {n} | resolvidas: {resolvidas} | modos: {dict(modos)}")
    print(f"dataset:   {SAIDA_DIR / 'diagnostico.jsonl'}")
    print(f"analise:   {SAIDA_DIR / 'analise.md'}")


if __name__ == "__main__":
    main()
