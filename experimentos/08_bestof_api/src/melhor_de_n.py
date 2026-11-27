"""Nucleo do Best-of-N via API (experimento 08): dado um bug, gera N patches
candidatos com um modelo servido por API (padrao GLM, endpoint OpenAI-compatible),
julga cada um com o juiz do repo e devolve o campeao.

Diferenca para o 07: aqui NAO treina nada — a melhora vem da SELECAO pelo
juiz na hora da resposta (o mesmo principio do GRPO, sem tocar em pesos).

Layouts suportados (sys.path inclui as pastas dos modulos reutilizados):
  repo:   experimentos/08_bestof_api/src/melhor_de_n.py
  testes: verificacoes/testes_melhor_de_n.py (sys.path aponta para src/)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parents[3]  # parents[2] = experimentos/ (armadilha ja vista em empacotar_adapter)
sys.path.insert(0, str(RAIZ / "experimentos" / "comum" / "src"))
sys.path.insert(0, str(RAIZ / "experimentos" / "07_rlvr" / "src"))

DEFAULT_MODELO = "glm-5.3-flash"
DEFAULT_BASE_URL = "https://api.z.ai/api/paas/v4"

from treino_utils import CacheVereditos, chave_cache, extrair_patch, montar_mensagens  # noqa: E402
from reward import reward_de_veredito  # noqa: E402
from verificar_patch import verificar  # noqa: E402

PASTA_SNAPSHOTS = RAIZ / "data-tests" / "snapshots"
CACHE_PADRAO = RAIZ / "experimentos" / "08_bestof_api" / "dados" / "cache_vereditos.json"
ROLLOUTS_PADRAO = RAIZ / "experimentos" / "08_bestof_api" / "dados" / "rollouts_api.jsonl"


class ErroAPI(RuntimeError):
    """Falha na chamada ao modelo (HTTP != 200, resposta malformada, rede)."""


def carregar_env(caminho: Path = RAIZ / ".env") -> dict[str, str]:
    """Le `KEY=VALUE` do .env da raiz, ignora linhas vazias e `#`, NAO
    sobrescreve variavel ja presente no ambiente (o ambiente sempre ganha)
    e grava o resultado em os.environ. Devolve so o que veio do arquivo."""
    lido: dict[str, str] = {}
    try:
        linhas = Path(caminho).read_text().splitlines()
    except OSError:
        return lido
    for linha in linhas:
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, _, valor = linha.partition("=")
        chave, valor = chave.strip(), valor.strip().strip("'\"")
        if not chave:
            continue
        lido[chave] = valor
        os.environ.setdefault(chave, valor)
    return lido


def chave_api() -> str:
    """1a chave presente no AMBIENTE entre os nomes conhecidos; ausente ->
    SystemExit com mensagem clara ANTES de qualquer chamada de rede.
    O .env da raiz quem carrega e o boot (CLI/servidor) via carregar_env()."""
    for nome in ("glm", "GLM_API_KEY", "ZAI_API_KEY"):
        valor = os.environ.get(nome)
        if valor:
            return valor
    raise SystemExit(
        "chave de API ausente: configure a variavel `glm` no .env da raiz do repo "
        "(ou GLM_API_KEY / ZAI_API_KEY no ambiente)"
    )


def tarefas_julgaveis(pasta: Path = RAIZ / "data-tests") -> list[dict]:
    """Tarefas do tasks.jsonl que o juiz consegue julgar: existe
    pasta/snapshots/<instance_id>.tgz. Sem snapshot o juiz levanta
    FileNotFoundError — filtra ANTES, nao durante."""
    pasta = Path(pasta)
    tarefas: list[dict] = []
    with (pasta / "tasks.jsonl").open() as arq:
        for linha in arq:
            linha = linha.strip()
            if not linha:
                continue
            tarefa = json.loads(linha)
            if (pasta / "snapshots" / f"{tarefa.get('instance_id', '')}.tgz").exists():
                tarefa["tem_snapshot"] = True
                tarefas.append(tarefa)
    return tarefas


def _post_chat(
    mensagens: list[dict],
    *,
    modelo: str,
    base_url: str,
    chave: str,
    temperatura: float,
    max_tokens: int,
    timeout: int,
    pensando: bool,
) -> tuple[str, dict]:
    """1 POST de chat/completions. Devolve (conteudo, corpo cru da resposta).
    Qualquer falha (rede, HTTP != 200, JSON malformado, sem choices) vira
    ErroAPI — o lote nunca morre por um chamador que nao tratou."""
    url = f"{base_url.rstrip('/')}/chat/completions"
    corpo = {
        "model": modelo,
        "messages": mensagens,
        "temperature": temperatura,
        "max_tokens": max_tokens,
    }
    if "z.ai" in base_url:
        corpo["thinking"] = {"type": "enabled" if pensando else "disabled"}
    try:
        resposta = requests.post(
            url,
            headers={"Authorization": f"Bearer {chave}", "Content-Type": "application/json"},
            json=corpo,
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise ErroAPI(f"falha de rede: {exc.__class__.__name__}: {exc}"[:200]) from exc
    if resposta.status_code != 200:
        raise ErroAPI(f"HTTP {resposta.status_code}: {resposta.text[:200]}")
    try:
        dados = resposta.json()
    except ValueError as exc:
        raise ErroAPI(f"resposta nao-JSON (HTTP 200): {resposta.text[:120]}") from exc
    choices = dados.get("choices") or []
    if not choices:
        raise ErroAPI(f"resposta sem choices: {str(dados)[:200]}")
    conteudo = (choices[0].get("message") or {}).get("content")
    if not isinstance(conteudo, str):
        raise ErroAPI(f"choices[0].message.content ausente: {str(dados)[:200]}")
    return conteudo, dados


def chamar_modelo(
    mensagens: list[dict],
    *,
    modelo: str = DEFAULT_MODELO,
    base_url: str = DEFAULT_BASE_URL,
    chave: str = "",
    temperatura: float = 0.8,
    max_tokens: int = 4096,
    timeout: int = 180,
    pensando: bool = False,
) -> str:
    """1 chamada de chat/completions (OpenAI-compatible). Devolve o texto da
    resposta; qualquer falha -> ErroAPI com detalhe.

    `pensando=False` DESLIGA o modo de raciocinio nos endpoints z.ai (glm-5.x
    e modelo de raciocinio: com thinking ligado ele queima todo o max_tokens
    em reasoning_content e `content` sai VAZIO — smoke 27/11, finish_reason
    length, reasoning_tokens 4095/4096). Aqui quem verifica e o juiz, nao a
    cadeia de raciocinio. Endpoints fora do z.ai nao recebem o campo."""
    conteudo, _ = _post_chat(
        mensagens, modelo=modelo, base_url=base_url, chave=chave,
        temperatura=temperatura, max_tokens=max_tokens, timeout=timeout,
        pensando=pensando,
    )
    return conteudo


def chamar_modelo_com_uso(
    mensagens: list[dict],
    *,
    modelo: str = DEFAULT_MODELO,
    base_url: str = DEFAULT_BASE_URL,
    chave: str = "",
    temperatura: float = 0.8,
    max_tokens: int = 4096,
    timeout: int = 180,
    pensando: bool = False,
) -> tuple[str, dict]:
    """Igual a chamar_modelo, devolvendo tambem o `usage` da API
    (tokens in/out) para contabilidade de custo do A/B (fase 2)."""
    conteudo, corpo = _post_chat(
        mensagens, modelo=modelo, base_url=base_url, chave=chave,
        temperatura=temperatura, max_tokens=max_tokens, timeout=timeout,
        pensando=pensando,
    )
    return conteudo, corpo.get("usage") or {}


def custo_usd(uso: dict, preco: tuple[float, float] = (0.15, 0.50)) -> float:
    """Custo estimado em USD: (prompt_tokens x p_in + completion_tokens x
    p_out) / 1e6. Preco default = glm-5.3-flash (US$0.15/0.50 por 1M)."""
    p_in, p_out = preco
    custo = (uso.get("prompt_tokens") or 0) * p_in + (uso.get("completion_tokens") or 0) * p_out
    return round(custo / 1e6, 6)


PROMPT_RERANK = (
    "You are selecting among candidate patches for a Python bug. "
    "Pick the patch MOST LIKELY to make the failing tests pass, considering "
    "the bug report and the real repository code provided as context. "
    "Answer with ONLY the number of the best patch (1-based). No explanation."
)


def reranquear(
    problem: str,
    candidatos: list[str],
    contexto: str,
    *,
    modelo: str = DEFAULT_MODELO,
    chave: str = "",
    base_url: str = DEFAULT_BASE_URL,
    pensando: bool = False,
) -> int | None:
    """O modelo barato elege o melhor candidato (fase 2, variante C).
    Devolve o indice (0-based). Fallback honesto: erro de API ou parse ruim
    -> indice do 1o candidato que TEM diff; nenhum -> None."""
    com_patch = [i for i, c in enumerate(candidatos) if extrair_patch(c)]
    if not com_patch:
        return None
    lista = "\n\n".join(
        f"--- PATCH {i + 1} ---\n{c[:8000]}" for i, c in enumerate(candidatos)
    )
    usuario = f"Bug report:\n{problem}\n"
    if contexto:
        usuario += f"\nRepository code (context):\n{contexto[:30000]}\n"
    usuario += f"\nCandidate patches:\n{lista}"
    mensagens = [
        {"role": "system", "content": PROMPT_RERANK},
        {"role": "user", "content": usuario},
    ]
    try:
        resposta = chamar_modelo(
            mensagens, modelo=modelo, chave=chave, base_url=base_url,
            temperatura=0.0, pensando=pensando,
        )
        m = re.search(r"\d+", resposta)
        if m:
            n = int(m.group())
            if 1 <= n <= len(candidatos):
                return n - 1
    except ErroAPI:
        pass
    return com_patch[0]  # fallback: 1o candidato com diff


def julgar_patch(tarefa: dict, patch: str, cache: CacheVereditos) -> dict:
    """Juiz de 1 patch com cache por (task_id, patch). Patch vazio NEM CHEGA
    ao juiz (0.0 direto). Excecao do juiz (infra, snapshot ausente) vira
    veredito de erro com reward None — nunca derruba quem chamou."""
    if not patch.strip():
        return {"reward": 0.0, "veredito": {"vazio": True}}
    task_id = tarefa.get("instance_id") or tarefa.get("task_id") or ""
    chave = chave_cache(task_id, patch)
    veredito = cache.get(chave)
    if veredito is None:
        snapshot = PASTA_SNAPSHOTS / f"{task_id}.tgz"
        try:
            veredito = verificar(snapshot, tarefa.get("test_patch") or "", patch)
        except Exception as exc:  # juiz nunca derruba ninguem (padrao do 07)
            veredito = {"erro": f"excecao no juiz: {exc.__class__.__name__}: {exc}"[:200]}
        cache.set(chave, veredito)
        cache.salvar()
    reward = reward_de_veredito(veredito, patch_bytes=len(patch.encode()), recompensa_formato=True)
    return {"reward": reward, "veredito": veredito}


def extrair_patch_limpo(texto: str) -> str:
    """diff extraido e sem cercado de markdown (o GLM adora embrulhar em ```
    e o cercado quebrava o git apply no fim do arquivo)."""
    patch = extrair_patch(texto)
    if "```" in patch:
        patch = patch.split("```")[0].strip()
    return patch


def candidatos_de(textos: list[str]) -> list[str]:
    """Patches unicos e nao vazios, na ordem de chegada (dedup por igualdade)."""
    unicos: list[str] = []
    for t in textos:
        p = extrair_patch_limpo(t)
        if p and p not in unicos:
            unicos.append(p)
    return unicos


def melhor_de_n(
    tarefa: dict,
    n: int = 8,
    *,
    gerar=None,
    julgar_fn=None,
    temperatura: float = 0.8,
    modelo: str = DEFAULT_MODELO,
    base_url: str = DEFAULT_BASE_URL,
    chave: str = "",
    contexto: str = "",
    mensagens_fn=None,
) -> dict:
    """N chamadas ao modelo -> N candidatos -> juiz em cada patch UNICO
    (dedup: patch identico julga 1x) -> campeao = maior reward, empate
    menor patch. ErroAPI de uma chamada vira candidato marcado e NAO
    derruba o lote. Sem nenhum patch valido: campeao None (honesto).
    `contexto` (fase 2) entra no turno do usuario junto do problema;
    `mensagens_fn` (fase 3) troca o formato das mensagens (ex.: SR)."""
    problem = tarefa["problem_statement"]
    if mensagens_fn:
        mensagens = mensagens_fn(problem, contexto)
    else:
        mensagens = montar_mensagens(problem)
        if contexto:
            mensagens[1]["content"] += "\n\nRepository code (context):\n" + contexto
    if gerar is None:
        gerar = lambda msgs: chamar_modelo(  # noqa: E731
            msgs, modelo=modelo, base_url=base_url, chave=chave, temperatura=temperatura
        )
    if julgar_fn is None:
        cache = CacheVereditos(CACHE_PADRAO)
        julgar_fn = lambda t, p: julgar_patch(t, p, cache)  # noqa: E731

    n_pedidos = max(1, int(n))
    textos: list[str] = []
    erros_api: list[str | None] = []
    with ThreadPoolExecutor(max_workers=min(n_pedidos, 4)) as pool:
        futuros = [pool.submit(gerar, mensagens) for _ in range(n_pedidos)]
        for fut in futuros:
            try:
                textos.append(fut.result())
                erros_api.append(None)
            except ErroAPI as exc:
                textos.append("")
                erros_api.append(str(exc)[:200])

    julgados: dict[str, dict] = {}  # patch -> {"reward","veredito","patch_bytes"}
    candidatos: list[dict] = []
    for texto, erro_api in zip(textos, erros_api):
        if erro_api:
            candidatos.append({"erro_api": erro_api})
            continue
        patch = extrair_patch_limpo(texto)
        if not patch:
            candidatos.append({"reward": 0.0, "patch_bytes": 0})
            continue
        if patch not in julgados:
            res = julgar_fn(tarefa, patch)
            julgados[patch] = {
                "reward": res.get("reward"),
                "veredito": res.get("veredito", {}),
                "patch_bytes": len(patch.encode()),
            }
        jul = julgados[patch]
        candidatos.append({"reward": jul["reward"], "patch_bytes": jul["patch_bytes"],
                           "patch": patch, "veredito": jul["veredito"]})

    podio = [(p, j) for p, j in julgados.items() if j["reward"] is not None]
    campeao = None
    if podio:
        melhor_patch, melhor = max(podio, key=lambda par: (par[1]["reward"], -par[1]["patch_bytes"]))
        campeao = {"patch": melhor_patch, "reward": melhor["reward"], "veredito": melhor["veredito"]}

    return {
        "task_id": tarefa.get("instance_id") or tarefa.get("task_id") or "",
        "modelo": modelo,
        "n_pedidos": n_pedidos,
        "n_unicos": len(julgados),
        "candidatos": candidatos,
        "campeao": campeao,
    }


def salvar_rollouts(registros: list[dict], caminho: Path = ROLLOUTS_PADRAO) -> int:
    """APPEND em jsonl (1 linha por candidato) com os rotulos do juiz —
    o dataset para o futuro classificador (opcao 2 do DESIGN)."""
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("a") as arq:
        for reg in registros:
            veredito = reg.get("veredito") or {}
            f2p_passadas = reg.get("f2p_passadas")
            f2p_total = reg.get("f2p_total")
            if f2p_passadas is None:
                f2p_passadas = len(veredito.get("fail_to_pass") or [])
            if f2p_total is None:
                f2p_total = len(veredito.get("fail_to_pass") or []) + len(veredito.get("ainda_falhando") or [])
            linha = {
                "task_id": reg.get("task_id"),
                "modelo": reg.get("modelo"),
                "patch": reg.get("patch"),
                "reward": reg.get("reward"),
                "resolved_robusto": reg.get("resolved_robusto", veredito.get("resolved_robusto")),
                "f2p_passadas": f2p_passadas,
                "f2p_total": f2p_total,
                "regressoes": reg.get("regressoes", len(veredito.get("regressoes") or [])),
                "erro": reg.get("erro", veredito.get("erro")),
                "erro_api": reg.get("erro_api"),
            }
            arq.write(json.dumps(linha, ensure_ascii=False) + "\n")
    return len(registros)


# ------------------------------- CLI ---------------------------------------

def _resumo_veredito(veredito: dict) -> str:
    if veredito.get("erro"):
        return f"erro de verificacao: {veredito['erro']}"
    if veredito.get("vazio"):
        return "resposta sem diff"
    passadas = len(veredito.get("fail_to_pass") or [])
    falhando = len(veredito.get("ainda_falhando") or [])
    regs = len(veredito.get("regressoes") or [])
    return f"resolved={veredito.get('resolved_robusto')} | f2p {passadas}/{passadas + falhando} | regressoes {regs}"


def _registros_rollout(saida: dict) -> list[dict]:
    return [
        {
            "task_id": saida["task_id"],
            "modelo": saida["modelo"],
            "patch": c.get("patch"),
            "reward": c.get("reward"),
            "veredito": c.get("veredito") or {},
            "erro_api": c.get("erro_api"),
        }
        for c in saida["candidatos"]
        if c.get("patch") or c.get("erro_api")
    ]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Best-of-N via API com o juiz do repo (experimento 08)."
    )
    parser.add_argument("--listar", action="store_true", help="lista as tarefas julgaveis (com snapshot)")
    parser.add_argument("--tarefa", help="task_id (instance_id) para rodar Best-of-N unitario")
    parser.add_argument("--coletar", type=int, metavar="K", help="roda nas K primeiras tarefas julgaveis (dados rotulados)")
    parser.add_argument("--n", type=int, default=8, help="candidatos por tarefa (default 8)")
    parser.add_argument("--modelo", default=DEFAULT_MODELO)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--temperatura", type=float, default=0.8)
    parser.add_argument("--aceito", action="store_true", help="confirma: quero gastar API e tempo do juiz de verdade")
    args = parser.parse_args(argv)

    carregar_env()

    if args.listar:
        tarefas = tarefas_julgaveis()
        print(f"{len(tarefas)} tarefas julgaveis:")
        for t in tarefas:
            print(f"  {t['instance_id']}  ({t.get('repo', '?')})")
        return

    if not args.tarefa and args.coletar is None:
        parser.error("escolha --tarefa <id> (unitario) ou --coletar <K> (lote); --listar mostra as opcoes")

    chave = chave_api()  # SystemExit claro ANTES de qualquer chamada

    if args.coletar is not None:
        if not args.aceito:
            k = max(0, args.coletar)
            custo_juiz_min = k * args.n * 2
            sys.exit(
                f"GUARDA: --coletar {k} com --n {args.n} faz ate {k * args.n} chamadas de API e "
                f"ate {k * args.n} julgamentos (~{custo_juiz_min} min de juiz no pior caso). "
                "Releia os custos e rode de novo com --aceito."
            )
        tarefas = tarefas_julgaveis()[: max(0, args.coletar)]
        total_linhas = 0
        for i, tarefa in enumerate(tarefas, 1):
            print(f"\n[{i}/{len(tarefas)}] {tarefa['instance_id']} ...")
            saida = melhor_de_n(
                tarefa, n=args.n, modelo=args.modelo, base_url=args.base_url,
                chave=chave, temperatura=args.temperatura,
            )
            campeao = saida["campeao"]
            resumo = "nenhum patch valido" if campeao is None else f"campeao reward {campeao['reward']}"
            print(f"  pedidos={saida['n_pedidos']} unicos={saida['n_unicos']} -> {resumo}")
            total_linhas += salvar_rollouts(_registros_rollout(saida))
        print(f"\nrollouts: +{total_linhas} linhas em {ROLLOUTS_PADRAO}")
        return

    # unitario
    tarefas = {t["instance_id"]: t for t in tarefas_julgaveis()}
    tarefa = tarefas.get(args.tarefa)
    if tarefa is None:
        sys.exit(f"tarefa {args.tarefa} sem snapshot ou nao encontrada; veja as opcoes com --listar")
    print(f"tarefa {args.tarefa} — {args.n} candidatos via {args.modelo} ...\n")
    saida = melhor_de_n(
        tarefa, n=args.n, modelo=args.modelo, base_url=args.base_url,
        chave=chave, temperatura=args.temperatura,
    )
    for i, c in enumerate(saida["candidatos"], 1):
        if c.get("erro_api"):
            print(f"  candidato {i}: ERRO API: {c['erro_api']}")
        elif c.get("reward") == 0.0 and c.get("patch_bytes") == 0:
            print(f"  candidato {i}: sem diff (reward 0.0)")
        else:
            print(f"  candidato {i}: reward {c.get('reward')} ({c.get('patch_bytes')} B)")
    campeao = saida["campeao"]
    print(f"\nunicos julgados: {saida['n_unicos']}")
    if campeao is None:
        print("CAMPEAO: nenhum patch valido entre os candidatos.")
    else:
        print(f"CAMPEAO reward {campeao['reward']}: {_resumo_veredito(campeao['veredito'])}\n")
        print(campeao["patch"])
    gravadas = salvar_rollouts(_registros_rollout(saida))
    print(f"\nrollouts: +{gravadas} linhas em {ROLLOUTS_PADRAO}")


if __name__ == "__main__":
    main()
