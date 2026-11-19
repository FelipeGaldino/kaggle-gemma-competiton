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

## Loop de iteração (RSI) — inspirado no 1º lugar do ARC-AGI-3

O campeão do ARC-AGI-3 venceu com harness + iteração, não só com o modelo:
`Rodar → coletar traces → analisar falhas → propor mudança → revisão → A/B → aceitar/reverter`.
Aqui o loop é:

```bash
# 1. roda o agente num subconjunto de tarefas públicas
./experimentos/ab_test.sh <submissao_A> <submissao_B> <modelo_ollama> <task_id...>

# 2. lê a taxonomia de falhas dos traces
./.venv/bin/python src/analisar_traces.py artefatos/ab/A_<task>

# 3. muda o prompt / sub-agentes e repete
```

O `analisar_traces.py` mede: chamadas por ferramenta, chamadas **redundantes**,
em que chamada houve a 1ª edição, se chamou `submit_patch`, se perguntou ao
usuário (anti-padrão: não há humano) e quantas vezes delegou ao analisador.

Proxy local: Qwen 2.5:7b via Ollama (tool calling funciona e é rápido o
suficiente). A qualidade não é a do Gemma 4 31B — serve para testar a
**mecânica** e a obediência ao prompt, não a nota final.

| Campeão ARC | Equivalente aqui |
|---|---|
| Reviewer system (agente read-only quando travado) | `sub_agents/code_reviewer.yaml` (chamado só após editar ou após 2 falhas) |
| RSI com A/B | `experimentos/ab_test.sh` + `src/analisar_traces.py` |
| RL para casos difíceis | LoRA com GRPO/SFT nas tarefas públicas (fase 3) |
| Compressão/infra/speculative decoding | ❌ proibido: modelo e vLLM são fixos pelo Kaggle |

## Fase 3: LoRA (aperfeiçoar o modelo)

A competição aceita adapters PEFT (`adapters/<nome>/adapter_config.json` +
`adapter_model.safetensors`, rank ≤ 128, zip < 3 GiB). O equivalente permitido
ao que o campeão fez com o modelo:

1. **SFT/destilação**: gerar trajetórias boas nas 129 tarefas públicas (com o
   próprio Gemma 4 31B + verificação pelos testes) e treinar um LoRA nelas.
2. **RL (GRPO)**: usar os testes públicos como recompensa verificável
   (passa/não passa) para treinar raciocínio nos casos difíceis.
3. Treino no Kaggle (GPU grátis), validação local com o harness, envio do
   adapter junto com a submissão.

## Próximos passos

1. Enviar o `submission.zip` e medir a nota real.
2. Rodar o notebook público do starter kit na GPU do Kaggle para ver o
   comportamento do agente sem gastar submissões.
3. v2: skills com scripts Python (receitas fixas que custam 0 token de LLM),
   calibrar orçamento conforme o comportamento observado.
4. v3: LoRA treinado nas 129 tarefas públicas (treino no Kaggle).
