#!/usr/bin/env python3
"""A/B da fase 2 (experimento 08): padrao vs contexto vs re-rank.

Variantes (juiz = arbitro de todas, metricas em docs/DESIGN_FASE2.md):
  A. padrao  — 1 chamada as cegas (referencia)
  B. contexto — N chamadas com codigo do repo no prompt, juiz escolhe (Best-of-N)
  C. re-rank  — N chamadas com contexto, o modelo barato elege 1, juiz ve so ele

Uso (GUARDA: exige --aceito; o juiz custa 1-2 min por patch NOVO):
  ./.venv/bin/python experimentos/08_bestof_api/src/ab_fase2.py --tarefas 3 --n 3 --aceito
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]  # parents[2] = experimentos/ (armadilha ja cometida 2x)
sys.path.insert(0, str(Path(__file__).resolve().parent))

import melhor_de_n as mdn  # noqa: E402
import contexto as ctx  # noqa: E402
import prompts_sr as psr  # noqa: E402

candidatos_de = mdn.candidatos_de  # reexporta: helper puro vive no nucleo

RESULTADOS_PADRAO = RAIZ / "experimentos" / "08_bestof_api" / "dados" / "ab_fase2.jsonl"


def _mensagens_com_contexto(problem: str, contexto: str) -> list[dict]:
    msgs = mdn.montar_mensagens(problem)
    if contexto:
        msgs[1]["content"] += "\n\nRepository code (context):\n" + contexto
    return msgs


def tarefas_diversas(k: int) -> list[dict]:
    """Primeiras k tarefas julgaveis com repos DISTINTOS (amostra variada)."""
    escolhidas: list[dict] = []
    repos: set[str] = set()
    for t in mdn.tarefas_julgaveis():
        repo = t.get("repo") or t["instance_id"]
        if repo not in repos:
            escolhidas.append(t)
            repos.add(repo)
        if len(escolhidas) >= k:
            break
    return escolhidas


def rodar_variante(
    tarefa: dict,
    variante: str,
    *,
    gerar,
    julgar_fn,
    reranquear_fn=None,
    preco: tuple[float, float] = (0.15, 0.50),
    n: int = 3,
    contexto: str = "",
    estilo: str = "diff",
    mensagens_fn=None,
) -> dict:
    """Roda 1 variante em 1 tarefa e devolve a linha de metricas.

    gerar(mensagens) -> (texto, uso) — o wrapper soma usage; julgar_fn como no
    nucleo; reranquear_fn(problem, candidatos, contexto) -> idx (so variante C);
    estilo registra diff|sr na linha; mensagens_fn(problem, contexto) permite
    trocar o formato das mensagens (fase 3 usa montar_mensagens_sr)."""
    usos: list[dict] = []
    chamadas_julgadas: list[str] = []
    mensagens_fn = mensagens_fn or _mensagens_com_contexto

    def gerar_contado(mensagens):
        texto, uso = gerar(mensagens)
        usos.append(uso or {})
        return texto

    def julgar_contado(t, p):
        chamadas_julgadas.append(p)
        return julgar_fn(t, p)

    problem = tarefa["problem_statement"]
    campeao: dict | None = None

    if variante == "A":
        patch = mdn.extrair_patch_limpo(gerar_contado(mensagens_fn(problem, "")))
        if patch:
            res = julgar_contado(tarefa, patch)
            campeao = {"patch": patch, "reward": res["reward"], "veredito": res["veredito"]}
    elif variante == "B":
        saida = mdn.melhor_de_n(
            tarefa, n=n, gerar=gerar_contado, julgar_fn=julgar_contado,
            contexto=contexto, mensagens_fn=mensagens_fn,
        )
        campeao = saida["campeao"]
    elif variante == "C":
        textos = [gerar_contado(mensagens_fn(problem, contexto)) for _ in range(max(1, n))]
        patches = mdn.candidatos_de(textos)
        if patches:
            idx = reranquear_fn(problem, patches, contexto) if reranquear_fn else 0
            if idx is None or not (0 <= idx < len(patches)):
                idx = 0
            eleito = patches[idx]
            res = julgar_contado(tarefa, eleito)
            campeao = {"patch": eleito, "reward": res["reward"], "veredito": res["veredito"]}
    else:
        raise ValueError(f"variante desconhecida: {variante}")

    reward = campeao["reward"] if campeao else None
    return {
        "task_id": tarefa["instance_id"],
        "variante": variante,
        "estilo": estilo,
        "resolved": reward == 1.0,
        "reward_campeao": reward,
        "tokens_in": sum(u.get("prompt_tokens") or 0 for u in usos),
        "tokens_out": sum(u.get("completion_tokens") or 0 for u in usos),
        "custo_usd": round(sum(mdn.custo_usd(u, preco) for u in usos), 6),
        "chamadas_api": len(usos),
        "julgamentos": len(chamadas_julgadas),
        "campeao_patch": campeao["patch"] if campeao else None,
        "patch_bytes": len(campeao["patch"].encode()) if campeao else 0,
    }


def _gerar_real(modelo: str, base_url: str, chave: str, temperatura: float, usos_ignorado=None):
    def gerar(mensagens):
        return mdn.chamar_modelo_com_uso(
            mensagens, modelo=modelo, base_url=base_url, chave=chave, temperatura=temperatura
        )
    return gerar


def _julgador_real(cache):
    def julgar_fn(t, p):
        return mdn.julgar_patch(t, p, cache)
    return julgar_fn


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="A/B fase 2: padrao vs contexto vs re-rank")
    parser.add_argument("--tarefas", type=int, default=3, help="k tarefas de repos distintos")
    parser.add_argument("--ids", help="ids separados por virgula (sobrepoe --tarefas)")
    parser.add_argument("--n", type=int, default=3, help="candidatos nas variantes B/C")
    parser.add_argument("--modelo", default=mdn.DEFAULT_MODELO)
    parser.add_argument("--base-url", default=mdn.DEFAULT_BASE_URL)
    parser.add_argument("--temperatura", type=float, default=0.8)
    parser.add_argument("--estilo", choices=["diff", "sr"], default="diff",
                        help="diff = unified diff do modelo (fase 2); sr = SEARCH/REPLACE convertido localmente (fase 3)")
    parser.add_argument("--aceito", action="store_true", help="confirma gastar juiz de verdade")
    args = parser.parse_args(argv)

    mdn.carregar_env()
    chave = mdn.chave_api()

    if args.ids:
        pedidos = [s.strip() for s in args.ids.split(",") if s.strip()]
        indice = {t["instance_id"]: t for t in mdn.tarefas_julgaveis()}
        faltando = [i for i in pedidos if i not in indice]
        if faltando:
            sys.exit(f"tarefas sem snapshot ou nao encontradas: {', '.join(faltando)}; use --tarefas N para amostra variada")
        tarefas = [indice[i] for i in pedidos]
    else:
        tarefas = tarefas_diversas(max(1, args.tarefas))
    if not tarefas:
        sys.exit("nenhuma tarefa julgavel encontrada")

    total_julg = len(tarefas) * (1 + args.n + 1)
    if not args.aceito:
        sys.exit(
            f"GUARDA: {len(tarefas)} tarefas x 3 variantes faz ate ~{total_julg} julgamentos "
            f"(~{total_julg * 2} min de juiz no pior caso; o cache corta os repetidos). "
            "Rode de novo com --aceito."
        )

    cache = mdn.CacheVereditos(mdn.CACHE_PADRAO)
    julgar_fn = _julgador_real(cache)
    gerar = _gerar_real(args.modelo, args.base_url, chave, args.temperatura)
    def reranquear_fn(problem, candidatos, contexto_txt):
        return mdn.reranquear(problem, candidatos, contexto_txt, modelo=args.modelo, chave=chave, base_url=args.base_url)

    estilo = args.estilo
    if estilo == "sr":
        # gerar converte a resposta SEARCH/REPLACE em diff com numeros calculados
        def gerar_sr(mensagens, conteudos):
            resposta, uso = mdn.chamar_modelo_com_uso(
                mensagens, modelo=args.modelo, base_url=args.base_url, chave=chave,
                temperatura=args.temperatura,
            )
            return psr.sr_para_diff(conteudos, resposta), uso

        def mensagens_sr(problem, contexto_txt):
            return psr.montar_mensagens_sr(problem, contexto_txt)

    linhas: list[dict] = []
    for i, tarefa in enumerate(tarefas, 1):
        snap = RAIZ / "data-tests" / "snapshots" / f"{tarefa['instance_id']}.tgz"
        caminhos = ctx.listar_py(snap)
        if estilo == "sr":
            escolhidos = ctx.escolher_por_conteudo(tarefa["problem_statement"], caminhos, snap)
        else:
            escolhidos = ctx.escolher_arquivos(tarefa["problem_statement"], tarefa.get("test_patch") or "", caminhos, snap)
        if not escolhidos:
            escolhidos = ctx.escolher_arquivos(tarefa["problem_statement"], tarefa.get("test_patch") or "", caminhos, snap)
        conteudos = ctx.extrair_arquivos(snap, escolhidos)
        contexto = ctx.montar_contexto(conteudos)
        print(f"\n[{i}/{len(tarefas)}] {tarefa['instance_id']} — estilo {estilo}, contexto: "
              f"{len(escolhidos)} arquivos, {len(contexto)} chars ({', '.join(escolhidos[:4])}...)")

        for variante in ("A", "B", "C"):
            if variante == "A" or estilo != "sr":
                linha = rodar_variante(
                    tarefa, variante, gerar=gerar, julgar_fn=julgar_fn,
                    reranquear_fn=reranquear_fn if variante == "C" else None,
                    n=args.n, contexto=contexto,
                )
            else:
                def gerar_sr_fechado(mensagens, _c=conteudos):
                    return gerar_sr(mensagens, _c)
                linha = rodar_variante(
                    tarefa, variante, gerar=gerar_sr_fechado, julgar_fn=julgar_fn,
                    reranquear_fn=reranquear_fn if variante == "C" else None,
                    n=args.n, contexto=contexto, estilo="sr", mensagens_fn=mensagens_sr,
                )
            linhas.append(linha)
            print(f"  {variante}: resolved={linha['resolved']} reward={linha['reward_campeao']} "
                  f"tokens={linha['tokens_in']}/{linha['tokens_out']} custo=${linha['custo_usd']:.6f} "
                  f"julgamentos={linha['julgamentos']}")

    # tabela final por variante
    print("\n=== RESUMO ===")
    for v in ("A", "B", "C"):
        grupo = [l for l in linhas if l["variante"] == v]
        resolvidos = sum(1 for l in grupo if l["resolved"])
        print(f"  {v}: resolvidas {resolvidos}/{len(grupo)} | "
              f"custo total ${sum(l['custo_usd'] for l in grupo):.6f} | "
              f"chamadas {sum(l['chamadas_api'] for l in grupo)} | "
              f"julgamentos {sum(l['julgamentos'] for l in grupo)}")

    RESULTADOS_PADRAO.parent.mkdir(parents=True, exist_ok=True)
    with RESULTADOS_PADRAO.open("a") as arq:
        for l in linhas:
            arq.write(json.dumps(l, ensure_ascii=False) + "\n")
    print(f"\nlinhas gravadas: {len(linhas)} em {RESULTADOS_PADRAO}")


if __name__ == "__main__":
    main()
