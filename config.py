#!/usr/bin/env python3
"""Caminhos centralizados do projeto kaggle-gemma-competiton.

Desafio: Google - The Gemma 4 Developer Agent Competition (Kaggle).
Objetivo: post-treinar/configurar um agente Gemma 4 que corrige bugs reais
em repositorios Python (estilo SWE-Bench), entregando submission.zip.

Metodologia herdada do text-work:
  dados/        -> dados da competicao (tasks.jsonl, snapshots, grafos, ...)
  artefatos/    -> saidas geradas (analises, patches, resultados de avaliacao)
  src/          -> codigo do nucleo (download, analise, montagem da submissao)
  experimentos/ -> scripts de estudo/avaliacao
  submission/   -> a submissao em si (agent.yaml, prompts, skills, adapters)

Estrutura da submissao exigida pelo Kaggle:
  submission.zip
  ├── agent.yaml          REQUIRED (config ADK na raiz)
  ├── eval_config.yaml    budgets por tarefa (opcional)
  ├── configs/            sampling.yaml via !include
  ├── prompts/            system.md etc via !include
  ├── sub_agents/         sub-agentes (AgentTool) em YAML
  ├── adapters/           adapters LoRA (opcional, .safetensors)
  └── skills/             SKILL.md + scripts/ + resources/
"""

from pathlib import Path

import os

# Se KAGGLE_GEMMA_HOME estiver definido, usa esse como base
_home = os.environ.get("KAGGLE_GEMMA_HOME")
if _home:
    ROOT = Path(_home).expanduser().resolve()
else:
    ROOT = Path(__file__).resolve().parent
DADOS = ROOT / "dados"
ARTEFATOS = ROOT / "artefatos"
SRC = ROOT / "src"
EXPERIMENTOS = ROOT / "experimentos"
SUBMISSION = ROOT / "submission"

for p in (DADOS, ARTEFATOS, SRC, EXPERIMENTOS, SUBMISSION):
    p.mkdir(exist_ok=True)


def resolver(nome, pasta="artefatos"):
    """Resolve um caminho: procura em submission/, dados/, artefatos/ e na raiz."""
    for base in (SUBMISSION, DADOS, ARTEFATOS, ROOT, SRC):
        p = base / nome
        if p.exists():
            return p
    # se nao existe, aponta para o destino padrao
    return (DADOS if pasta == "dados" else ARTEFATOS) / nome


# caminhos principais
TAREFAS = DADOS / "tasks.jsonl"           # 129 tarefas publicas (com patch+testes)
HARNESS_README = DADOS / "HARNESS_README.md"  # guia tecnico do harness
LISTA_ARQUIVOS = ARTEFATOS / "lista_arquivos.json"
SUBMISSION_ZIP = ARTEFATOS / "submission.zip"  # zip final para enviar
RESULTADOS = ARTEFATOS / "resultados"     # saidas de avaliacao local

# constantes da competicao
MODELO = "gemma-4-31b-it-qat-w4a16-ct"   # default do starter kit (mais forte)
CONTEXTO_MAX = 32768                     # janela do vLLM nas 4x L4
LIMITE_ZIP = 3 * 1024**3                 # 3 GiB descompactado
TAREFAS_TESTE = "~120 (ocultas, repos privados)"
ORCAMENTO_TOTAL = "12 h para todas as tarefas (~6 min/tarefa)"
