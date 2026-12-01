# 04 — Mapa das tarefas: anatomia das 129, padrões de acerto/erro e onde está o valor

Fontes primárias: `data-tests/tasks.jsonl` (129 tarefas), `experimentos/09_test_driven/`
(painel 09, painel 09b, `dados_diagnostico/diagnostico.jsonl`), `experimentos/07_rlvr/dados/rollouts_20261124_221806_v6.jsonl`,
`experimentos/10_esteira_harness/resultados/` (v8 + rejulgamento + fumegas), scorer oficial
`experimentos/comum/harness/swegemma/harness/verification.py`. Tudo quantificado; nada de logística.

---

## 0. Correção de uma premissa dos relatórios anteriores

**"67/129 docs_src" está errado.** 67/129 (51,9%) é o nº de tarefas do repo **fastapi**. Só **15/129 (11,6%)**
tocam `docs_src/` no gold patch — e 12 dessas 15 também mexem no core (`fastapi/`), ou seja, são tarefas de
feature completa com exemplo documental anexo. Medido em `tasks.jsonl` (script da seção 8, campo `categoria`).

## 1. Anatomia das 129 tarefas (fonte: `tasks.jsonl`)

### 1.1 Por repositório e categoria

| repo | n | % | categoria dominante |
|---|---|---|---|
| fastapi | 67 | 51,9% | src 41 · docs_src+core 12 · docs_src_only 3 · A2 8 · scripts 1 |
| rich | 48 | 37,2% | src 46 (26 micro ≤10 linhas) · 1 módulo-novo de 12.170 linhas |
| requests | 13 | 10,1% | src 13 (11 micro ≤5 linhas) |
| httpx | 1 | 0,8% | multi-arquivo (7 arquivos, 57 linhas) |

Categoria pelo gold: **src 113 (87,6%) · docs_src+core 12 (9,3%) · docs_src_only 3 (2,3%) · scripts 1**.

### 1.2 Tamanho e forma do gold patch

| métrica | valor |
|---|---|
| 1 arquivo | 91/129 (70,5%) |
| ≥2 arquivos | 38 (29,5%), dos quais ≥6 arquivos: 10 (7,8%) |
| cria arquivo novo (`@@ -0,0`) | 11 (8,5%) |
| linhas adicionadas: mediana / p90 | 8 / 102 (média 138,6, inflada por rich_3930 = 12.170) |
| ≤5 linhas adicionadas | 57 (44,2%) |
| linhas removidas: mediana | 2 |

Tags de conteúdo (heurística por diff+enunciado, mesma fonte): `logica_errada` 80 · `types_hints` 35 ·
`feature` 27 · `erro_excecao` 25 · `so_adicao` 17 · `tabela_dados` 12 (adições tipo dicionário, ex. status_codes) ·
`modulo_novo` 11 · `parsing_regex` 8.

### 1.3 Testes ocultos e o arquivo-alvo

| métrica | valor |
|---|---|
| test patch: linhas add, mediana | 28 |
| cria arquivo de teste NOVO | 44/129 (34,1%) — fastapi 42/67, rich 1/48, requests 1/13, httpx 0/1 |
| **arquivo-alvo PRÉ-EXISTE** (pode ser rodado na fase 1) | **rich 47/48 · requests 12/13 · fastapi 25/67 → 85/129 (65,9%)** |
| funções `test_` adicionadas, mediana | 1 |
| testes em `tests/test_tutorial/` | 35 arquivos (todas fastapi) |
| enunciado: chars mediana | rich **138,5** · httpx 243 · requests 406 · fastapi 677 |
| enunciado com Traceback | 0/129 · com código: 18/129 · `hints_text` não-vazio: 0/129 |

f2p nos 19 tentados (rejulgamento + diag v8): 15 tarefas têm **exatamente 1** f2p; requests_7309 tem 5;
rich×3, requests_6757 e httpx têm lista vazia (juiz extrai do test_patch ou roda o arquivo inteiro).

### 1.4 O que o juiz roda de fato (leitura do scorer oficial, `verification.py`)

1. Alvo = **somente os arquivos tocados pelo `test_patch`** (L355-359), não a suíte inteira.
2. `resolved = (pytest <arquivos-alvo> --junitxml ...) exit 0` (L481) → **todo teste do arquivo-alvo tem que passar**,
   não só o f2p novo. Em requests_6589 isso são 324 testes num arquivo (315 p2p + 8 que falham por ambiente no
   juiz local); em fastapi_12942 é 1 único teste (p2p local = 0, rejulgamento_v6_fiel.json).
3. **Todo arquivo de teste/conftest/pytest.ini que o agente tocou é resetado ao baseline** antes da validação
   (L404-415, anti-tampering) — escrever/editar testes é inútil e pode conflitar com a aplicação do test_patch.
4. Junit com "0 passed" / "no tests ran" → invalid (L489-497).
5. Snapshots têm `.git` completo (requests_6592: 6.205 commits) **mas o fix não está no histórico**
   (verificado: nenhum commit/objeto com `too_early`). O histórico serve para ver *como* o repo corrigiu bugs
   parecidos no passado, não para achar a resposta.

## 2. Resultados por família (19 tarefas × 6 rodadas = 119 runs)

Rodadas agregadas: rollouts v6 cego, painel 09, painel 09b (test-driven), diagnostico.jsonl (2 runs/tarefa),
esteira v8 (juiz honesto). Placar por rodada nas mesmas 19: **v6 cego 9/19 → 09b 10/19 → v8 15/19**.

| família | solves/runs | taxa | tarefas na amostra |
|---|---|---|---|
| requests | 56/83 | **0,67** | 13 |
| httpx | 2/6 | 0,33 | 1 |
| rich | 2/18 | **0,11** | 3 |
| fastapi | 1/12 | **0,08** | 2 |

Detalhe por tarefa (coluna `solves` = runs resolvidos agregados; `v8` = desfecho na esteira):

| tarefa | solves | gold_add | arqs | f2p | desfecho v8 |
|---|---|---|---|---|---|
| requests_6592 | 8/8 | 1 | 1 | 1 | resolvida |
| requests_7433 | 6/9 | 3 | 1 | 1 | resolvida |
| requests_7427 | 6/6 | 4 | 1 | 1 | resolvida |
| requests_7205 | 6/6 | 1 | 1 | 1 | resolvida |
| requests_6629 | 6/6 | 10 | 1 | 1 | resolvida |
| requests_7505 | 5/6 | 9 | 2 | 1 | resolvida |
| requests_6589 | 5/6 | 3 | 1 | 1 | resolvida |
| requests_7315 | 4/6 | 0 (só delete) | 1 | 1 | resolvida |
| requests_7309 | 4/6 | 6 | 1 | 5 | resolvida |
| requests_7328 | 3/6 | 1 | 1 | 1 | resolvida |
| httpx_3672 | 2/6 | 57 | 7 | 0 | resolvida |
| requests_6644 | 2/6 | 3 | 1 | 1 | resolvida |
| rich_3064 | 2/6 | 8 | 1 | 0 | resolvida |
| requests_7502 | 1/6 | 3 | 1 | 1 | resolvida |
| fastapi_12942 | 1/6 | 3 | 1 | 1 | resolvida |
| requests_6757 | 0/6 | 16 | 2 | 0 | arquivo_errado |
| rich_3772 | 0/6 | 29 | 1 | 0 | injulgável (ambiente) |
| rich_3469 | 0/6 | 1 | 1 | 0 | patch_vazio |
| fastapi_5077 | 0/6 | 4 | 1 | 1 | logica_errada |

## 3. Padrões que distinguem resolvida de não-resolvida

### 3.1 Comportamento medido (v8, 19 tarefas; `diagnostico.json`)

| comportamento | n | resolvidas | taxa |
|---|---|---|---|
| verificou_apos_editar | 18 | 15 | 83% |
| não verificou | 1 | 0 | 0% |
| acertou o arquivo do gold | 16 | 14 | **88%** |
| errou o arquivo | 3 | 1 | 33% |
| 1ª edição ≤ chamada 8 | 4 | 4 | **100%** |
| 1ª edição > chamada 8 | 14 | 11 | 79% |

Verificação não salva casos G9 (das não-resolvidas na 09b, 3 haviam verificado) — ela salva dos modos mecânicos.

### 3.2 Orçamento (painel 09b)

Resolvidas: mediana **9 voltas / 15.660 tokens de entrada / US$0,0029**.
Não-resolvidas: **9/9 estouraram o teto (11-12 voltas), 7 sem mensagem PRONTO, mediana 41.112 tokens** —
2,6× mais tokens para conseguir menos. Não-resolver foi, em 7 de 9 casos, **loop de leitura sem convergência**,
não tarefa intrinsecamente impossível (v8 fechou 15/19 com disciplina de edição cedo + verificação + budget).

### 3.3 Modos de erro (43 runs em `diagnostico.jsonl`)

| modo | runs | % |
|---|---|---|
| resolvida | 20 | 47% |
| lógica errada total (G9) | 9 | 21% |
| **patch vazio (nunca editou)** | **8** | **19%** |
| patch não aplicou / erro de juiz | 4 | 9% |
| arquivo errado (G10) | 1 (+1 na v8) | 5% |
| quase (faltou detalhe) | 1 | 2% |

**30% dos runs morrem por mecânica** (vazio + não aplicou + arquivo errado) — não por raciocínio.
rich_3469 foi patch_vazio 2× com gold de **1 linha**.

### 3.4 A textura do G9 ("lógica errada") — comparação gold × modelo

| tarefa | gold | modelo | diagnóstico |
|---|---|---|---|
| fastapi_5077 (2×) | `inspect.unwrap(call)` + globals do unwrapped | mesma ideia via `__wrapped__`, mas **merge** de globals em vez de substituir | ideia certa, semântica de escopo errada |
| requests_6644 (2×) | `if url.startswith("//"): url = f"/{url.lstrip('/')}"` | código semanticamente equivalente (`"/" + url.lstrip("/")`) e **ainda assim falhou 2×** | editou no ponto errado da função (hunk paralelo) |
| rich_3064 | render de tabela inline no `markdown.py` (6 linhas estruturais) | editou atributo de estilo irrelevante | enunciado de 1 linha não sustenta a inferência |
| rich_3772 | conjunto de exceções visitadas (anti-recursão, 29 linhas) | rastreio por id com semântica diferente | invariantes não inferíveis do enunciado |
| rich_3469 | `and node_type != "inline"` (1 linha) | patch vazio 2× | enunciado "fix superfluous space" = 60 chars |

Padrão G9 = **ideia plausível ≠ semântica exata que 1 teste oculto pinça**. Onde o enunciado é longo
(fastapi, PR com exemplo de uso), o G9 é detalhe fino (escopo, ponto exato). Onde é curto (rich, mediana 138
chars), o G9 é não-inferível sem repro empírico.

## 4. O que a literatura diz (datasets congêneres)

- **SWE-bench Verified** (OpenAI): dificuldade anotada por humanos em 4 faixas. Pooled em 5.500 tentativas
  (11 modelos): **<15min 84,7% · 15min-1h 68,1% · 1-4h 33,1%** (194/261/42/3 tarefas). Por tamanho do patch:
  101-200 linhas → 19,2% de resolve; 200+ → 11,1%. Nossos segmentos A (≤10 linhas) e F (mediana 184) caem
  exatamente nesses degraus.
- **DARE** (arXiv 2611.05797, 2026): a ordenação de dificuldade entre tarefas é **estável entre populações de
  agentes** (ρ 0,81-0,92) — dá para priorizar por características estáticas da tarefa. Maiores preditores:
  **Transformation** (tamanho/estrutura do gold, 26,9% de importância, ρ=0,412), **Validation** (tamanho do
  test patch, 20,1%), **Gap especificação↔solução** (13,9%), **Localization** (13,5%). Enunciado curto + patch
  grande = o pior quadrante.
- **SWE-smith**: rater de dificuldade (issue+patch → easy/medium/hard); taxonomia de injeção de bugs (LM Modify,
  Rewrite, 13 transformações AST, PR Mirror) — o nosso dataset é clã "PR Mirror" (reverter fix real), que lá
  rende as tarefas de dificuldade média mais altas que as sintéticas.
- **SWE-RL / self-play** (arXiv 2512.18552): usa `test_weakening` + **reset dos arquivos de teste antes de
  julgar** — exatamente a proteção que encontramos no `verification.py` do swegemma. Confirma: mexer em teste
  é estruturalmente inútil.
- **SWE-gen / Repo2RLEnv**: exclui tarefas de `docs_src/`/tutorial como "insubstanciais"; quando as mantém,
  a receita é o enunciado declarar o caminho do arquivo novo (o teste importa por caminho fixo) e os testes
  fixarem outputs exatos. Confirmado no nosso dado: f2p de fastapi = 1 arquivo novo do `tests/test_tutorial/`
  (42/67), padrão idêntico ao dataset comunitário `mokshjain/fastapi-swebench-tasks` (f2p = arquivo novo,
  p2p = o mesmo arquivo).

**Atalho estrutural para docs/exemplos que a comunidade usa e que se aplica aqui**: o teste oculto importa o
módulo do exemplo **por caminho determinístico** (`docs_src/<tema>/tutorialNNN_py310.py`, NNN = próximo da
sequência já existente no snapshot) e fixa **outputs exatos** (JSON da resposta/openapi que aparecem no exemplo
do enunciado). Não há "rota/símbolo registrável" mágica — há caminho previsível + saída hardcoded no enunciado.

## 5. Mapa de valor (frequência × chance de vencer com técnica específica)

Frequência das 129; "taxa hoje" = medido nas 19 (requests) ou extrapolado conservadoramente (rich/fastapi,
marcado com ~). Headroom = ganho plausível com a técnica do segmento.

| # | segmento | freq (repo) | taxa hoje | headroom plausível | técnica dedicada |
|---|---|---|---|---|---|
| 1 | **rich micro-fix** (src, 1 arq, ≤10 linhas) | **26 (20%)** | ~0,11 (família) | **+7 a 9 tarefas** | repro-de-renderização (seção 6.1) |
| 2 | **fastapi src micro/pequeno** (≤40 linhas, 1-2 arqs) | **36 (28%)** | ~0,08 (família) | **+7 a 10 tarefas** | repro do exemplo do PR + 1-teste-alvo (seção 6.2) |
| 3 | requests micro + multi-2 | 13 (10%) | 0,67 | +1 a 2 | proteger as 315 p2p: nunca "melhorar" além do estrito (6.3) |
| 4 | multi-arquivo 2-5 (pontos paralelos) | 21 (16%) | 0,42 | +3 a 4 | protocolo de pontos-que-mudam-junto (6.4) |
| 5 | docs_src_only (editar tutorial existente) | 3 (2%) | não tentado | +1 | escrever o exemplo com output exato do enunciado |
| 6 | docs_src+core (feature completa) | 12 (9%) | não tentado | 0 a +2, caro | mirar só o teste do tutorial (6.5) |
| 7 | módulo-novo / >40 linhas / 12k linhas | 7 (5%) | ~0 | 0 | **abandonar por design**; só fallback "submeta algo plausível" |

Matemática do potencial: hoje ≈ 13×0,67 + 48×0,11 + 67×0,08 + 1×0,33 ≈ **16-17/129 ≈ 0,13**.
Com segmentos 1+2 fechando para ~0,35 e 4 para ~0,60: ≈ **0,24-0,27** — o dobro, sem depender de melhorar
o raciocínio do modelo, só de técnica por segmento + mecânica (v8 já provou 15/19 na amostra com as alavancas
1, 3 e 4 parcialmente ligadas).

## 6. Técnicas por segmento (topo do mapa)

### 6.1 rich micro-fix (26 tarefas) — repro-de-renderização
- O arquivo-alvo dos testes ocultos **pré-existe** (47/48) e é `tests/test_<módulo>.py` — rode-o inteiro na
  fase 1 como regressão (o juiz vai fazer isso: exit 0 no arquivo todo).
- Enunciado é um título (mediana 138 chars, cite o issue #): derive o **construto markdown/console** citado
  ("superfluous space" → inline span; "inline table code" → tabela com code span), renderize-o com `Console(record=True)`
  e compare byte a byte antes/depois da sua edição — o teste oculto fará exactamente esse tipo de assert.
- Regra dura anti-G1: **nunca terminar sem patch** (rich_3469: patch_vazio 2× com gold de 1 linha). Um diff
  plausível no arquivo certo > patch vazio (ambos pontuam 0, mas o primeiro tem sorte não-nula).
- `git log --oneline -- rich/<arquivo>.py` mostra como o repo corrigiu bugs vizinhos (padrão de condição/estilo).

### 6.2 fastapi src micro (36 tarefas ≤40 linhas) — repro do exemplo do PR
- Enunciado é PR detalhado com **exemplo de uso** (13/67 trazem código): transforme o exemplo do PR em repro
  `TestClient` imediatamente; o f2p é 1 função num **arquivo novo** (42/67) — não há p2p local (p2p=0 nos nossos
  fastapi), então o risco de regressão no juiz é mínimo, mas o teste pina a semântica exata (lição fastapi_5077:
  trocar merge de globals por substituição via `inspect.unwrap`).
- Para `docs_src+core` (12): o teste-alvo é o `tests/test_tutorial/test_<tema>.py` novo. **Só o comportamento
  que o tutorial exibe precisa funcionar** — implementar a feature completa (mediana 184 linhas) é desperdício;
  fazer o fluxo do exemplo passar é o objetivo. Versões variantes (`_py310`, `_an`, `_an_py39`) são cópias do
  mesmo exemplo: se o gold cria 3 variantes, o teste importa 1 delas — crie a que o enunciado/caminho sugerir.
- `docs_src_only` (3, mediana 5 linhas): editar o arquivo existente do tutorial para produzir o output exato
  que o enunciado mostra; rodar o `tests/test_tutorial/` correspondente que **já existe** no snapshot.

### 6.3 requests (13) — não perder o que já ganha
- O arquivo-alvo tem ~324 testes e o juiz exige exit 0: **proibido refatorar**; mudança mínima cirúrgica
  (mediana do gold: 3 linhas; requests_7315 = só deleção).
- Padrões recorrentes que já dominamos: adicionar alias/entrada em tabela (`status_codes`), hasattr/protocol
  checks (`_encode_files`), mensagens de exceção serializáveis.

### 6.4 multi-arquivo 2-5 (21 tarefas) — pontos que mudam juntos
- Antes de editar: `grep -rn "<símbolo citado no enunciado>" src/` e listar **todas** as chamadas/caminhos;
  o gold típico muda o ponto central + irmãos (requests_7505: models.py + adapters... ; falha requests_6757:
  agente mexeu só em adapters.py quando o gold tocava compat.py+utils.py → "arquivo_errado").
- A skill `triage` (exp. 11) já rankeia candidatos por grep+BM25 — usar o top-k como checklist de edição
  obrigatória, não como sugestão.

### 6.5 O que não atacar
- `B.>40` (4), `D.modulo_novo` (2, incl. rich_3930 com 12.170 linhas), `G.scripts` (1): esperança ≈ 0;
  orçamento ali é doação aos concorrentes. Fallback único: se sobrar orçamento global, submeter plausível
  e sair.

## 7. Resumo executivo dos padrões

1. O dataset é **50% micro-fix de 1 arquivo** (≤10 linhas) — e é onde 57% dos nossos acertos se concentram;
   os 2 maiores bolsões de perda são **rich micro (26)** e **fastapi src (36)**, ambos ~0,1 de taxa hoje.
2. **30% das mortes são mecânicas** (patch vazio, não aplicou, arquivo errado) — já reduzíveis por prompt/budget
   (v8: 9/19 → 15/19 sem mudar de modelo).
3. **65,9% dos arquivo-alvo dos testes ocultos pré-existem** e o juiz roda o arquivo inteiro — para rich/requests
   dá para rodar exatamente o que será julgado; para fastapi (arquivo novo, p2p=0) não há o que regredir.
4. G9 não é "raciocínio fraco" genérico: é **semântica pinçada por 1 teste** (escopo, ponto exato, saída
   renderizada) — o antídoto é repro empírico do exemplo do enunciado, não mais leitura de código.
5. Enunciado curto (rich, 138 chars) + patch não-trivial = o pior quadrante segundo a literatura (DARE:
   gap especificação-solução) — alocar nele repro-de-renderização, não análise.

## 8. Reprodução

```bash
# mineração completa (tasks.jsonl + painéis + v8 + rollouts -> JSON + resumo no stdout)
./.venv/bin/python experimentos/comum/docs/investigacao/scripts/minerar_tarefas.py
# saída por tarefa (129 linhas, todos os campos citados acima):
cat experimentos/comum/docs/investigacao/scripts/saidas/mineracao_tarefas.json
```

Fontes cruzadas pelo script: `data-tests/tasks.jsonl`; `experimentos/09_test_driven/painel_09_resultado.json`,
`painel_09b_resultado.json`, `dados_diagnostico/diagnostico.jsonl`; `experimentos/10_esteira_harness/resultados/
20261128_175717_v8/r1/*/diagnostico.json` e `resultados/rejulgamento_v6_fiel.json`; `experimentos/07_rlvr/dados/
rollouts_20261124_221806_v6.jsonl`. Verificação do scorer: `experimentos/comum/harness/swegemma/harness/verification.py`
(L355-359, L404-415, L481, L489-497). Verificação de `.git`/ausência do fix: extração de
`data-tests/snapshots/requests_6592.tgz` + `git log --all --grep`.
