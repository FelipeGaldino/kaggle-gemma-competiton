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
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "experimentos" / "comum" / "src"))
sys.path.insert(0, str(RAIZ / "experimentos" / "07_rlvr" / "src"))

DEFAULT_MODELO = "glm-5.3-flash"
DEFAULT_BASE_URL = "https://api.z.ai/api/paas/v4"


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
    """1a chave presente entre os nomes conhecidos; ausente -> SystemExit
    com mensagem clara ANTES de qualquer chamada de rede."""
    for nome in ("glm", "GLM_API_KEY", "ZAI_API_KEY"):
        valor = os.environ.get(nome)
        if valor:
            return valor
    carregar_env()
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
