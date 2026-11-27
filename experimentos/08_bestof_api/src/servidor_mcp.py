#!/usr/bin/env python3
"""Servidor MCP do experimento 08: expoe o Best-of-N + juiz como tools do OpenCode.

Registro (da raiz do repo):
  opencode mcp add bestof_api -- <abs>/.venv/bin/python <abs>/experimentos/08_bestof_api/src/servidor_mcp.py

As tools ficam disponiveis como bestof_api_listar_tarefas, bestof_api_melhor_patch
e bestof_api_julgar_patch em qualquer sessao do projeto. Este servidor e FINO:
toda a logica vive em melhor_de_n.py (testada); aqui so embrulha em JSON.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

PROPRIO = Path(__file__).resolve().parent
sys.path.insert(0, str(PROPRIO))

import melhor_de_n as core  # noqa: E402
from mcp.server.fastmcp import FastMCP  # noqa: E402

mcp = FastMCP(
    "bestof_api",
    instructions=(
        "Ferramentas do experimento 08 (Best-of-N via API + juiz do repo). "
        "Use listar_tarefas para ver os task_ids julgaveis; melhor_patch gera N "
        "patches com o modelo de API e devolve o campeao julgado (custo: N chamadas "
        "de API + ate N julgamentos de 1-2 min cada — prefira n=2..4); "
        "julgar_patch avalia um patch avulso com o juiz (1-2 min, com cache)."
    ),
)


def _erro(msg: str) -> str:
    return json.dumps({"erro": msg}, ensure_ascii=False, indent=2)


def _achar_tarefa(task_id: str):
    for t in core.tarefas_julgaveis():
        if t.get("instance_id") == task_id:
            return t
    return None


@mcp.tool()
def listar_tarefas() -> str:
    """Lista os task_ids com snapshot (julgaveis pelo juiz do repo)."""
    ids = [t.get("instance_id") for t in core.tarefas_julgaveis()]
    return json.dumps({"tarefas": ids}, ensure_ascii=False, indent=2)


@mcp.tool()
def melhor_patch(task_id: str, n: int = 4) -> str:
    """Best-of-N: gera n patches com o modelo de API (padrao GLM), julga cada
    patch unico com o juiz e devolve o campeao + resumo dos candidatos.
    Custo: n chamadas de API e ate n julgamentos (1-2 min cada, com cache)."""
    tarefa = _achar_tarefa(task_id)
    if tarefa is None:
        return _erro(f"tarefa {task_id} sem snapshot ou nao encontrada; use listar_tarefas")
    try:
        chave = core.chave_api()
    except SystemExit as exc:
        return _erro(str(exc))
    saida = core.melhor_de_n(tarefa, n=max(1, int(n)), chave=chave)
    return json.dumps(
        {
            "task_id": saida["task_id"],
            "modelo": saida["modelo"],
            "n_pedidos": saida["n_pedidos"],
            "n_unicos": saida["n_unicos"],
            "campeao": saida["campeao"],
            "resumo": [
                ("ERRO API: " + c["erro_api"]) if c.get("erro_api")
                else {"reward": c.get("reward"), "patch_bytes": c.get("patch_bytes")}
                for c in saida["candidatos"]
            ],
        },
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
def julgar_patch(task_id: str, patch: str) -> str:
    """Julga um patch avulso na tarefa dada (juiz robusto do repo, com cache
    em disco). Devolve reward + veredito (resolved, f2p, regressoes)."""
    tarefa = _achar_tarefa(task_id)
    if tarefa is None:
        return _erro(f"tarefa {task_id} sem snapshot ou nao encontrada; use listar_tarefas")
    cache = core.CacheVereditos(core.CACHE_PADRAO)
    resultado = core.julgar_patch(tarefa, patch, cache)
    return json.dumps(
        {
            "task_id": task_id,
            "reward": resultado["reward"],
            "veredito": resultado["veredito"],
            "resumo": core._resumo_veredito(resultado["veredito"]),
        },
        ensure_ascii=False,
        indent=2,
    )


if __name__ == "__main__":
    core.carregar_env()  # chave do .env da raiz antes de qualquer tool
    mcp.run()  # transporte stdio
