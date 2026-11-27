#!/usr/bin/env python3
"""Servidor MCP GLOBAL do experimento 08: Best-of-N + SEARCH/REPLACE para
QUALQUER pasta de codigo (modo livre).

Registro (uma vez, vale para todo projeto OpenCode):
  opencode mcp add --global bestof_code -- <abs>/.venv/bin/python <abs>/experimentos/08_bestof_api/src/servidor_global.py

Tools:
  corrigir(problema, pasta, teste_comando?, n?) -> patch campeao (+verificacao)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

PROPRIO = Path(__file__).resolve().parent
sys.path.insert(0, str(PROPRIO))

import modo_livre as livre  # noqa: E402
import melhor_de_n as mdn  # noqa: E402
from mcp.server.fastmcp import FastMCP  # noqa: E402

mcp = FastMCP(
    "bestof_code",
    instructions=(
        "Ferramenta de correcao verificada por Best-of-N: gera N candidatos "
        "SEARCH/REPLACE com um modelo barato via API, converte para diff com "
        "numeros de linha calculados localmente e, se receber teste_comando "
        "(comando que FALHA com o bug e passa com o fix), PROVA a correcao em "
        "copia temporaria antes de devolver. Use quando o pedido for corrigir "
        "ou verificar um erro concreto em uma pasta de codigo Python. O diff "
        "volta pronto para aplicar com as ferramentas nativas de edicao; rode "
        "a suíte do projeto depois para garantir que nada quebrou."
    ),
)


@mcp.tool()
def corrigir(problema: str, pasta: str = ".", teste_comando: str = "", n: int = 3) -> str:
    """Corrige um bug concreto em qualquer pasta de codigo Python.

    problema: descricao do bug (o que esta errado e como deveria ser).
    pasta: pasta do projeto (default: diretorio atual).
    teste_comando: comando shell que FALHA com o bug e PASSA com o fix
      (ex.: 'python -m pytest tests/test_x.py -x'). Sem ele, o patch volta
      'nao_verificado' (encaixa no codigo, mas ninguem provou o fix).
    n: candidatos gerados (default 3).

    Devolve JSON: status, resolved, diff pronto para aplicar, custo, contexto.
    """
    mdn.carregar_env()
    try:
        chave = mdn.chave_api()
    except SystemExit as exc:
        return json.dumps({"status": "erro", "motivo": str(exc)}, ensure_ascii=False)
    resultado = livre.corrigir(
        problema, Path(pasta).expanduser(), teste_comando=teste_comando,
        n=max(1, int(n)), chave=chave,
    )
    return json.dumps(resultado, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    mcp.run()
