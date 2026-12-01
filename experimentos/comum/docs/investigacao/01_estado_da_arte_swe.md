# 01 — Estado da arte em agentes de reparo de software (SWE-Bench family): o que serve para modelo pequeno + budget curto

**Escopo deste relatório:** técnicas com evidência quantitativa publicada (2024–2026) para fazer um agente
corrigir bugs reais em repositórios Python, aplicáveis ao nosso setup: modelo pequeno (Gemma 4),
~30 chamadas de tool e ~7 min por tarefa, sem loop externo além do que roda dentro do sandbox do agente.
**Gargalo-alvo:** G9 — edição plausível no arquivo certo com lógica errada (7/10 das falhas medidas).
Localização já não é o gargalo (9/10 falhas acertaram o arquivo exato do gold).

**Método:** pesquisa na internet (websearch/webfetch) sobre SWE-agent, Agentless, aider, OpenHands,
SWE-Gym, SWE-smith, Skywork-SWE, DeepSWE, R2E-Gym, SWE-RL (Meta), Nemotron (NVIDIA), mini-swe-agent,
Devstral, RepoGraph e os estudos de 2026 sobre "patches plausíveis mas incorretos". Todas as afirmações
numéricas abaixo têm URL.

---

## 1. Tabela-rank de técnicas

| # | Técnica | Evidência medida na literatura | Aplicabilidade | Como aplicar aqui (1 frase) |
|---|---|---|---|---|
| 1 | **Best-of-N de patches com seleção executável** (re-amostrar só a etapa de edição, validar cada candidato rodando testes) | DeepSWE-32B: 42,2% pass@1 → **59,0%** com Best@8–16 híbrido ([together.ai/blog/depswe](https://www.together.ai/blog/deepswe)); Skywork-SWE-32B: 38,0% → **47,0%** com best-of-8 ([arXiv 2506.19290](https://arxiv.org/abs/2506.19290)); SWE-Gym: 20,6% → **32,0%** com verificador treinado ([PMLR v267 pan25g](https://proceedings.mlr.press/v267/pan25g.html)); SWE-RL: 33,6% → 41,0% ao ir de 20 → 500 amostras com seleção por repro-test ([arXiv 2502.18449](https://arxiv.org/abs/2502.18449)) | **Alto** | Gerar 3 candidatos de edição re-usando o MESMO contexto de exploração (1 chamada cada, temperaturas 0/0.6/0.8), rodar pytest em cada e escolher por testes que passam + voto de maioria normalizado por AST. |
| 2 | **Teste de reprodução gerado, validado contra o código original** | Agentless (FSE 2025): gera N repros, descarta os que não reproduzem o bug no código sujo, escolhe o mais votado, usa como juiz de seleção; parte central dos 32% Lite @ $0,70 ([arXiv 2407.01489](https://arxiv.org/abs/2407.01489), [ACM](https://dl.acm.org/doi/10.1145/3715754)); SWT-bench: filtrar patches por repro-test gerado **dobra a precisão** do SWE-agent (~20% → 47,8%, recall 20%) ([arXiv 2406.12952](https://arxiv.org/abs/2406.12952)); SWE-RL: 1 repro-test = 38,8%, 20 repros = 41,0% (satura em ~20) | **Alto** | Antes de editar, pedir 3 repro-candidatos, rodar cada um no workspace SEM patch e manter só o que imprime "reproduzido"; esse repro vira critério de desempate entre patches. |
| 3 | **SFT/RL com trajetórias validadas — receita SWE-smith (bugs sintéticos que quebram testes)** | SWE-agent-LM-32B (Qwen2.5-Coder-32B + 5k trajetórias de bugs sintéticos): **40,2%** pass@1, 1 tentativa, sem verificador ([swesmith.com](https://swesmith.com/), [GitHub](https://github.com/SWE-bench/SWE-smith)); SWE-Gym: SFT com só **491** trajetórias levou 7,0% → 20,6% ([PMLR](https://proceedings.mlr.press/v267/pan25g.html)); SWE-RL Tabela 2: modelo base sem SFT acerta o FORMATO da edição em só 5,4% greedy / 44,6% com 20 amostras → 95%+ pós-SFT/RL ([arXiv 2502.18449](https://arxiv.org/abs/2502.18449)); DeepSWE: RL puro 200 passos levou 23% → 42,2% ([together.ai](https://www.together.ai/blog/deepswe)) | **Médio** (precisa de treino LoRA, mas a receita de dados é reproduzível localmente) | Injetar bugs sintéticos estilo SWE-smith nos 5 repos do painel (mutation que quebra 1+ teste), gerar trajetórias no formato SEARCH/REPLACE e treinar o LoRA do experimento 02 com isso. |
| 4 | **Interface de edição com guardrails (formato search/replace, lint, anti-repetição)** | SWE-agent: editor com guardrail de lint = **+7,7pp**, guardrail de sintaxe = +3pp; busca que devolve só nomes de arquivo vence grep com contexto ([arXiv 2405.15793](https://arxiv.org/abs/2405.15793)); aider: udiff cortou "lazy coding" do GPT-4-Turbo de 20% → 61% no benchmark de refatoração; "GPT é terrível com números de linha" ([aider unified-diffs](https://aider.chat/docs/unified-diffs.html), [edit formats](https://aider.chat/docs/more/edit-formats.html)); SWE-smith: ≥10 ações repetidas na trajetória = **89% de chance de falha** ([vídeo/paper swesmith](https://swesmith.com/)) | **Alto** | Escada de casamento SEARCH/REPLACE (exata → normalizada → indent-flex) + `py_compile` automático pós-edição + detector de chamada repetida no harness que injeta aviso na 2ª repetição. |
| 5 | **Política de budget "iteração primeiro" (turnos) com exploração comprimida (skeleton/repomap)** | Devstral-Small-24B: 30 turnos = 36,8%, **50 turnos = 46,8%**, 100 turnos = igual (plateau em ~50); patch vazio 7,6% → 0% com retries a temp 0,1 ([arXiv 2509.25193](https://arxiv.org/abs/2509.25193)); Skywork: 10 turnos = 28,2% → 25 turnos = 32,8% → 100 = 38,0% ([arXiv 2506.19290](https://arxiv.org/abs/2506.19290)); DeepSWE: escalar contexto 16k→128k dá ≤2pp — variância entre rollouts vale muito mais que tokens ([together.ai](https://www.together.ai/blog/deepswe)); repomap do aider (tree-sitter + PageRank, ~1k tokens): 26,3% Lite com 70,3% de acerto de arquivo ([aider repomap](https://aider.chat/docs/repomap.html), [blog tree-sitter](https://aider.chat/2023/10/22/repomap.html)); RepoGraph: +2,34pp plugado no Agentless ([arXiv 2410.14684](https://arxiv.org/abs/2410.14684)) | **Alto** | Teto duro de ~8 chamadas para exploração (mapa + skeleton do arquivo-alvo em vez de ler arquivo inteiro) e todo o resto reservado ao loop editar→testar→corrigir, com 2 chamadas de reserva. |
| 6 | **Poda de testes de regressão via LLM (definir o conjunto-P2P do juiz local)** | Agentless §3.3.2: LLM marca testes existentes que podem legitimamente mudar com o fix e os exclui antes de medir regressão ([ACM 10.1145/3715754](https://dl.acm.org/doi/10.1145/3715754)) | **Alto** | 1 chamada: dado o patch, perguntar "quais desses testes podem mudar de comportamento com esse fix?" e excluir só esses do guarda P2P local. |
| 7 | **Rodar a suíte COMPLETA de testes do repo no juiz local** (não só os test-files do PR) | ICSE 2026 "Are Solved Issues Really Solved?": **7,8%** dos patches "resolvidos" reprovam na suíte completa de testes de desenvolvedor; rodar tudo derruba 3,8–5,2pp dos relatos ([ACM 10.1145/3744916.3764576](https://dl.acm.org/doi/full/10.1145/3744916.3764576)) | **Alto** (ajuste no juiz local, 0 chamadas do modelo) | O `verificar_patch.py` já roda suíte completa — manter e tratar sub-suítes que dependem de rede/hardware como injulgáveis, não como reprovação. |
| 8 | **LLM-as-judge para seleção entre candidatos (pairwise)** | Nemotron 3.5 Super: N cópias paralelas + o próprio modelo como verificador pairwise (3 critérios, 2 ordens, torneio) → Verified 71,3% → 72,4% (+1,1pp com N=3), mas **+9,2pp em Terminal-Bench** e +9,9pp em subconjunto DeepSWE ([docs NVIDIA §3.11](https://docs.nvidia.com/nemotron/latest/nemotron/super35/evaluate.html)); DeepSWE: verificador sem execução (LLM) contribui parte do ganho híbrido ([together.ai](https://www.together.ai/blog/deepswe)) | **Médio** (ganho modesto em SWE especificamente — usar só como desempate) | Quando 2 candidatos empatam no pytest, 1 chamada de juiz compara os dois diffs contra a issue (aderência + efeitos colaterais). |
| 9 | **Testes diferenciais entre patches (PatchDiff)** | ICSE 2026: **29,6%** dos patches plausíveis divergem do oráculo em comportamento; receita: escolher funções-alvo por call-trace mais rasa, gerar 10 testes por alvo, reparar testes que falham no oráculo, filtrar flaky rodando 20× ([ACM 10.1145/3744916.3764576](https://dl.acm.org/doi/full/10.1145/3744916.3764576)) | **Baixo/Médio** (caro; adaptar versão mínima) | Versão mínima: quando A e B passam nos mesmos testes, pedir 1 teste que "passe em A e falhe em B" e rodar nos dois. |
| 10 | **Scaffold estruturado (ACI) — decisivo para modelo pequeno; bash-only pune modelos fracos** | mini-swe-agent (~100 linhas, só bash): Qwen2.5-Coder-32B = **9,0%** no bash-only vs 40,2% no scaffold SWE-agent ([benchleader bash-only](https://www.benchleader.com/benchmarks/swe_bench_verified), [swesmith](https://swesmith.com/)); paper Lita: a vantagem de scaffold pesado COLAPSA em modelos fortes (0,2pp no Opus 4) mas permanece em modelos fracos ([mini-swe-agent docs](https://mini-swe-agent.com/latest/)) | **Alto** (é uma decisão, não um custo) | Manter ferramentas estruturadas + observações compactas para o Gemma; não simplificar o harness para "só shell". |
| 11 | **Consciência de sobre-especificação dos testes ocultos** | STCG (2026): 23% de SWE-bench Verified têm testes que exigem detalhe não dito na issue; as 30 melhores submissões resolvem **31%** dessas vs 88% das demais; relaxando o teste, 61% dos patches reprovados passam ([arXiv 2611.31839](https://arxiv.org/abs/2611.31839)) | **Médio** (prompt + heurística) | Em tarefas com issue ambígua (docs_src!), a regra vira "copie o idioma do exemplo vizinho / comportamento canônico da lib", não "invente o comportamento mais razoável". |
| 12 | **Ensemble/roulette de modelos por turno** | mini-SWE-agent alternando GPT-5/Sonnet-4 por turno: 66,6% > 33% e 32% de cada um sozinho ([blog SWE-bench](https://www.swebench.com/post-250820-mini-roulette.html)) | **Baixo** (somos mono-modelo) | Só se o harness passar a aceitar um 2º modelo barato; caso contrário, ignorar. |
| 13 | **RL puro multi-turno com recompensa de execução** | DeepSWE (Qwen3-32B, RL sem SFT): 23% → 42,2% pass@1 com 200 passos; 71,0% pass@16 ([together.ai](https://www.together.ai/blog/deepswe)); SWE-RL: reward = similaridade difflib com o patch-oráculo sobre milhões de PRs ([arXiv 2502.18449](https://arxiv.org/abs/2502.18449)) | **Baixo** (infra de RL fora do nosso alcance imediato) | Reter como direção de médio prazo; o proxy barato é o item 3 (SFT em trajetórias de sucesso local). |
| 14 | **Two-stage retrieval+edit para modelos abertos (SWE-Fixer)** | SWE-Fixer-72B: 32,8% Verified com BM25+LLM para recuperação e cabeça de edição ([tabela no SWE-RL](https://arxiv.org/abs/2502.18449)) | **Baixo** (localização já não é nosso gargalo) | Ignorar por agora; re-visitar só se a taxa de arquivo-certo cair abaixo de ~90%. |

**Leitura da tabela:** as linhas 1, 2, 4, 5 e 6 atacam G9 dentro do budget atual e sem treinar nada;
a linha 3 é o único caminho que muda o modelo em si e tem receita de dados reproduzível localmente (SWE-smith).

---

## 2. As 5 técnicas com melhor razão impacto/esforço

### T1 — Best-of-N de edições com seleção executável (mesmo contexto, não nova exploração)

**Por que é top:** é a família com maior ganho acumulado na literatura (SWE-Gym +11,4pp; Skywork +9pp;
DeepSWE +16,8pp; SWE-RL +7,4pp de 20→500 amostras). O insight de budget crítico do Agentless e do
SWE-RL: **os N candidatos compartilham a fase de localização/contexto** — só a etapa de edição é
re-amostrada. Re-explorar o repo N vezes é inviável com 30 chamadas; re-amostrar a edição custa ~1
chamada por candidato.

**Passo-a-passo:**
1. Fase única de exploração → guardar o "contexto de edição": issue + trecho do arquivo-alvo (janela
   `±x` linhas ao redor dos pontos suspeitos, estilo Agentless) + assinatura das funções vizinhas.
2. Gerar 3 candidatos com o MESMO prompt de edição: temp 0 (greedy), 0.6, 0.8 (Agentless começa greedy
   e sobe a temperatura; SWE-RL usa temp 1.0 em larga escala).
3. Para cada candidato: aplicar num workspace descartável (cópia barata dos arquivos editados, não do repo
   inteiro) e rodar o subconjunto de testes relevante (arquivo de teste do módulo + repro-test da T2).
4. Ranking: (a) repro-test imprime "resolvido"; (b) nº de falhas de regressão = mínimo; (c) desempate por
   maioria normalizada (abaixo); (d) se ainda empatar, juiz LLM 1 chamada (T5).
5. Normalização para voto de maioria (Agentless §3.3.2): parsear AST do antes/depois, remover docstrings
   e comentários, unparsear, diff canônico → contar ocorrências → escolher o patch mais votado ENTRE os
   que passaram nos filtros (a maioria só desempata, nunca sobrepõe os testes).

**Pseudocódigo do orçamento (30 chamadas):**
```
explorar (≤8) → repro-test (2: gerar + validar no código sujo)
→ baseline pytest (1) → 3× editar (3) → 3× pytest por candidato (3)
→ loop de correção do melhor candidato (≤8: editar→pytest alternado)
→ desempate/juíz (≤2) → submit + verificação final (1–2)  [total ≈ 28]
```

### T2 — Repro-test gerado e FILTRADO contra o código original + poda de regressão

**Por que é top:** é o mecanismo que a literatura usa exatamente para o nosso G9 — transformar "plausível"
em "mudou o comportamento exigido". SWT-bench mostra que filtro por repro-test dobra a precisão da seleção.
O detalhe que separa Agentless de imitações ingênuas: o repro só é confiável se **reproduzir o bug no
código sujo**; repros que passam de cara são lixo e são descartados antes de julgar qualquer patch.

**Passo-a-passo:**
1. Gerar 3 repro-candidatos como scripts standalone (`python repro.py` → imprime `ISSUE_REPRODUCIDO`,
   `ISSUE_RESOLVIDO` ou `OUTRO_ERRO`), cada um em 1 chamada, com exemplo de formato no prompt.
2. Rodar os 3 no workspace SEM patch; manter só os que imprimem `ISSUE_REPRODUCIDO`.
3. Normalizar (tirar comentários/espaços) e escolher o mais frequente (maioria entre os válidos).
4. Se NENHUM repro validar: fallback — rodar a suíte pytest existente relativa ao módulo e usar o
   conjunto de testes que falham no código sujo como repro-substituto (comportamento do fallback do
   Agentless; também é o que o nosso loop 09 já faz de facto).
5. **Poda de regressão** (Agentless §3.3.2): 1 chamada com a lista de testes que passam no baseline →
   "quais podem legitimamente mudar com um fix correto desta issue?" → excluir esses do conjunto P2P do
   juiz local. Sem isso, o agente otimiza para "não mexer em nada" ou mente para si mesmo.
6. O repro escolhido entra no loop da T1 como critério de seleção e como guard-rail final antes do submit.

**Conexão com nossa evidência:** no painel 09b, todas as 10 resolvidas tinham `verificou antes de
entregar = sim`; as não-resolvidas com `verificou = não` (requests_6757, 7502, rich_3469, rich_3772,
fastapi_12942) são exatamente o alvo desta técnica — repro-test barato e obrigatório antes do submit.

### T3 — Guardrails de edição: escada SEARCH/REPLACE + anti-repetição + lint pós-edição

**Por que é top:** custo quase zero (código no harness, sem chamadas extras) e três achados fortes:
(a) SWE-agent: guardrail de lint no editor = +7,7pp e guardrail de sintaxe = +3pp — o editor que recusa
edição que não compila e devolve o erro ao modelo é um dos maiores ganhos documentados com GPT-4-level;
(b) aider: formato udiff/search-replace corta 3× o "lazy coding"; números de linha são veneno para LLMs
(aider interpreta hunks como search/replace ignorando `@@`); (c) SWE-smith: ≥10 ações repetidas = 89%
de falha — repetição é o melhor preditor barato de trajetória morta, e o nosso G3 (repetir chamadas)
já mostrou o mesmo padrão.

**Passo-a-passo:**
1. Prompt de edição pede blocos `<<<<<<< SEARCH / >>>>>>> REPLACE` com âncora curta copiada do `sed -n`
   (já é nossa prática); proibir números de linha no formato de edição.
2. Escada de casamento no aplicador (exata → whitespace-normalizada → indent-flex — já temos no fork;
   formalizar como lista ordenada com log de qual nível casou, para diagnóstico).
3. Pós-edição automática (sem chamada de modelo): `python -m py_compile` no arquivo editado; se falhar,
   o erro vai para o próximo turno do modelo SEM contar como chamada nova do modelo (é feedback de tool).
4. Detector de repetição no harness: mesma (tool, args-canônicos) 2× → injetar aviso "você repetiu a
   ação; tente outra estratégia"; 3× → bloquear a chamada e devolver erro de tool (o swegemma 0.2.7 já
   faz isso no swe-kit v0.3; estender para arg-canônico e não só byte-a-byte).
5. Se a edição aplicar mas deixar o arquivo com warning de sintaxe/pyflakes, o feedback volta ao modelo
   imediatamente (padrão ACI do SWE-agent).

### T4 — LoRA com receita SWE-smith local (bugs sintéticos que quebram testes + formato search/replace)

**Por que é top:** é o único item que muda o comportamento do modelo em vez do harness, e a evidência
de que isso importa para modelo pequeno é esmagadora: sem SFT no formato, o modelo base acerta o formato
de edição em 5,4% (SWE-RL Tabela 2); 491 trajetórias já dão +13,6pp (SWE-Gym); 5k trajetórias de bugs
sintéticos levam Qwen-32B a 40,2%. A receita SWE-smith é reproduzível nos nossos 5 repos e não depende
de infra pesada: **um environment por repo**, bugs sintéticos por mutação, filtrados por "quebra 1+ teste".

**Passo-a-passo (adaptação da receita SWE-smith ao experimento 02_lora):**
1. Um venv/ambiente por repo (já temos — `ambientes.py` com overlay por snapshot, correção G16).
2. Geração de bugs: 3 famílias, em ordem de fidelidade com bugs reais: (a) reverter o fix de PRs já
   mesclados nos nossos repos (equivalente SWE-smith "undo the PR"); (b) mutações semânticas guiadas por
   LLM (trocar `>`/`>=`, inverter condição, remover guard, trocar return) em funções com cobertura de teste;
   (c) deleção de função/branch.
3. Filtro executável: manter só o mutante que quebra ≥1 teste e não quebra a coleção da suíte
   (critério exato do SWE-smith: "keep tasks that break 1+ unit tests").
4. Gerar descrição de issue para o mutante (1 chamada LLM sobre o diff invertido).
5. Trajetórias: rodar nosso melhor agente (ou o loop 09) no mutante com teacher forte (GLM); manter só
   trajetórias que resolvem; **cap de 3 trajetórias por tarefa** (achado SWE-smith: repetir tarefa fácil
   degrada o modelo); descartar trajetórias com repetição longa (item T3-4).
6. SFT no LoRA: formato das respostas = blocos SEARCH/REPLACE (igual ao deploy), loss só nos tokens do
   assistente, contexto 8k+ (SWE-RL treina com 16k; nosso harness cabe em menos).
7. Avaliar no painel 19 com gate A/B antes de substituir (mesmo protocolo atual).

### T5 — Política de budget "iteração primeiro" com contexto comprimido (skeleton/repomap)

**Por que é top:** o nosso gargalo nº 1 em chamadas não é saber ONDE editar, é ter viradas de voltas
de sobra para ACERTAR a lógica. A literatura dá os dois números que calibram isso: Devstral (24B) melhora
de 36,8% → 46,8% entre 30 e 50 turnos e não melhora mais nada até 100; Skywork mostra +4,6pp só de 10→25
turnos; e DeepSWE mostra que escalar contexto (tokens) dá ≤2pp — turnos de feedback executável valem muito
mais que contexto maior. Com 30 chamadas, o desenho precisa garantir ~15 turnos de loop editar→testar.

**Passo-a-passo:**
1. Primeiro prompt JÁ contém: mapa comprimido do repo (estrutura de arquivos tipo `tree` do Agentless,
   ou repomap tree-sitter+PageRank com budget de 1k tokens) + issue + lista de arquivos candidatos.
2. Exploração por skeleton: ler o arquivo-alvo primeiro como **skeleton** (cabeçalhos de classe/função,
   estilo Agentless Fig. 2) e só baixar linhas da função suspeita (`sed -n` com janela) — 2 chamadas em
   vez de 6.
3. Teto duro de exploração: 8 chamadas (o swe-kit v0.2 já tem bloqueio de exploração — calibrar o teto
   com traces reais).
4. Regras de alocação do resto: repro-test cedo (T2), primeiro patch na chamada ≤10, cada volta do loop
   consome 2 chamadas (editar + testar) e SEMPRE produz feedback executável no contexto (nunca editar
   duas vezes seguidas sem rodar teste — é o anti-pattern que derrubou httpx_3672 e rich_3064 no painel
   09b com `verificou = não`).
5. Reserva de 2 chamadas no fim para re-edição de emergência após o juiz local reprovar; patch parcial
   válido > patch vazio (regra G2 já existente).
6. Métrica nova no trace: nº de voltas com feedback executável vs chamadas de exploração — correlacionar
   com resolve por tarefa (o painel 09b já coleta `verificou`; adicionar `voltas_exec`).

---

## 3. O que a literatura diz sobre o G9 ("plausível mas errado")

### 3.1 Diagnóstico: o problema é reconhecido e medido

- **ICSE 2026 — "Are 'Solved Issues' in SWE-bench Really Solved Correctly?"** ([ACM](https://dl.acm.org/doi/full/10.1145/3744916.3764576)):
  7,8% dos patches que passam nos testes ocultos do PR reprovam na suíte completa de testes de
  desenvolvedor; com testes diferenciais gerados (PatchDiff), **29,6% dos patches plausíveis divergem
  do patch-oráculo em comportamento** — e 82,7% dessas divergências NÃO são pegas pela suíte completa.
  As causas manuais: patches regressivos (14,3%), correções parciais (7,8%), mudanças irrelevantes de
  comportamento (3,9%), modificações erradas (2,6%). Isto é exatamente o nosso G9 sistematizado: o modelo
  escreve o fluxo quase certo (nosso requests_7328: fluxo certo, ordem de linhas diferente; fastapi_12942:
  67% das linhas do gold) mas diverge num detalhe que nenhum teste visível cobre.
- **STCG 2026 — "Spec-Test Coverage Gap"** ([arXiv 2611.31839](https://arxiv.org/abs/2611.31839)):
  23% das tarefas de SWE-bench Verified têm testes **sobre-especificados** (exigem detalhe que a issue não
  diz); as melhores submissões resolvem 31% dessas vs 88% das demais; relaxando o teste, 61% dos patches
  reprovados passam. **Implicação honesta para nós:** uma fração do G9 não é incapacidade do modelo —
  é ambiguidade da especificação. A resposta prática não é "pensar mais", é **imitar o idioma do repo**
  (comportamento canônico da lib, exemplo vizinho em docs_src) em vez de inventar o design mais razoável.
- **SWE-Bench+ / TestEnhancer** ([ACM 10.1145/3805760.3814924](https://dl.acm.org/doi/10.1145/3805760.3814924)):
  77,9% dos issues "comumente resolvidos" têm problemas de teste fraco/vazamento de solução; fortalecer os
  testes derruba as taxas em 27–36pp. Mensagem: os testes visíveis subverificam; por isso a literatura
  NÃO confia neles como único sinal.

### 3.2 Remédios usados na literatura, mapeados para o nosso setup

1. **Validação executável multi-sinal** (remédio principal — Agentless, SWT-bench, Otter
   ([PMLR](https://proceedings.mlr.press/v267/ahmed25b.html))): repro-test gerado + filtrado (reproduz no
   código sujo) + suíte de regressão COMPLETA (achado RQ1 do ICSE 2026: rodar tudo mata 7,8% de falso
   "resolvido") + poda dos testes que o fix pode legitimamente mudar. Nosso juiz local já roda a suíte
   completa (pós-G6/G16) — falta o repro-test filtrado e a poda.
2. **Seleção entre candidatos** (majority voting normalizado por AST — Agentless; verificador treinado —
   SWE-Gym; best-of-N híbrido — DeepSWE/Skywork; juiz LLM pairwise — Nemotron): só funciona se ALGUM
   candidato estiver certo — por isso passa@k é muito maior que pass@1 em todos os papers (DeepSWE:
   42,2% pass@1 vs 71,0% pass@16). Nosso G9 medido ("ordem de linhas diferente", "67% do gold") é
   exatamente a distribuição em que re-amostragem + seleção trabalha: o modelo acerta em alguma amostra
   mas não sempre.
3. **Testes diferenciais entre candidatos** (PatchDiff): versão adaptada ao nosso budget na linha 9 da
   tabela — gerar 1 teste que distinga dois candidatos empatados. Custo controlado porque só roda em empate.
4. **Mudar a distribuição do modelo** (SWE-smith, SWE-Gym, Skywork, DeepSWE, SWE-RL): todos convergem em
   "recompensa executável + dados em escala" — DeepSWE: 23% → 42,2% com 200 passos de RL puro;
   Skywork: log-linear com nº de trajetórias. Para nós, a versão barata é T4 (SFT com mutantes locais).
5. **Anti-ancoragem nos testes visíveis:** nosso painel 09b regrediu httpx_3672 e rich_3064 (✓→✗) quando
   o agente passou a iterar mais — sintoma clássico de otimizar para o pytest visível e quebrar
   comportamento não coberto. A literatura recomenda contra-medida dupla: (a) rodar a suíte completa
   (não só o arquivo de teste do módulo) a cada volta; (b) congelar um conjunto P2P do baseline e exigir
   que continue verde em TODA volta, com a poda da T2 só para os testes que o fix legitimamente muda.
6. **Scaffold estruturado para modelos fracos** (linha 10 da tabela): o mesmo Qwen2.5-Coder-32B faz 9,0%
   no mini-swe-agent bash-only e 40,2% no scaffold SWE-agent. Para o Gemma, cada camada de ACI compacta
   (busca que devolve só nomes de arquivo, janela de leitura curta, feedback de lint) vale pontos reais —
   a vantagem de scaffold cresce conforme o modelo fica menor (Lita/mini-SWE-agent).

### 3.3 O que NÃO vale a pena (evidência contrária)

- **Escalar contexto/tokens de saída:** DeepSWE mede ≤2pp de 16k→128k de contexto — o retorno está nos
  rollouts e na seleção, não em contexto maior.
- **LLM-as-judge como sinal principal:** Nemotron mede só +1,1pp em SWE-bench Verified com N=3 (embora
  +9pp em outras benches) — use como desempate, nunca como critério primário à frente de testes.
- **Suítes geradas como juiz absoluto:** SWEPatchTest ([arXiv 2610.18004](https://arxiv.org/abs/2610.18004))
  mede Joint Validation Rate ≤9,21% para o melhor gerador de testes — repro-test gerado é sinal de
  SELEÇÃO (ranqueamento relativo), não prova de correção absoluta; por isso sempre combinado com
  regressão completa + maioria normalizada.
- **Recursos emocionais no prompt** ("sou cego, dou gorjeta de $2000"): aider mediu que isso PIORA os
  resultados nos dois formatos de edição ([unified-diffs](https://aider.chat/docs/unified-diffs.html)).

---

## Resumo (5 achados mais importantes)

1. **Best-of-N de edições com seleção executável é a técnica com maior ganho comprovado** (SWE-Gym +11,4pp;
   Skywork +9pp; DeepSWE +16,8pp; SWE-RL 33,6→41,0%) — e cabe no nosso budget se os candidatos
   compartilharem a exploração e só re-amostrarem a edição (~1 chamada cada).
2. **Repro-test gerado SÓ É VÁLIDO se reproduzir o bug no código sujo** (Agentless); esse filtro dobra a
   precisão da seleção de patches (SWT-bench ~20%→47,8%) e é o antídoto direto do G9.
3. **G9 tem dois componentes**: divergência real do comportamento exigido (29,6% dos patches plausíveis
   divergem do oráculo — ICSE 2026) e teste oculto sobre-especificado (23% das tarefas — STCG 2026);
   para o segundo, a resposta é imitar o idioma do repo (docs_src), não inventar design.
4. **Para modelo pequeno, scaffold estruturado é decisivo**: o mesmo peso 32B faz 9,0% em bash-only vs
   40,2% em scaffold ACI; guardrails de lint no editor valem +7,7pp (SWE-agent) e repetição de ação é
   preditor de falha com 89% de precisão (SWE-smith).
5. **Mudar o modelo em si tem receita reproduzível**: bugs sintéticos que quebram 1+ teste (SWE-smith) +
   trajetórias validadas em formato SEARCH/REPLACE; sem esse SFT, modelos base acertam o formato da
   edição em só 5,4% (SWE-RL) — é o caminho do LoRA (experimento 02).
