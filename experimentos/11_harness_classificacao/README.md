# Experimento 11 — harness construido: indexar + classificar + rotear (nucleo simples preservado)

Nasceu do desafio "estamos travados; faltava criar um harness que aumente a capacidade de resolver, indexando o problema e classificando-o". Esta pasta separa o que essa ideia tem de CONSTRUIVEL no scorer do que tem de medido.

## As 3 claims, separadas

1. **Criar um harness dentro da submissao.** Sim: a submissao e um agente ADK declarativo + skills com scripts deterministicos. O harness oficial (swegemma) NAO pode ser alterado; o que voce controla e o que roda DENTRO da tarefa. O que nao da para criar: mudar o scorer, adicionar 2o modelo, callbacks (registry fechado), paralelismo, verificador entre agentes, captura de patch por amostra.
2. **Indexar o problema.** Sim e medido: a skill `triage` (deterministica, sem LLM) extrai identificadores da issue, rankeia candidatos por grep+BM25 (IDF), lista pontos que mudam juntos, acha testes candidatos e `docs_src`. O indice semantico da competicao (grafo/embeddings) NAO ajuda (buscas vazias; 140/142 vazias). `.git/agent/*` fica invisivel ao patch.
3. **Varios agentes + classificar + rotear.** Parcial. No scorer todos os agentes dividem o mesmo working tree, a mesma janela de 32k e o mesmo orcamento; duplicacao de contexto empurra a compaccao; `SequentialAgent` tem bugs medidos (recomeca do stage 1; `ParallelAgent` insuportado); orcamento por agente nao existe. **Medido neste harness exato: multi-agente empata ou perde** (analyzer +1 ruido; pipelines 2,4x tokens e perdem; "qualquer coisa alem de system.md" -> 0.06-0.10 na LB).

## O que foi construido

- `variantes/v9_harness/` — **agente unico** + `skills/triage` + **classe que seleciona regras** (roteamento sem segundo agente) + orcamento budget-first + verificacao fiel ao scorer + issue fixada. Compila no compilador OFICIAL.
- `variantes/v9_sequential/` — **a sua ideia literalmente**, no formato que o scorer aceita: `SequentialAgent` = `classificador` (sem tools, `include_contents: none`, `output_key`) -> `router` (regras por `{classification}`). Compila. **NAO medido.** Existe para A/B contra `v9_harness`. Com base na evidencia, a expectativa e empate/perda; o valor e testar.

## A versao forte da sua ideia que sobrevive ao harness

Nao "varios agentes". Sim **classificar + indexar + rotear SEM duplicar contexto**:
- indice deterministico antes de tudo (`triage`), sem gastar modelo;
- classe -> quais regras aplicar (docs_src / CI-flavored / issue esparsa / multi-ponto / feature / bug);
- um agente que faz tudo, com pontos que mudam juntos, e selecao de patch por teste (1 fix + 1 teste + 1 reparo), nao best-of-N.

## O que tem chance de melhorar de fato (por que tem pontos)

Perder por mecanica e muito maior que por raciocinio. Seu esquema ataca o que esta perdendo: nao-editar, arquivo errado, ponto paralelo esquecido, chamada malformada, sem contexto, estouro. Estimativa honesta: reduzir ~30-50% dos modos de falha mecanica; em esperado ~+0-2 tarefas no LB, dentro do ruido. Nenhum harness publico replicado passa de ~10 tarefas.

## Como testar (25 min, sem gastar slot Kaggle)

```bash
# controle: sua v8  ·  tratamento: v9_harness  (e opcional v9_sequential)
./.venv/bin/python experimentos/10_esteira_harness/src/esteira.py rodar --variante <CONTROLE> --nome controle --paralelo 3
./.venv/bin/python experimentos/10_esteira_harness/src/esteira.py rodar --variante experimentos/11_harness_classificacao/variantes/v9_harness --nome v9harness --paralelo 3
./.venv/bin/python experimentos/10_esteira_harness/src/esteira.py comparar --a <controle> --b <v9harness>
```

Metrica: **modos de falha** (sem patch, morte de contexto, timeout, chamada rejeitada, arquivo errado, ponto paralelo esquecido) e tarefas, nao +-1. Ruido: ~1,5-3 tarefas/run. Criterio de matar: se nao reduz `sem_patch`+`arquivo_errado`+`chamada_rejeitada` e nao ganha em tarefas, descartar.

## Validacao feita aqui

- `validar_submissao.py` (compilador oficial): v9_harness OK; v9_sequential OK.
- `triage.py` testado num snapshot real (`requests_6592`): gold `src/requests/status_codes.py` no top-2; classe `bug_fix`. (Rankeamento lexico e aproximado; o agente CONFIRMA lendo.)
