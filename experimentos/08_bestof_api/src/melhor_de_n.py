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

import json
import os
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


def chamar_modelo(
    mensagens: list[dict],
    *,
    modelo: str = DEFAULT_MODELO,
    base_url: str = DEFAULT_BASE_URL,
    chave: str = "",
    temperatura: float = 0.8,
    max_tokens: int = 4096,
    timeout: int = 180,
) -> str:
    """1 chamada de chat/completions (OpenAI-compatible). Devolve o texto da
    resposta; HTTP != 200 ou resposta sem choices -> ErroAPI com detalhe."""
    url = f"{base_url.rstrip('/')}/chat/completions"
    resposta = requests.post(
        url,
        headers={"Authorization": f"Bearer {chave}", "Content-Type": "application/json"},
        json={
            "model": modelo,
            "messages": mensagens,
            "temperature": temperatura,
            "max_tokens": max_tokens,
        },
        timeout=timeout,
    )
    if resposta.status_code != 200:
        raise ErroAPI(f"HTTP {resposta.status_code}: {resposta.text[:200]}")
    corpo = resposta.json()
    choices = corpo.get("choices") or []
    if not choices:
        raise ErroAPI(f"resposta sem choices: {str(corpo)[:200]}")
    conteudo = (choices[0].get("message") or {}).get("content")
    if not isinstance(conteudo, str):
        raise ErroAPI(f"choices[0].message.content ausente: {str(corpo)[:200]}")
    return conteudo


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
) -> dict:
    """N chamadas ao modelo -> N candidatos -> juiz em cada patch UNICO
    (dedup: patch identico julga 1x) -> campeao = maior reward, empate
    menor patch. ErroAPI de uma chamada vira candidato marcado e NAO
    derruba o lote. Sem nenhum patch valido: campeao None (honesto)."""
    mensagens = montar_mensagens(tarefa["problem_statement"])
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
        patch = extrair_patch(texto)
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
        candidatos.append({"reward": jul["reward"], "patch_bytes": jul["patch_bytes"]})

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
            linha = {
                "task_id": reg.get("task_id"),
                "modelo": reg.get("modelo"),
                "patch": reg.get("patch"),
                "reward": reg.get("reward"),
                "resolved_robusto": reg.get("veredito", {}).get("resolved_robusto"),
                "f2p_passadas": reg.get("veredito", {}).get("fail_to_pass"),
                "f2p_total": reg.get("veredito", {}).get("total_f2p"),
                "regressoes": reg.get("veredito", {}).get("regressoes"),
                "erro": reg.get("veredito", {}).get("erro"),
                "erro_api": reg.get("erro_api"),
            }
            arq.write(json.dumps(linha, ensure_ascii=False) + "\n")
    return len(registros)
