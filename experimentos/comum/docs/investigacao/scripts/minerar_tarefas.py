#!/usr/bin/env python
"""Minera data-tests/tasks.jsonl + painéis de resultados -> 04_mapa_das_tarefas (dados brutos JSON).

Uso:  ./.venv/bin/python experimentos/comum/docs/investigacao/scripts/minerar_tarefas.py
Saída: experimentos/comum/docs/investigacao/scripts/saidas/mineracao_tarefas.json
"""
import json
import re
import statistics as st
from collections import Counter, defaultdict
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[5]
TAREFAS = RAIZ / "data-tests" / "tasks.jsonl"
P09B = RAIZ / "experimentos/09_test_driven/painel_09b_resultado.json"
P09 = RAIZ / "experimentos/09_test_driven/painel_09_resultado.json"
DIAG = RAIZ / "experimentos/09_test_driven/dados_diagnostico/diagnostico.jsonl"
V8_R1 = RAIZ / "experimentos/10_esteira_harness/resultados/20261128_175717_v8/r1"
ROLLOUTS = RAIZ / "experimentos/07_rlvr/dados/rollouts_20261124_221806_v6.jsonl"
REJULG = RAIZ / "experimentos/10_esteira_harness/resultados/rejulgamento_v6_fiel.json"
SAIDA = Path(__file__).resolve().parent / "saidas" / "mineracao_tarefas.json"


# ---------- parsing de diffs estilo SWE-bench ----------
HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", re.M)
ARQ = re.compile(r"^--- a/(.+)$", re.M)


def arquivos_patch(patch: str):
    """Arquivos tocados, pelo cabeçalho --- a/... (gold patch tem exatamente 1 --- por arquivo)."""
    return sorted(set(ARQ.findall(patch)))


def stats_patch(patch: str):
    files = arquivos_patch(patch)
    add = del_ = 0
    novo_arquivo = False
    # contar linhas por bloco entre headers
    partes = re.split(r"^(?:--- a/.*\n\+\+\+ b/.*\n)$", patch, flags=re.M)
    # fallback simples: por linha
    for linha in patch.splitlines():
        if linha.startswith("+++") or linha.startswith("---"):
            continue
        if linha.startswith("@@"):
            m = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", linha)
            if m and m.group(2) == "0":
                novo_arquivo = True
            continue
        if linha.startswith("+"):
            add += 1
        elif linha.startswith("-"):
            del_ += 1
    return {
        "arquivos": files,
        "n_arquivos": len(files),
        "linhas_add": add,
        "linhas_del": del_,
        "bytes": len(patch),
        "novo_arquivo": novo_arquivo,
        "hunks": len(HUNK.findall(patch)),
    }


def categoria_fina(patch: str):
    """src-only / docs_src-only / docs_src+core / scripts / tests."""
    files = arquivos_patch(patch)
    tem_docs = any(f.startswith("docs_src/") for f in files)
    tem_core = any(f.startswith(("fastapi/", "src/", "rich/")) for f in files)
    tem_scripts = any(f.startswith("scripts/") for f in files)
    if tem_scripts and not tem_core:
        return "scripts"
    if tem_docs and tem_core:
        return "docs_src+core"
    if tem_docs:
        return "docs_src_only"
    if tem_core:
        return "src"
    return "outros"


def tipo_bug(tarefa, stats):
    """Classifica o tipo de mudança pelo conteúdo do gold patch + enunciado."""
    patch, ps = tarefa["patch"], tarefa["problem_statement"].lower()
    tags = []
    if stats["novo_arquivo"]:
        tags.append("modulo_novo")
    # dicionário/tabela de dados: muitas linhas com mesmo padrão (ex.: status_codes, pygments)
    linhas_add = [l for l in patch.splitlines() if l.startswith("+") and not l.startswith("+++")]
    dict_like = sum(1 for l in linhas_add if re.search(r"[:=].*[,(]", l) and not l.strip().startswith(("def ", "class ", "#")))
    if dict_like >= 5 and stats["linhas_del"] <= dict_like // 3:
        tags.append("tabela_dados")
    if re.search(r"\b(traceback|error|exception|raise|crash)\b", ps):
        tags.append("erro_excecao")
    if re.search(r"\b(wrong|incorrect|mistake|bug|fix|broken)\b", ps):
        tags.append("logica_errada")
    if re.search(r"\b(add|support|implement|feature|new)\b", ps) and not re.search(r"\bfix\b", ps):
        tags.append("feature")
    if re.search(r"\b(type|annotation|typing|hint|signature)\b", ps):
        tags.append("types_hints")
    if re.search(r"\b(regex|pattern|parse|parsing)\b", ps):
        tags.append("parsing_regex")
    if stats["linhas_del"] == 0:
        tags.append("so_adicao")
    if stats["linhas_add"] <= 5:
        tags.append("patch_pequeno<=5")
    if stats["linhas_add"] >= 50:
        tags.append("patch_grande>=50")
    return tags


def n_testes(test_patch: str):
    return len(re.findall(r"^\+\s*def test_", test_patch, re.M))


def enunciado_feats(tarefa):
    ps = tarefa["problem_statement"]
    return {
        "chars": len(ps),
        "tem_codigo_no_enunciado": bool(re.search(r"```|\bdef \w|:\s*$", ps, re.M)) and "```" in ps,
        "tem_traceback": "Traceback" in ps,
        "tem_issue_link": bool(re.search(r"#\d{2,}", ps)),
    }


# ---------- principais ----------
def main():
    tarefas = [json.loads(l) for l in TAREFAS.read_text().splitlines() if l.strip()]
    por_id = {t["instance_id"]: t for t in tarefas}

    # --- resultado por tarefa, agregando todas as fontes ---
    resultados = defaultdict(lambda: {"runs": 0, "solves": 0, "fontes": []})
    f2p_n = {}

    p09b = json.loads(P09B.read_text())
    for r in p09b:
        resultados[r["tarefa"]]["runs"] += 1
        resultados[r["tarefa"]]["solves"] += 1 if r["resolved"] else 0
        resultados[r["tarefa"]]["fontes"].append("09b")
        for k in ("voltas", "chamadas_llm", "custo_usd", "patch_bytes", "verificou_antes_de_entregar"):
            resultados[r["tarefa"]].setdefault("09b", {})[k] = r.get(k)

    p09 = json.loads(P09.read_text())
    for r in (p09 if isinstance(p09, list) else p09.get("tarefas", p09.get("resultados", []))):
        tid = r.get("tarefa") or r.get("task_id")
        resultados[tid]["runs"] += 1
        resultados[tid]["solves"] += 1 if r.get("resolved") else 0
        resultados[tid]["fontes"].append("09")

    for r in DIAG.read_text().splitlines():
        if not r.strip():
            continue
        d = json.loads(r)
        tid = d.get("tarefa")
        if tid not in por_id:
            continue
        resultados[tid]["runs"] += 1
        resultados[tid]["solves"] += 1 if d.get("resolved") else 0
        resultados[tid]["fontes"].append("diag")
        d09 = resultados[tid]
        d09["modo_erro"] = d.get("modo_erro")
        d09["cobertura_gold"] = d.get("cobertura_gold")
        d09["acertou_arquivo"] = d.get("acertou_arquivo")

    # v8 (esteira, juiz honesto) por tarefa — diagnostico.json tem o dado rico
    v8 = {}
    if V8_R1.exists():
        for pasta in sorted(V8_R1.iterdir()):
            f = pasta / "diagnostico.json"
            if not f.exists():
                continue
            d = json.loads(f.read_text())
            tid = d.get("tarefa") or pasta.name
            if tid not in por_id:
                continue
            v8[tid] = d
            resultados[tid]["runs"] += 1
            resultados[tid]["solves"] += 1 if d.get("resolved_juiz") else 0
            resultados[tid]["fontes"].append("v8")
            resultados[tid]["desfecho_v8"] = d.get("desfecho")
            resultados[tid]["flags_v8"] = d.get("flags", [])
            f2p_n.setdefault(tid, len(d.get("f2p_feitos", [])) + len(d.get("f2p_faltando", [])))

    for r in ROLLOUTS.read_text().splitlines():
        if not r.strip():
            continue
        d = json.loads(r)
        tid = d.get("task_id")
        if tid not in por_id:
            continue
        resultados[tid]["runs"] += 1
        resultados[tid]["solves"] += 1 if d.get("reward", 0) >= 1 else 0
        resultados[tid]["fontes"].append("v6rollout")

    # nº de testes fail-to-pass (fontes: rejulgamento v6 fiel + diagnóstico v8)
    if REJULG.exists():
        for r in json.loads(REJULG.read_text()):
            f2p_n[r["tarefa"]] = len(r.get("fail_to_pass", []))

    # --- tabela por tarefa ---
    linhas = []
    for t in tarefas:
        tid = t["instance_id"]
        sp = stats_patch(t["patch"])
        stp = stats_patch(t["test_patch"])
        cat = categoria_fina(t["patch"])
        res = resultados.get(tid, {})
        linhas.append({
            "id": tid,
            "repo": t["repo"].split("/")[1],
            "categoria": cat,
            "gold_n_arquivos": sp["n_arquivos"],
            "gold_add": sp["linhas_add"],
            "gold_del": sp["linhas_del"],
            "gold_bytes": sp["bytes"],
            "gold_novo_arquivo": sp["novo_arquivo"],
            "gold_hunks": sp["hunks"],
            "test_n_arquivos": stp["n_arquivos"],
            "test_add": stp["linhas_add"],
            "test_novo_arquivo": stp["novo_arquivo"],
            "test_n_testes": n_testes(t["test_patch"]),
            "f2p_n": f2p_n.get(tid),
            "tipo_bug": tipo_bug(t, sp),
            "enunciado": enunciado_feats(t),
            "runs": res.get("runs", 0),
            "solves": res.get("solves", 0),
            "taxa": round(res["solves"] / res["runs"], 2) if res.get("runs") else None,
            "fontes": res.get("fontes", []),
            "desfecho_v8": res.get("desfecho_v8"),
            "modo_erro_diag": res.get("modo_erro"),
            "acertou_arquivo": res.get("acertou_arquivo"),
            "cobertura_gold": res.get("cobertura_gold"),
            "v8": {k: v8[tid].get(k) for k in ("tool_calls", "edicoes", "verificacoes", "acertou_arquivo", "cobertura_f2p")} if tid in v8 else None,
            "09b": res.get("09b"),
        })

    SAIDA.parent.mkdir(parents=True, exist_ok=True)
    SAIDA.write_text(json.dumps({"tarefas": linhas}, ensure_ascii=False, indent=1))
    print(f"OK -> {SAIDA} ({len(linhas)} tarefas)")

    # ---- resumo no stdout ----
    def media(seq):
        seq = [x for x in seq if x is not None]
        return round(st.mean(seq), 1) if seq else None

    def mediana(seq):
        seq = [x for x in seq if x is not None]
        return st.median(seq) if seq else None

    print("\n== ARQUIVO-ALVO DOS TESTES OCULTOS: pre-existente vs novo, por repo ==")
    for repo in sorted(set(l["repo"] for l in linhas)):
        g = [l for l in linhas if l["repo"] == repo]
        pre = sum(1 for l in g if not l["test_novo_arquivo"])
        print(f"{repo}: pre-existente={pre}/{len(g)} novo={len(g)-pre}/{len(g)}")

    print("\n== ENUNCIADO por repo ==")
    for repo in sorted(set(l["repo"] for l in linhas)):
        g = [l for l in linhas if l["repo"] == repo]
        print(f"{repo}: chars_med={mediana([l['enunciado']['chars'] for l in g])} "
              f"com_traceback={sum(l['enunciado']['tem_traceback'] for l in g)} "
              f"com_codigo={sum(l['enunciado']['tem_codigo_no_enunciado'] for l in g)}")

    print("\n== TAGS DE TIPO (129) ==")
    tagc = Counter()
    for l in linhas:
        for t in l["tipo_bug"]:
            tagc[t] += 1
    print(dict(tagc.most_common()))

    print("\n== SEGMENTOS (129) e taxa nas tentadas ==")
    def segmento(l):
        if l["categoria"] == "docs_src_only":
            return "E.docs_src_sozinho"
        if l["categoria"] == "docs_src+core":
            return "F.docs_src+core"
        if l["categoria"] == "scripts":
            return "G.scripts"
        if l["gold_novo_arquivo"]:
            return "D.modulo_novo"
        if l["gold_n_arquivos"] >= 6:
            return "C3.multi>=6"
        if l["gold_n_arquivos"] >= 2:
            return "C.multi2-5"
        if l["gold_add"] <= 10:
            return "A.micro<=10"
        if l["gold_add"] <= 40:
            return "A2.pequeno11-40"
        return "B.medio>40"
    segc = Counter(segmento(l) for l in linhas)
    print("frequencia:", dict(segc.most_common()))
    seg_t = defaultdict(lambda: [0, 0])
    for l in linhas:
        if l["runs"]:
            s = seg_t[segmento(l)]
            s[0] += l["solves"]
            s[1] += l["runs"]
    print("taxa nas tentadas:", {k: f"{v[0]}/{v[1]}={v[0]/v[1]:.2f}" for k, v in sorted(seg_t.items())})

    print("\n== DETALHE DAS 19 TENTADAS ==")
    for l in sorted([x for x in linhas if x["runs"]], key=lambda x: -x["solves"]):
        b = l.get("09b") or {}
        print(f"{l['id']}: solves={l['solves']}/{l['runs']} seg={segmento(l)} gold_add={l['gold_add']} "
              f"arqs={l['gold_n_arquivos']} f2p={l['f2p_n']} test_add={l['test_add']} "
              f"desfecho_v8={l['desfecho_v8']} voltas09b={b.get('voltas')} custo09b={b.get('custo_usd')} "
              f"verificou09b={b.get('verificou_antes_de_entregar')}")

    print("\n== DISTRIBUICAO GERAL (129) ==")
    print("por repo:", dict(Counter(l["repo"] for l in linhas)))
    print("por categoria:", dict(Counter(l["categoria"] for l in linhas)))
    print("gold n_arquivos:", dict(Counter(l["gold_n_arquivos"] for l in linhas)))
    print("gold novo_arquivo:", sum(l["gold_novo_arquivo"] for l in linhas))
    print("gold_add: mediana", st.median([l["gold_add"] for l in linhas]),
          "media", media([l["gold_add"] for l in linhas]),
          "p90", sorted(l["gold_add"] for l in linhas)[116])
    print("gold_del: mediana", st.median([l["gold_del"] for l in linhas]))
    print("test_add: mediana", st.median([l["test_add"] for l in linhas]),
          "test novo arquivo:", sum(l["test_novo_arquivo"] for l in linhas))
    print("test_n_testes: mediana", st.median([l["test_n_testes"] for l in linhas]))

    print("\n== POR CATEGORIA ==")
    for cat in sorted(set(l["categoria"] for l in linhas)):
        g = [l for l in linhas if l["categoria"] == cat]
        comp = [l for l in g if l["runs"]]
        print(f"{cat}: n={len(g)} "
              f"add_mediana={st.median([l['gold_add'] for l in g])} "
              f"novo_arq={sum(l['gold_novo_arquivo'] for l in g)} "
              f"n_arquivos_mediana={st.median([l['gold_n_arquivos'] for l in g])} "
              f"| tentadas={len(comp)} solves={sum(l['solves'] for l in comp)} runs={sum(l['runs'] for l in comp)}"
              + (f" taxa={sum(l['solves'] for l in comp)/sum(l['runs'] for l in comp):.2f}" if comp else ""))

    print("\n== TAXA POR FAIXA DE TAMANHO DO GOLD (todas tentadas) ==")
    tent = [l for l in linhas if l["runs"]]
    faixas = [(0, 10), (10, 30), (30, 80), (80, 10**9)]
    for a, b in faixas:
        g = [l for l in tent if a <= l["gold_add"] < b]
        if g:
            s = sum(l["solves"] for l in g)
            print(f"add [{a},{b}): n={len(g)} solves={s}/{sum(l['runs'] for l in g)} taxa={s/sum(l['runs'] for l in g):.2f}")

    print("\n== 1-ARQUIVO vs MULTI-ARQUIVO (tentadas) ==")
    for rot, g in (("1 arq", [l for l in tent if l["gold_n_arquivos"] == 1]),
                   (">1 arq", [l for l in tent if l["gold_n_arquivos"] > 1])):
        if g:
            s = sum(l["solves"] for l in g)
            print(f"{rot}: n={len(g)} solves={s}/{sum(l['runs'] for l in g)} taxa={s/sum(l['runs'] for l in g):.2f}")

    print("\n== COMPORTAMENTO vs SUCESSO (v8, 19 tarefas) ==")
    if v8:
        for rot, pred in (("verificou_apos_editar", lambda d: d.get("verificou_apos_editar")),
                          ("nao verificou", lambda d: not d.get("verificou_apos_editar")),
                          ("acertou_arquivo", lambda d: d.get("acertou_arquivo")),
                          ("errou_arquivo", lambda d: not d.get("acertou_arquivo")),
                          ("editou_na_1a_edicao<=chamada8", lambda d: d.get("editou_na_chamada") is not None and d.get("editou_na_chamada") <= 8),
                          ("editou tarde (>8)", lambda d: d.get("editou_na_chamada") is not None and d.get("editou_na_chamada") > 8)):
            g = [d for d in v8.values() if pred(d)]
            if g:
                r = sum(1 for d in g if d.get("resolved_juiz"))
                print(f"{rot}: n={len(g)} resolvidas={r} ({r/len(g):.0%})")

    print("\n== DESFECHOS v8 (juiz honesto) ==")
    print(dict(Counter(d.get("desfecho") for d in v8.values())))
    print("f2p por tarefa (v8/rejulg):", {k: v for k, v in sorted(f2p_n.items())})

    print("\n== TAREFAS COM 0 SOLVES EM >=2 RUNS (candidatas a abandono) ==")
    for l in sorted(tent, key=lambda x: x["solves"]):
        if l["runs"] >= 2 and l["solves"] == 0:
            print(f"  {l['id']}: runs={l['runs']} cat={l['categoria']} add={l['gold_add']} novo_arq={l['gold_novo_arquivo']} "
                  f"desfecho_v8={l['desfecho_v8']} modo_diag={l['modo_erro_diag']}")


if __name__ == "__main__":
    main()
