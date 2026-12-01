# E2 — O loop test-driven cabe no orçamento do scorer? (re-simulação de teto, zero API)

Experimento E2 do plano (07_PLANO_DESENVOLVIMENTO.md, "Revisão por CUSTO DE TESTE") ·
pergunta **Q2** do 05_livro_razao_fraquezas.md · 29/11/2026 ·
**Nenhuma API foi chamada** — só parsing dos traces do painel 09/09b + mtime do filesystem.

- Script: `experimentos/comum/docs/investigacao/scripts/e2_budget.py`
- Dados brutos da simulação: `experimentos/comum/docs/investigacao/e2_budget_dados.json`

## TL;DR

**O teto de 30 chamadas / 7 min não amarra em nenhuma das 38 trajetórias do painel 09/09b.**
O loop test-driven do 09 usa no máximo **12 chamadas de ferramenta** e **105 s** de loop —
o gargalo de orçamento não é chamada nem o relógio do agente; é o **tempo de juiz/ambiente
da esteira** (o juiz do 09b consumiu 56 dos 72 min do painel). Critério de sucesso do plano
(≥70% sobrevivem a 30/7): **PASSA com folga (100%)** — mas só se o scorer tiver **entrega
antecipada**: sob semântica estrita de "só entrega no PRONTO explícito", sobrevivem 42%,
e 3 das 10 tarefas resolvidas do 09b morriam sem motivo orçamentário.

## Método

### Fonte e formato dos traces

Traces do experimento 09 (formato próprio, **diferente da esteira 10**): cada pasta em
`experimentos/09_test_driven/execucoes/<timestamp>_<tarefa>/` tem um `log_voltas.jsonl`
com eventos `inicio` / `modelo` / `acao` / `fim`. **Cada pasta contém exatamente uma rodada**
— as duas rodadas (09 = 8 voltas, 09b = 12 voltas) vivem em pastas separadas, mapeadas pelo
campo `pasta` de `painel_09_resultado.json` e `painel_09b_resultado.json` (19 tarefas × 2).
Nenhum trace mistura rodadas. (As 8 pastas fora dos dois JSONs são fumegas/retries de
28/11 pela manhã e 3 retries de httpx_3672 às 13:02 — fora do painel, ignoradas.)

### Como contei CHAMADAS DE FERRAMENTA (o campo do trace)

No agente 09 (`src/agente_test_driven.py`, `rodar_tarefa`), **1 volta = 1 chamada LLM que
produz exatamente 1 ação** (`_acao_da_resposta` faz parse de UM verbo por resposta; um
`RODAR` com shell composto ou um `EDITAR` com vários blocos continua sendo 1 execução).
O log registra:

- evento `"acao"` com campo **`acao`** ∈ {`LER`, `RODAR`, `EDITAR`} → **1 execução de
  ferramenta** (é este campo que conta como chamada);
- `PRONTO` aceito **não gera evento `acao`** (encerra o loop sem executar ferramenta) —
  conta como submit, não como chamada;
- resposta sem verbo válido gera `acao=""` + saída "COMANDO INVALIDO" (queima uma volta
  de LLM, executa nada): **11 voltas assim no 09b, 8 no 09** — contadas à parte.

Logo a conversão que o livro-razão pedia (**"1 volta = k chamadas"**) é **k = 1**:
`max_voltas=12` do 09b ≡ 12 chamadas no unitato do scorer. O total de execuções do 09b é
**180 chamadas em 19 tarefas** (mediana 11, mín 4, máx 12; LER 45 · RODAR 106 · EDITAR 29 ·
inválidas 11 — distribuição exata por tarefa na tabela).

### Como medi o TEMPO (os eventos do 09 não têm timestamp)

Os eventos do 09 não carregam timestamp; o relógio vem do filesystem (APFS, nanosegundos):

| âncora | arquivo | significado |
|---|---|---|
| `t0` | birthtime de `log_voltas.jsonl` | evento `inicio` — começa o loop do agente (já após setup/install) |
| `t_submit` | mtime de `patch_final.patch` | fim do loop — escrito logo após o break do PRONTO **ou da exaustão de voltas** (antes do juiz) |
| `t_fim` | mtime de `log_voltas.jsonl` | evento `fim` — após o juiz |

- **tempo do agente** = `t_submit − t0` (o que o orçamento do scorer deveria cobrir).
- **tempo do juiz** = `t_fim − t_submit` (contexto; fora do orçamento do agente).
- **1ª edição em segundos** = proxy: min(mtime) dos arquivos listados no patch dentro do
  sandbox (`EDITAR` reescreve o arquivo; o mtime é a última edição daquele arquivo) —
  superestima levemente o instante real da 1ª edição (estimativa pessimista, direção
  segura para teto). A **chamada da 1ª edição** vem direto do trace (exata).

**Validação do relógio**: os painéis rodam sequencialmente; a soma
(agente + juiz) de cada rodada fecha com o intervalo entre os estampões das pastas —
09: 50,1 min somados vs 50,4 min de span · 09b: 71,2 vs 71,7 min. O outlier confere com a
documentação: juiz de `rich_3772` (09b) = 46 min sozinho.

### Re-simulação do corte

Para cada teto (30 chamadas/7 min · 40/5 — par usado pela v1/v10 · 40/7), três semânticas
de sobrevivência:

- **A · completo**: a trajetória roda até o fim natural dentro dos tetos
  (`chamadas ≤ teto ∧ tempo_agente ≤ teto`) → patch entregue idêntico ao observado.
- **B · submit**: exigência de `PRONTO` explícito dentro dos tetos (leitura estrita do
  scorer: sem entrega antecipada).
- **C · patch não-vazio** (entrega antecipada): hunk de produção aplicado com sucesso
  (evento `EDITAR` com "OK em" — campo `saida_abaixo`) dentro dos tetos; no corte, entrega
  o melhor patch acumulado. Nas 4 execuções sem patch do 09b, ou não houve `EDITAR` bem-
  sucedido (requests_7502, rich_3469, fastapi_12942: 0 tentativas bem-sucedidas) ou todas
  as 4 tentativas falharam (requests_6757: "ERRO — nao encontrei o arquivo do SEARCH").

⚠️ Patch "real" vs contaminado: a rodada 09 (manhã de 28/11) ainda usava `git diff HEAD`
cheio — requests_6757/7502 têm patch de 272 B que é só contaminação de symlink
(`tests/certs/mtls/client/ca`) sem NENHUM `EDITAR` bem-sucedido; o fix
("patch honesto é vazio", docstring de `patch_do_workspace`) já vale na rodada 09b.
Por isso o critério C usa `EDITAR OK em arquivo de produção`, não `patch_bytes > 0`.

## Tabela por tarefa — painel 09b (12 voltas, a rodada alvo do Q2)

Chamadas = execuções de LER+RODAR+EDITAR · tempo = loop do agente (`t_submit − t0`) ·
"cN" = nº da chamada · coluna sobrevivência = **A · B · C** (completo · submit · patch) —
**idêntica nos tetos 30/7, 40/5 e 40/7** (nenhum teto amarra).

| tarefa | chamadas | tempo | 1ª edição | submit | sobrevive (A·B·C) | resolved_09b |
|---|---|---|---|---|---|---|
| requests_6592 | 4 | 14s | c3 | 14s (c6) | ✓ · ✓ · ✓ | ✓ |
| requests_6629 | 7 | 20s | c6 | 20s (c8) | ✓ · ✓ · ✓ | ✓ |
| requests_7309 | 7 | 31s | c3 | 31s (c9) | ✓ · ✓ · ✓ | ✓ |
| requests_7205 | 7 | 25s | c3 | 25s (c8) | ✓ · ✓ · ✓ | ✓ |
| requests_6589 | 6 | 20s | c3 | 20s (c8) | ✓ · ✓ · ✓ | ✓ |
| requests_6644 | 10 | 99s | c7 | 99s (c12) | ✓ · ✓ · ✓ | ✗ |
| requests_6757 | 11 | 35s | — (4 edits falharam) | — | ✓ · ✗ · ✗ | ✗ |
| requests_7315 | 11 | 74s | c5 | — (exauriu 12 voltas) | ✓ · ✗ · ✓ | ✓ |
| requests_7328 | 7 | 27s | c4 | 27s (c9) | ✓ · ✓ · ✓ | ✓ |
| requests_7427 | 12 | 105s | c6 | — (exauriu 12 voltas) | ✓ · ✗ · ✓ | ✓ |
| requests_7433 | 7 | 20s | c3 | 20s (c8) | ✓ · ✓ · ✓ | ✓ |
| requests_7502 | 12 | 66s | — (0 edits) | — | ✓ · ✗ · ✗ | ✗ |
| requests_7505 | 12 | 91s | c8 | — (exauriu 12 voltas) | ✓ · ✗ · ✓ | ✓ |
| httpx_3672 | 11 | 44s | c9 | — (exauriu) | ✓ · ✗ · ✓ | ✗ |
| rich_3064 | 9 | 41s | c8 | — (exauriu) | ✓ · ✗ · ✓ | ✗ |
| rich_3469 | 12 | 56s | — (0 edits) | — | ✓ · ✗ · ✗ | ✗ |
| rich_3772 | 11 | 41s | c10 | — (exauriu) | ✓ · ✗ · ✓ | ✗ |
| fastapi_12942 | 12 | 63s | — (0 edits) | — | ✓ · ✗ · ✗ | ✗ |
| fastapi_5077 | 12 | 35s | c3 | — (exauriu) | ✓ · ✗ · ✓ | ✗ |

Leitura dos tempos: 1ª edição entre **6 s e 94 s** (mediana ~20 s); submits entre 14 s e
99 s; **teto de 7 min = 420 s nunca chega a ser ameaçado** (máximo do loop: 105,4 s,
requests_7427 — que mesmo assim é RESOLVIDA e só exauriu voltas porque o harness cortou
em 12, não por tempo).

## Comparação — painel 09 (8 voltas)

| tarefa | chamadas | tempo | 1ª edição | submit | A·B·C | resolved_09 |
|---|---|---|---|---|---|---|
| requests_6592 | 4 | 12s | c3 | 12s (c5) | ✓·✓·✓ | ✓ |
| requests_6629 | 5 | 22s | c4 | 22s (c7) | ✓·✓·✓ | ✓ |
| requests_7309 | 7 | 23s | c3 | — | ✓·✗·✓ | ✗ |
| requests_7205 | 5 | 42s | c4 | 42s (c7) | ✓·✓·✓ | ✓ |
| requests_6589 | 7 | 20s | c4 | — | ✓·✗·✓ | ✓ |
| requests_6644 | 8 | 31s | c5 | — | ✓·✗·✓ | ✗ |
| requests_6757 | 7 | 35s | — | — | ✓·✗·✗ | ✗ |
| requests_7315 | 8 | 19s | c6 | — | ✓·✗·✓ | ✗ |
| requests_7328 | 7 | 63s | c6 | — | ✓·✗·✓ | ✗ |
| requests_7427 | 5 | 17s | c3 | 17s (c7) | ✓·✓·✓ | ✓ |
| requests_7433 | 6 | 60s | c3 | 60s (c7) | ✓·✓·✓ | ✓ |
| requests_7502 | 8 | 22s | — | — | ✓·✗·✗ | ✗ |
| requests_7505 | 8 | 68s | c6 | — | ✓·✗·✓ | ✓ |
| httpx_3672 | 8 | 20s | — | — | ✓·✗·✗ | ✗ |
| rich_3064 | 8 | 30s | — | — | ✓·✗·✗ | ✗ |
| rich_3469 | 8 | 35s | — | — | ✓·✗·✗ | ✗ |
| rich_3772 | 8 | 65s | — | — | ✓·✗·✗ | ✗ |
| fastapi_12942 | 7 | 27s | c6 | — | ✓·✗·✓ | ✗ |
| fastapi_5077 | 8 | 32s | c3 | — | ✓·✗·✓ | ✗ |

(máx 8 chamadas, máx 68 s — mesmo quadro: nenhum teto amarra.)

## Resumo por teto e semântica (19 tarefas por rodada)

| rodada | teto | A completo | B submit estrito | C patch não-vazio |
|---|---|---|---|---|
| 09b (12 voltas) | 30/7min | **19/19 (100%)** | 8/19 (42,1%) | **15/19 (78,9%)** |
| 09b | 40/5min | 19/19 (100%) | 8/19 (42,1%) | 15/19 (78,9%) |
| 09b | 40/7min | 19/19 (100%) | 8/19 (42,1%) | 15/19 (78,9%) |
| 09 (8 voltas) | 30/7min | 19/19 (100%) | 5/19 (26,3%) | 13/19 (68,4%) |
| 09 | 40/5 · 40/7 | 19/19 (100%) | 5/19 (26,3%) | 13/19 (68,4%) |

As colunas B e C são idênticas entre tetos porque **as 11 "mortes" do 09b sob B não são
orçamentárias**: nenhuma trajetória passou de 12 chamadas ou de 105 s — o agente é que não
convergiu (0–4 edições malsucedidas) dentro das 12 voltas que o harness impôs.

## Respostas às perguntas

### (a) Quantas % das trajetórias caberiam em 30/7 e em 40/?

**100% nas duas rodadas e nos três tetos** (30/7 · 40/5 · 40/7). A distribuição observada:
chamadas mediana 11 / máx 12 (folga de 2,5× sobre 30; 3,3× sobre 40); tempo do loop
mediana 41 s / máx 105 s (folga de 4× sobre 7 min; ~3× sobre os 5 min da v1). O teto de
chamadas do scorer (30–40) só começaria a morder se `max_voltas` subisse para ~2,5–3× o
valor testado — e mesmo aí o relógio chegaria primeiro (extrapolação linear pelo ritmo da
tarefa mais lenta, 8,8 s/volta: 30 voltas ≈ 264 s, 40 ≈ 352 s < 420 s, mas sem folga se o
pytest engordar).

### (b) As resolvidas do 09b sobrevivem?

**Sim — 10/10 sob A (trajetória completa) e 10/10 sob C (entrega antecipada)**: todas as
resolvidas usaram ≤ 12 chamadas e ≤ 105 s, e todas têm hunk de produção aplicado dentro do
teto. **Mas só 7/10 sob B (submit estrito)**: requests_7315, requests_7427 e requests_7505
**exauriram as 12 voltas sem nunca dizer PRONTO e ainda assim entregaram patch resolvido**
(o harness 09 roda `patch_do_workspace` após o loop, com ou sem submit explícito). Um
scorer que só entrega no PRONTO perderia essas 3 tarefas — 10/19 → 7/19, −30% do placar —
por política, não por orçamento.

### (c) O gargalo é chamada ou tempo?

**Tempo — mas não o tempo do agente: o tempo de juiz/ambiente.** Evidências:

1. No 09/09b, chamadas sobram (12/30) e o loop do agente é rápido (máx 105 s); o juiz
   consumiu **56,1 dos 71,7 min** do painel 09b (78%), com rich_3772 = 46 min sozinho.
2. No fumega da esteira onde o teto morde de verdade
   (`10_esteira_harness/resultados/20261129_121005_v8_fumega-treino2/relatorio.md`),
   as 2/9 falhas por `orcamento_tempo` (r3: requests_6757 465,1 s e rich_3469 423,6 s vs
   teto ~420 s) gastaram **apenas 19–21 de 30 chamadas** — estourou **tempo com chamadas
   de sobra**, exatamente o que o livro-razão (W4) suspeitava.
3. A diferença entre os dois mundos não é o loop (que é rápido nos dois) — é o que o
   relógio da esteira carrega além dele: instalação, pytest completo do juiz, colheita.
   Subir teto de chamadas não compra tempo; acelerar juiz/ambiente compra.

### (d) Qual teto recomendar e com qual política de entrega antecipada?

**Manter 30 chamadas / 7 min** (não subir para 40: zero evidência de demanda — nenhuma
trajetória passou de 12 chamadas) com estas três regras de política:

1. **Entrega antecipada obrigatória (best-so-far)**: ao cortar por chamadas OU tempo,
   entregar o melhor patch acumulado (`patch_do_workspace` sobre o estado do workspace),
   como o harness 09 já faz nativamente ao exaurir voltas — no 09b, **3 das 10 resolvidas**
   (requests_7315, requests_7427, requests_7505) só chegaram ao patch no fim natural do
   loop, sem PRONTO; na rodada 09 houve dois casos análogos (6589 e 6592 exauriram as 8
   voltas e foram resolvidas).
2. **Nunca exigir PRONTO explícito como condição de entrega** — é a diferença entre 42%
   e 100% de sobrevivência das resolvidas (7 → 10 tarefas no placar do 09b).
3. **Relógio do orçamento cobrindo só o loop do agente** (do `inicio` ao patch), excluindo
   setup/instalação e juiz; e o ataque ao tempo real deve ser no **juiz** (cache de
   baseline do G17-Q9; rich_3772 sozinho comeu 46 min), não no teto do agente.

Se o plano quiser consumir as 30 chamadas de verdade (subir `max_voltas` > 12), aí sim
faz sentido o fumega A/B de 2 braços × 3 reps que o Q2 já prescreve — o dado desta
simulação diz que o limitante será o relógio de 7 min no padrão pytest-atual, não o
contador de chamadas.

## Critério de sucesso do experimento

Plano: **≥70% das trajetórias sobrevivem a 30/7** → **PASSA**: 100% sob a semântica A
(trajetória completa) e 78,9% sob C (patch não-vazio com entrega antecipada). A única
leitura abaixo do corte (42%, submit estrito) é um achado de **política de entrega**, não
de orçamento — e é acionável de graça: mudar a regra de entrega do scorer.

## Limitações honestas

1. Os traces foram gerados com `max_voltas=12`: a "sobrevivência" diz que **nada observado
   seria cortado** pelos tetos — não mede o que o agente faria com 30 voltas de fato
   (o ganho 8→12 voltas foi 7→10 resolvidas; 12→30 é extrapolado, não medido).
2. Sem timestamp por evento no 09: tempos vêm de birthtime/mtime (validados contra os
   estampões das pastas, erro < 1%); 1ª edição em segundos é proxy pessimista (mtime da
   última edição do arquivo); a chamada da 1ª edição é exata do trace.
3. Patches da rodada 09 pela manhã incluem o diff contaminado pré-fix (272 B de symlink em
   6757/7502); o critério C usa `EDITAR OK em produção` e não contamina os números.
4. Painel de 1 execução por tarefa: o ruído do modelo (±2–3 tarefas) vale para o placar,
   mas os limites de orçamento medidos (≤12 chamadas, ≤105 s) têm margem tão grande que
   o veredito do teto é robusto a esse ruído.
5. A unidade "chamada" do scorer da esteira pode diferir em detalhe (ex.: ferramentas
   internas de leitura); aqui 1 volta = 1 ação de ferramenta é propriedade verificada do
   harness 09 (`_acao_da_resposta` aceita um verbo por resposta).
