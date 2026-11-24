#!/usr/bin/env python3
"""Caminhos centralizados do projeto kaggle-gemma-competiton.

Desafio: Google - The Gemma 4 Developer Agent Competition (Kaggle).
Objetivo: post-treinar/configurar um agente Gemma 4 que corrige bugs reais
em repositorios Python (estilo SWE-Bench), entregando submission.zip.

Organizacao por experimentos (2026-11):
  experimentos/01_submissao_adk/  -> linha ADK do Kaggle (v1 0.12, v3 enviada)
  experimentos/02_lora/           -> treino do LoRA (kaggle/, runpod/, SFT)
  experimentos/03_opencode/       -> OpenCode melhorado (fork, loops de agente)
  experimentos/04_nova_solucao/   -> linha nova (design, swe-kit, repos estudados)
  experimentos/05_adapter_oficial/-> adapters oficiais (baseline 0.20 + v3 por cima)
  experimentos/comum/             -> serve a todos:
      src/       nucleo compartilhado (juiz verificar_patch, download de dados)
      avaliacao/ gate do A/B e avaliador ADK local
      dados/     dados da competicao (tasks.jsonl, snapshots, grafos, ...)
      artefatos/ saidas geradas (avaliacoes, gate, datasets SFT, submission.zip)
      harness/   pacotes oficiais do scorer (swegemma, adk-submission, adk-eval-core)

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

# pastas compartilhadas (experimentos/comum/)
COMUM = ROOT / "experimentos" / "comum"
DADOS = COMUM / "dados"
ARTEFATOS = COMUM / "artefatos"
HARNESS = COMUM / "harness"
NUCLEO = COMUM / "src"
AVALIACAO = COMUM / "avaliacao"

# conjunto de testes local (dados publicos da competicao, na raiz)
TESTES = ROOT / "data-tests"
SNAPSHOTS = TESTES / "snapshots"

# submissao ADK atual (experimento 01)
SUBMISSION = ROOT / "experimentos" / "01_submissao_adk" / "submission"

for p in (DADOS, ARTEFATOS, HARNESS, NUCLEO, AVALIACAO, SUBMISSION, TESTES):
    p.mkdir(exist_ok=True)


def resolver(nome, pasta="artefatos"):
    """Resolve um caminho: procura em submission/, dados/, artefatos/, nucleo e na raiz."""
    for base in (SUBMISSION, DADOS, ARTEFATOS, NUCLEO, ROOT):
        p = base / nome
        if p.exists():
            return p
    # se nao existe, aponta para o destino padrao
    return (DADOS if pasta == "dados" else ARTEFATOS) / nome


# caminhos principais
TAREFAS = TESTES / "tasks.jsonl"          # 129 tarefas publicas (com patch+testes)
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
