# RELATORIO — os 5 investigadores: "5 agentes em paralelo conversando e testando hipoteses"

Data: 30/11/2026. Metodo: 5 investigadores independentes em paralelo (2 falharam por limite do modelo e foram relançados no GLM), + rodada de sintese/cruzamento. Pergunta da pessoa: **criar um harness com 5 agentes em paralelo, conversando entre si, testando hipoteses sobre a investigacao, lendo todo o repositorio e produzindo uma solucao plausivel.**

## 1. O que cada investigador entregou

| # | Papel | Entrega principal |
|---|---|---|
| 1 | Caso e placar | Problema preciso; placar verdadeiro (Kaggle: v1 0.12, v3 0.15, piso 0.20, topo 0.24; **v3_adapter/baseline/v6/v7 sem score registrado**); decomposicao das perdas (G9 logica errada 7/10; nao-editar; zeradores mecanicos); **descoberta: os paineis v6/v8/09/09b rodaram GLM, nao Gemma** (proxy `--canal zai` reescreve o modelo, `03_opencode/scripts/proxy_studio.py:231-235`) |
| 2 | O que da para construir (codigo + teste empirico) | `ParallelAgent` **EXECUTA** no google-adk 1.39.1 (2 ramos em 0,31 s, eventos em branches, `output_key` grava no state). Orcamento e UM por tarefa; `ExceptionGroup` derruba todos os ramos se 1 falha; nudge reinicia a arvore; `submit_patch` unico (ultima vence); callbacks sao silenciosamente ignorados; LlmAgent sem `model:` nao compila; `{chave}` inexistente = `KeyError` (usar `{chave?}`) |
| 3 | Literatura (papers + forum) | Debate/MoA/votacao: ganho modesto e condicional; **majority voting ~= debate; sem verificador nao escala; modelos pequenos homogeneos pioram** (SLM-MUX, Cost of Consensus, MAST); o que tem numeros em SWE e **best-of-N + verificador por teste** (Monkeys 15,9→56% com 250 amostras; Agentless 32% com selecao por teste), nao "5 conversando". **NENHUMA ablation de "5 investigadores paralelos comunicando" para modelo pequeno + arvore unica + sem concorrencia [NAO ENCONTRADO]** |
| 4 | Design | **Variante A**: `Sequential(scout → Parallel[5 read-only] → sintetizador-seletor unico escritor)` — **compilou de verdade**; com avisos: sem concorrencia no serving, orcamento 5x mais fino, cancelamento em cascata, compaction antecipada. **Variante B**: 1 agente + `triage` deterministica (os papeis 1, 2 e 5 viram codigo, custo 0) |
| 5 | Adversario e medicao | Kill list (17 itens); minimo que precisaria ser verdade (10 condicoes simultaneas); **medicao: +1 tarefa nao e certificavel — σ~1,5 → ~40 runs/braco; experimento minimo para KILLAR em k=2-3 com painel de 13-19**; priors: 5-paralelo dentro do Kaggle ~45% empate, ~35% piora, ~5% ganho real |

## 2. Reacao cruzada (acordos, mitos corrigidos, divergencias)

1. **Mito corrigido pelo Inv.2/Inv.4**: `ParallelAgent` nao e "fantasia" — ele existe no schema, **executa de fato** no ADK 1.39.1 e compila aninhado (Sequential → Parallel[5] → sintetizador). O que os hosts nao garantem ("we don't support parallel calls", forum 349) e a **concorrencia de inferencia no vLLM**: 5 ramos viram 5x fila no MESMO relogio. Ou seja: o paralelo e possivel mecanicamente, mas **nao compra tempo** — compra diversidade de hipoteses a custo de orcamento.
2. **Convergencia total nos bloqueios** (Inv.2 + Inv.4 + Inv.5): arvore unica, orcamento global sem rateio, cancelamento em cascata, nudge-restart, `submit_patch` unico, sem canal de mensagens (so `output_key`→`{chave}` + arquivos em `.git/agent/`), callbacks no-ops, sem 2o modelo, sem captura de patch por amostra.
3. **Convergencia com a literatura** (Inv.3): os multi-agentes que funcionam precisam de **concurrence + isolamento + verificador + orcamento proprio**; sem verificador, votacao/debate nao vence; em modelo pequeno homogeneo, piora (groupthink). O unico membro da familia "varios agentes" com numeros e **best-of-N sequencial + selecao por teste** — e o scorer nao permite entre amostras.
4. **Divergencia menor nao resolvida**: `compaction_interval` 5 (Inv.3/5, MINERACAO) vs 15 (Inv.2/4, notebook oficial). O valor real do scorer nunca foi confirmado pelo host; irrelevante para a decisao (em 14.336 tokens, ambos matam trajetorias longas).
5. **Descoberta do Inv.1 aceita pelos demais**: todas as nossas medicoes locais de agente (gate 24/11, paineis v6/v8/09) rodaram com GLM, nao Gemma. O A/B "prompt vale por cima do adapter" continua aberto e so o Kaggle responde.
6. **Inv.5 sobre este proprio experimento**: os 5 investigadores que produziram este relatorio funcionam como **breadth** (particao independente + sintese), nao como verificador de correcao — e "conversando entre si" sem barramento perde dedup/atribuicao/reconciliacao. Aplica-se ao scorer no mesmo sentido.

## 3. O que foi construido nesta pasta

| Variante | O que e | Status |
|---|---|---|
| `variantes/v9_harness/` | 1 agente + `triage` deterministica + classe→regras + verificacao fiel ao scorer | Compila; teste sugerido na esteira |
| `variantes/v9_sequential/` | Classificador (sem tools) → router (`{classification}`) | Compila; NAO medido |
| `variantes/v9_parallel5/` | **A sua ideia, no maximo que o scorer aceita**: `Sequential(scout → Parallel[5 read-only] → sintetizador unico escritor)`; 5 investigadores com hypotheses distintas (producing-side, multi-site, repro que EXECUTA em /tmp, non-library, adversario); canal por `output_key`→`{...?}` (sintaxe opcional evita `KeyError` se um ramo morrer); orcamento global 40 chamadas/5 min; so o sintetizador escreve e submete | **Compila no compilador oficial (11 yamls); NAO medido** |

## 4. Como decidir (sem gastar slot Kaggle)

```bash
PY=./.venv/bin/python
E="experimentos/10_esteira_harness/src/esteira.py"
$PY $E rodar --variante experimentos/11_harness_classificacao/variantes/v9_harness --nome controle --paralelo 3 --repeticoes 3
$PY $E rodar --variante experimentos/11_harness_classificacao/variantes/v9_parallel5 --nome paralelo5 --paralelo 3 --repeticoes 3
$PY $E comparar --a resultados/<controle> --b resultados/<paralelo5>
```

- **Metrica**: modos de falha (sem_patch, morte de contexto, chamada rejeitada, arquivo_errado) + `resolved` pareado + custo (chamadas/tokens/tempo). Nao decidir por ±1.
- **Matar o paralelo** se: `resolved` nao sobe E os modos mecanicos nao caem E o custo passa de ~1,5x. Esperado honesto segundo Inv.5: empate ou piora.
- **Kaggle**: hoje o unico envio com valor esperado comprovado e a base simples de 4 arquivos (linhagem 0.18-0.22) com cap de 5 min. `v9_*` so vai depois de vencer na esteira.

## 5. Resposta direta a pergunta da pessoa

**Dá para construir?** Dá — e esta construido (`v9_parallel5`, compila). **Vai aumentar a capacidade de resolver?** A evidencia medida (forum deste desafio, experimentos 06-11, literatura) diz que nao: sem concorrencia real no serving, os 5 ramos dividem o mesmo minuto e o mesmo pote de chamadas; sem verificador entre amostras nao ha selecao; e o unico mecanismo que entrega "mais agentes" de graca neste harness e **skill script deterministico** — que e a Variante B. A jogada racional: rodar o A/B da secao 4 (~30 min, custo ~US$0,10 no canal GLM) e deixar o placar decidir.
