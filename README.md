# kaggle-gemma-competiton

Solução da competição **Google - The Gemma 4 Developer Agent** (Kaggle).

> Post-treinar/configurar o Gemma 4 para virar um agente autônomo que corrige
> bugs reais em repositórios Python (estilo SWE-Bench), rodando offline em
> 4x L4 (96 GB de VRAM). Nota final: % de patches que passam nos testes ocultos.

**Prazo final: 2/12/2026.** Prazo de entrada e fusão de equipe: 25/11/2026.

## O que a submissão é

Um `submission.zip` com configuração declarativa (Google ADK):

| Arquivo | Papel |
|---|---|
| `agent.yaml` | agente raiz (codificador): 6 ferramentas + sub-agente analisador |
| `eval_config.yaml` | orçamento por tarefa (tempo, chamadas, turnos) |
| `configs/sampling.yaml` | temperatura, top_p, thinking budget |
| `prompts/system.md` | instruções do agente que corrige o bug |
| `prompts/analyzer.md` | instruções do investigador de código (só leitura) |
| `sub_agents/code_analyzer.yaml` | o investigador como AgentTool |

Modelo: `gemma-4-31b-it-qat-w4a16-ct` (o mais forte dos 4 permitidos).
Adapters LoRA ficam para uma fase futura (são opcionais).

## Estrutura (metodologia text-work)

```
config.py            caminhos centralizados
dados/               dados da competição (tasks.jsonl, grafos, embeddings, ...)
artefatos/           saídas geradas (lista de arquivos, análise, submission.zip)
src/                 código do núcleo (download, análise, montagem, validação)
experimentos/        scripts de estudo (listar arquivos, analisar tarefas, download)
submission/          A SUBMISSÃO (o que vai dentro do zip)
harness/             pacotes oficiais do scorer (swegemma, adk-submission, adk-eval-core)
```

## Como usar

```bash
# validar a submissão com o compilador OFICIAL do Kaggle
./.venv/bin/python src/validar_submissao.py

# montar o submission.zip
./.venv/bin/python src/montar_submissao.py

# analisar as 129 tarefas públicas
./.venv/bin/python experimentos/analise_tarefas.py

# baixar dados que faltam (retoma de onde parou)
./experimentos/baixar_tudo.sh
```

## Descobertas que guiam a solução

- 129 tarefas públicas: fastapi 67, rich 48, requests 13, httpx 1.
- Patches de referência: **mediana de 32 linhas, 1 arquivo** (p90: 4 arquivos).
- O scorer roda ~120 tarefas ocultas em sequência sob teto de 12 h;
  orçamento seguro: ~3,5 min/tarefa (overhead real ≥ 1,3 min).
- Se o agente não chamar `submit_patch`, o diff do diretório é usado como
  patch — trabalho parcial ainda pontua.
- `timeout_seconds` também limita o pytest da verificação → manter ≥ 180 s.
- Skills ADK exigem nomes em kebab-case; sintaxe `{var?}` de template não é
  suportada pelo ADK 1.36.1 do scorer.

## Próximos passos

1. Enviar o `submission.zip` e medir a nota real.
2. Rodar o notebook público do starter kit na GPU do Kaggle para ver o
   comportamento do agente sem gastar submissões.
3. v2: skills com scripts Python (receitas fixas que custam 0 token de LLM),
   calibrar orçamento conforme o comportamento observado.
4. v3: LoRA treinado nas 129 tarefas públicas (treino no Kaggle).
