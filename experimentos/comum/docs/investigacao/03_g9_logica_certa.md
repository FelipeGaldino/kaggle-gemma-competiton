# Investigação 03 — G9: como fazer o agente acertar a LÓGICA do patch

> Missão: atacar o G9 ("arquivo certo, lógica errada") de frente. Sub-causas com
> evidência de trace, técnicas da literatura (2025–2026) com ganho medido, loop
> de reparo de ~30 chamadas e o experimento barato que confirma/falsifica.
> **Nota metodológica que muda o diagnóstico:** parte do "7/10" veio do juiz
> doente do gate 24/11 — os dados honestos apontam uma assinatura de G9 mais
> estreita e mais tratável.

---

## 1. O número "7/10" está contaminado — o G9 real é outro (e menor, e mais fundo)

O laudo de 28/11 (`GARGALOS_HARNESS.md` §taxonomia) classificou 7 das 10 falhas
do painel v6 como G9. Mas esse placar veio do **juiz doente** (G12: sandbox
importando o pacote errado). O re-julgamento fiel (`resultados/rejulgamento_v6_fiel.json`
e tabela em `10_esteira_harness/docs/Anotacoes.md`) mostra que **5 dos 7 patches
do v6 eram comportamentalmente corretos**. Eu conferi patch-a-patch contra o gold
em `data-tests/tasks.jsonl`:

| tarefa | patch do agente v6 vs gold | re-julgado fiel | classificação honesta |
|---|---|---|---|
| requests_7433 | aplicou o fix literal do issue na condição certa (`models.py` prepare_body) | **✓** | falso G9 (juiz doente) |
| requests_7502 | `elif hasattr(fp, "read")` — equivalente ao gold | **✓** | falso G9 |
| requests_7505 | helper `is_supports_read()` + troca nos **2 sites** — equivalente ao gold | **✓** | falso G9 |
| requests_7328 | `resp.history = [h for h in hist if h is not resp]` — equivalente ao gold | **✓** | falso G9 |
| fastapi_5077 | loop `while hasattr(call, "__wrapped__")` (cadeia inteira) — equivalente ao gold | **✓** | falso G9 no v6; **G9 REAL na rodada v8** (desembrulho de 1 nível) |
| rich_3469 | `ImageItem.__rich_console__`: removeu espaço final do ícone — hipótese por palavra-chave | **✗** | **G9 REAL** |
| rich_3772 | seen-set + guards em `extract` — mesma ideia do gold; o set NÃO é propagado nas chamadas recursivas | injulgável local (G17) | inconclusivo local, risco de detalhe |
| fastapi_12942 ("67% do gold") | `Annotated` tratado antes do `Union` — equivalente ao gold | **✓** | falso G9; **a métrica "cobertura do gold" é enganosa** |

Três conclusões que os relatórios anteriores não registraram:

1. **Quando o agente acerta o contrato, ele acerta até com arquitetura diferente**
   (7505/7328/5077: soluções equivalentes, não cópias). O problema nunca foi
   "não sabe escrever o patch" — é **não saber qual comportamento é exigido**.
2. **"67% das linhas do gold" não significa "faltou detalhe"**: o patch de
   fastapi_12942 era equivalente e passou; requests_6592 foi RESOLVIDA com 0% de
   sobreposição. Cobertura de linha não é objetivo; fail_to_pass é.
3. O G9 genuíno, nas rodadas com juiz honesto, tem **uma assinatura única**:
   o agente **editou, verificou, ficou VERDE — e o teste oculto reprova mesmo
   assim**. Verificação que não falsifica. Os casos:

- **fastapi_5077 (v8)** — acertou arquivo e as DUAS funções; na segunda usou
  desembrulho de 1 nível. O teste oculto embrulha 2× (`passthrough(passthrough(...))`).
  O trace v8 (`resultados/20261128_175717_v8/r1/fastapi_5077/eventos.jsonl`) mostra:
  *"write a repro in /tmp mimicking the hidden test"* → *"4 tests passed in
  test_dependency_wrapped.py"* → *"All pass. Now check git status/diff and submit."*
  Repro próprio e testes existentes só exercitam wrapper único → verde falso.
- **rich_3469 (v6)** — hipótese por palavra-chave ("superfluous space" → procurou
  espaço em `ImageItem`). O único teste rodado (`test_inline_code`) falha no
  baseline; o trace v6 registra: *"Confirmed: test_inline_code fails on the
  pristine baseline too — pre-existing and unrelated... Submitting"*. **Nenhuma
  repro do sintoma do issue** (render de tabela). Nas rodadas novas o mesmo alvo
  produziu 3 comportamentos distintos: não-editar (v8: 28/30 leituras; v10:
  16/40 até estourar tempo), arquivo errado (fumega r2: `align.py`) e **arquivo
  certo/função errada** (fumega r1: `TableElement` box padding em vez da
  condição `new_line`/`inline` em `__rich_console__`) — desfecho `logica_errada`
  em `20261129_121005_v8_fumega-treino2/r1`.
- **requests_6757 (v8/v10)** — editou o CI e "verificou" com `test_help.py`,
  que não exercita nada do diff (gate verde-qualquer). Prima-irmã do G9: a
  verificação não tem relação de conteúdo com o patch.

E o que o in-repo já provou sobre o antídoto: **"verificou após editar" → 88%
de resolução no v8 (15/17) vs 12,5% sem verificação no painel 09**. O loop com
feedback de execução já converteu requests_7328/7433/7505 de ✗ para ✓ no 09b.
Ou seja: a alavanca não é mais "criar o hábito de verificar" — é **tornar a
verificação falsificadora**.

### Sub-causas do G9 (taxonomia final, com evidência)

| # | sub-causa | mecanismo | casos com citação |
|---|---|---|---|
| S1 | **Repro próprio não reproduz o caso adversário do teste oculto** | o issue descreve um mecanismo ("like get_type_hints"); o teste oculto compõe o mecanismo N≥2 vezes (duplo wrap, proxy, recursão); repro de 1 nível passa pré-e-pós-fix | fastapi_5077 v8: "4 tests passed... All pass" e repro com wrapper único |
| S2 | **Hipótese por palavra-chave do issue (superficial matching)** | sintoma citado ("superfluous space") dispara busca léxica e edição no primeiro lugar plausível, sem executar o sintoma | rich_3469 v6: edit em `ImageItem` trailing space; rich_3469 fumega r1: `TableElement` |
| S3 | **Especificação dentro do arquivo errada** (função/ordem/bloco) | fluxo entendido, ponto de inserção errado: método irmão (`send()` vs `request_url()`), ordem invertida (`hist.append` antes de `resp.history = hist[:]`), bloco grande que apaga linha necessária | requests_6644 (09: fix em `send()`, o teste chama `a.request_url(p, {})` direto); requests_7328 1ª rodada 09 (self-reference); requests_7315 (09: removeu `url = request.path_url` junto com o if); rich_3772 v6 (set não propagado na recursão) |
| S4 | **Verificação sem relação de conteúdo com o diff** | pytest verde de módulo não-tocado usado como gate de entrega | requests_6757 v8: `test_help.py` como gate para edição de CI |
| S5 | **Exploração que nunca vira edição** (consome o orçamento que impediria o reparo) | sem "repro vermelho" obrigatório, o agente lê indefinidamente | rich_3469 v8 (28/30 leituras) e v10 (16/40, `orcamento_tempo`); padrão medido no 09: desistências consomem ~29,8k tokens vs ~16,5k das resolvidas |
| S6 | **Validation retreat** (editar o teste para forçar verde) | conflita com o test_patch do juiz → "4 out of 4 hunks ignored" | requests_7309 (09: removeu `"no_equals": True` do teste parametrizado) — a literatura chama exatamente isso de *validation retreat* |

(A S1–S3 são lógica-errada propriamente dita; S4–S6 são falhas do PROCESSO que
produzem o mesmo placar e são resolvidas pelo mesmo loop.)

---

## 2. O que a literatura (2025–2026) mede sobre transformar "1 chute" em "N tentativas com feedback"

**a) Repro do issue antes do patch, com falha obrigatória pré-fix (test-driven repair).**
O guia do SWE-agent/libro (https://arxiv.org/abs/2406.12952) manda *"always
start by trying to replicate the bug... re-run the repro after fixing"*; só
instruir isso já subiu SWE-bench de 15,9% → 18,5% sem nenhuma outra mudança.
O braço mais forte vem do Otter/TDD-Bench (https://arxiv.org/abs/2502.05368): gerar
fail-to-pass **a partir do issue** funciona em 31,4% single-shot e 37% em
ensemble (pass@5 = 44%), e filtrar patches por esses testes dá **precisão
65–92% com recall 30–41%** nos 22 melhores sistemas do leaderboard — ou seja,
um repro sintético é um verificador forte o suficiente para separar patch
correto de incorreto. O e-Otter (https://arxiv.org/abs/2508.06365, ICSE'26) adiciona a peça que
mata a S1: um crítico que exige que o repro **"falhe pela razão certa"** (a
mensagem do issue), não por ImportError/TypeError acidental.

**b) Multi-candidato + seleção por execução (best-of-N).**
CodeMonkeys (https://arxiv.org/abs/2501.14723): cada candidato edita o repo
**junto com um script de teste próprio** ("two-sided debugging": o teste tem que
falhar pré-fix e passar pós-fix); com 10 candidatos, seleção aleatória = 45,8%,
majority-voting com os testes gerados ≈ top-10 do leaderboard, e seleção por
state-machine com execução dos testes contra cada candidato = **57,4%**
(o oracle de cobertura é 69,8%) — a seleção recupera ~metade do gap sozinha.
R2E-Gym (https://arxiv.org/abs/2504.07164): pass@1 34,4% → Best@26 **51,0%** com verificador
híbrido; achados quantitativos que valem ouro para o nosso orçamento:
- **testes de regressão sozinhos são insuficientes** (47,4% vs 51,0% — exatamente
  a nossa S1/S4);
- **testes gerados por agente com acesso ao repo > testes zero-shot** (51,0% vs 48,8%);
- menos de **20% dos testes gerados são discriminativos** e ~10% são tóxicos
  (passam patch errado, falham patch certo) → por isso o voto tem que ser
  combinado com filtro de regressão e com desempate por diff menor;
- **rolouts de agente-de-teste são mais baratos e rendem mais que rolouts de
  agente-de-patch** (+5 test-rollouts rendeu mais que +5 patch-rollouts).

**c) Self-repair com feedback de execução e course-correction.**
SWE-PRM (https://arxiv.org/abs/2509.02360): um verificador de PASSO (não só do patch final)
corrigindo a rota no meio da execução subiu SWE-bench Verified de **40,0% →
50,6%**; a taxonomia de erros deles (logic error, wrong file, incomplete edit,
redundant action, test error) é praticamente a nossa S1–S6. SWE-Search
(https://arxiv.org/abs/2410.20285, ICLR'25): MCTS com value-function (+23% rel. em 5 modelos);
a função de valor acerta 73% e o debate de seleção 84% — e o insight operacional:
sem feedback explícito pós-ação, os restarts geram ações idênticas (o nosso
rich_3469 lendo 28 arquivos é o mesmo sintoma). O estudo empírico de falhas
(https://arxiv.org/abs/2509.13941, análise manual de 150 casos) mede que **~65% das falhas são
"flawed reasoning"** — incluindo o *superficial matching* por palavra-chave da
nossa S2 — e que falhas consomem **3,5× mais passos** que acertos; propõe
Expert-Executor (supervisor que re-deriva o contrato quando o executor trava),
resolvendo 22,2% dos casos até então intratáveis.

**d) Memória de patches vizinhos do MESMO repo.**
Repository Memory (https://arxiv.org/abs/2510.01003): ferramentas `SearchCommit/ExamineCommit`
sobre o histórico de commits do próprio repo (BM25 em mensagem + diff) melhoram
localização com exemplos reais de como o repo conserta problemas parecidos —
no nosso caso, o snapshot do Kaggle TEM o `.git` completo (confirmado nos 19
tgz de `data-tests/snapshots/`): `git log --oneline -20 -- <arquivo-alvo>` é um
"few-shot de patches vizinhos" de graça, sem índice nem rede. ExpeRepair
(https://arxiv.org/abs/2506.10484) formaliza o resto (memória episódica de repros/candidatos +
semântica de insights); ReinFix (https://arxiv.org/abs/2506.23100) mostra o ganho de buscar
tríades (buggy, fix, causa-raiz) — +32 bugs em Defects4J V1.2 sobre SOTA.

**e) Contrato deduzido dos testes existentes.**
O Otter localiza os arquivos de teste do módulo e usa a estrutura deles para
moldar o teste novo (top-10 do arquivo de teste certo: 83,6%). No nosso domínio
isso tem um equivalente barato: **o teste oculto quase sempre modifica/adição em
um arquivo de teste que JÁ EXISTE no snapshot** (7315, rich_3469, 5077: o
`test_patch` toca `tests/test_adapters.py`, `tests/test_markdown.py`,
`tests/test_dependency_wrapped.py`/`forward_reference_type.py` — todos existem
ou têm irmãos óbvios). Ler o teste existente vizinho do módulo tocado revela
nomenclatura, fixtures e o ESTILO de asserção (chamada direta `a.request_url(p, {})`,
snapshot de render, composição de wrappers) — o contrato sem ver o diff.

---

## 3. O loop de reparo proposto (cabe em ~30 chamadas)

Filosofia: **o repro do issue é o spec; o resto é regressão.** Cortar leitura
ampla (nada de CHANGELOG/CHANGELOG-adjacente), ir direto ao arquivo via
símbolo+testes vizinhos, e gastar o orçamento salvo em N tentativas com
feedback. Fases com tetos duros (o diagnosticador já mede as flags
`criou_rascunho`/`verificou_apos_editar` — as novas fases viram flags
verificáveis).

```
FASE A — CONTRATO (chamadas 1–6) · teto: 6
 1–2  setup skills (fixo, como hoje)
 3    UM comando: grep -rn "<símbolo central do issue>" src/ tests/ --include=*.py
      → arquivo-alvo + ARQUIVO DE TESTE VIZINHO de graça
 4    ler janela da função-alvo (sed -n, ≤50 linhas) + 1 teste existente vizinho
      (anotar: estilo de asserção, fixtures, como o módulo é chamado)
 5    ESCREVER+RODAR repro do cenário literal do issue (run_command, /tmp via heredoc)
 6    GATE: repro tem que FALHAR/divergir pré-fix.
      Se não falha → o repro não é o spec → reescrever (1×). Não editar código ainda.

FASE B — PATCH MÍNIMO + FEEDBACK (7–12) · teto: 6
 7    EDITAR com âncora de 3–6 linhas; alterar o MENOR bloco possível
      (anti-S3: nunca mover linhas fora do escopo do problema)
 8    rodar repro → ler assertion da saída
 9–11 se falhar: reparo dirigido pela mensagem (máx. 2 ciclos; 1 edit + 1 rodada cada)
      Se 2 ciclos não verdegem: VOLTAR À FASE A (re-derivar contrato),
      NÃO editar às cegas (anti-loop do 2509.13941)
 12   repro verde OBRIGATÓRIO para sair da fase

FASE C — ESTRESSAR O CONTRATO (13–17) · teto: 5 ← o passo novo, anti-S1
 13–14 derivar a FAMÍLIA adversária do mecanismo citado no issue e escrever
       repro_2: composição N≥2 do mecanismo (duplo-wrap, proxy __getattr__,
       recursão/ciclo, ordem/contagem de elementos) + 1 caso "não deve mudar"
 15    rodar repro_2
 16–17 reparar se falhar (1 ciclo)

FASE D — 2º CANDIDATO (só se FASE C falhou OU contrato ambíguo) · teto: 5
 18–22 gerar 1 patch alternativo MÍNIMO (outro ponto/outro mecanismo) e rodar
       O MESMO repro_2 nele; escolha: (1) passa no repro_2 e repro_1,
       (2) menor diff, (3) passa no teste-vizinho existente
       (versão compacta do majority-voting do CodeMonkeys: 2 candidatos × 2 repros)

FASE E — REGRESSÃO + GATE DE CONTEÚDO (23–26) · teto: 4
 23    pytest APENAS do arquivo de teste vizinho do módulo tocado
       (não a suíte inteira — tempo; e investigar pré-existente com git stash se falhar)
 24    GATE DE CONTEÚDO: a saída do teste citou símbolo/arquivo do diff?
       (anti-S4: pytest verde irrelevante NÃO conta como gate)
 25    git diff --stat + higiene: nada de tests/, nada de binário/symlink no diff
       (o falso 'ca' de requests_7433/6757 saiu por aqui)
 26    git log --oneline -15 -- <arquivo-tocado>  ← few-shot grátis do histórico do repo

FASE F — ENTREGA (27–28)
 27    submit_patch · 28 get_status (patch_size>0; senão re-editar com o que sobrou)
 29–30 reserva de reparo final
```

Custo da FASE D: só entra em ~1/3 das tarefas (falha em C ou ambiguidade real) —
orçamento médio fica ~24–28 chamadas, dentro dos 30.

### Os prompt-keys que mudam (concreto, pronto para colar)

1. **Repro falsificador (anti-S1/S2):**
   > "Antes de editar, execute o cenário EXATO do issue como script. Ele tem que
   > falhar ou divergir no código sem patch. Se passa pré-fix, o seu repro não é
   > o spec — reescreva-o. Um repro que só passa não prova nada."
2. **Família adversária (anti-S1):**
   > "Derive do issue COMO o teste oculto vai estressar o mecanismo: se fala de
   > wrappers/desembrulho ('like X da stdlib'), componha 2+ níveis; se fala de
   > proxies, simule __getattr__; se fala de história/ordem, verifique ordem E
   > contagem de cada elemento; inclua 1 caso que NÃO deve mudar."
3. **Padrão em todos os sites (anti-S3, caso 7505/5077):**
   > "Se o comportamento descrito vale para um valor, ele vale para TODO caminho
   > por onde esse valor passa: encontre todos os sites com o mesmo padrão e
   > cubra todos (ex.: leitura em _encode_params E _encode_files; globalns em
   > get_typed_signature E get_typed_return_annotation)."
4. **Gate de conteúdo (anti-S4):**
   > "A verificação final só vale se a saída do pytest citar o arquivo, a função
   > ou a mensagem que o seu diff altera. Teste verde de módulo não-tocado não é
   > gate."
5. **Teto de exploração (anti-S5):**
   > "Na chamada 8 você precisa de um repro vermelho; na 12, a primeira edição.
   > Leitura além disso é proibida — se não convergiu, edite a hipótese mais
   > provável e deixe o repro falsificar."
6. **Proibido tocá-lo** (já existente, manter e fazer o gerador de diff descartar
   qualquer `tests/`): anti-S6.
7. **Histórico como few-shot (novo, barato):**
   > "Antes da primeira edição, rode `git log --oneline -15 -- <arquivo>` e, se
   > houver commit parecido, `git show <sha> -- <arquivo>` para ver COMO este
   > repo conserta esse tipo de bug."

---

## 4. O que testar primeiro — experimento que falsifica ou confirma

**Passo 1 (viabilidade, horas, quase zero de agente): "f2p sintético por tarefa".**
Para as 19 tarefas do painel, gerar 1 repro por issue com a GLM (script fora do
agente: issue + repo + até 2 iterações de reparo com o crítico do e-Otter:
"fude pela razão certa?"), e medir: repro falha pré-fix **e** passa com o gold
aplicado (o juiz da esteira já roda gold vs baseline — `verificar_patch.py`).
- **Confirmar** se ≥12/19 tarefas têm repro f2p válido (a Otter dá 31–37% em
  SWE-bench Verified geral; com os issues do nosso painel, que quase todos trazem
  snippet ou comportamento concreto, esperamos bem mais).
- **Falsificar** a estratégia inteira se <50%: sem repro válido, o loop N não
  tem sinal e o gargalo volta a ser capacidade bruta do modelo.
Custo: 19 repros × ~3 chamadas pequenas ≈ centavos.

**Passo 2 (A/B dirigido na esteira, 1 dia de execução local):**
variante **v11 = v8 + os 7 prompt-keys + tetos por fase** (os tetos viram regras
de prompt; as flags `criou_repro_falhou_pre_fix` e `gate_de_conteudo` entram no
`diagnostico.py`). Rodar na esteira:
```
esteira.py rodar --variante v11 --tarefas fastapi_5077 rich_3469 requests_6757 \
    requests_6644 requests_7315 requests_7328 rich_3772 --repeticoes 2
esteira.py rodar --variante v11 --repeticoes 2          # painel completo
esteira.py comparar --a <run v8 congelado> --b <run v11>
```
- **Confirma** se fastapi_5077 (S1), rich_3469 (S2/S5) e 6757 (S4) viram ✓ sem
  regredir as 12 estáveis, com as flags novas acendendo nas tarefas convertidas.
- **Falsifica** se o G9 persistir nos mesmos pontos **com** repro vermelho
  pré-fix rodado (aí o sinal existe e o modelo não consegue usá-lo → o próximo
  degrau é seleção externa de 2 candidatos, não prompt).
- Métrica secundária que decide o destino da FASE D: quantas tarefas consomem a
  fase (se >50%, o orçamento de 30 precisa de rearranjo).

O custo das 4 rodadas acima é o mesmo regime já rodado nesta máquina (o painel
19×1 do v8 consumiu 281 chamadas e ~US$0,30 de API em chamadas de agente).

---

## 5. Resumo dos 5 achados principais

1. O "G9 7/10" do painel v6 veio do juiz doente: 5 dos 7 patches v6 são
   equivalentes ao gold (conferi um a um contra `tasks.jsonl`). O G9 real nas
   rodadas honestas tem UMA assinatura: **verificou, ficou verde, e o teste
   oculto reprova** (fastapi_5077 v8, rich_3469 v6/fumega).
2. Sub-causas finais: S1 repro não reproduz o caso adversário (duplo wrap/proxy);
   S2 hipótese por palavra-chave do issue; S3 função/ordem/bloco errados dentro
   do arquivo certo; S4 gate verde sem relação com o diff; S5 exploração sem
   edição (rich_3469: 28/30 e 16/40 chamadas de leitura); S6 editar teste.
3. "Cobertura do gold" é métrica inválida: fastapi_12942 passou com 67% de
   sobreposição e requests_6592 passou com 0%. O único objetivo é fail_to_pass.
4. Literatura dá números para o desenho: repro-from-issue como filtro tem
   precisão 65–92% (Otter); repro que falha pré-fix é a regra (libro +15,9→18,5;
   e-Otter "falha pela razão certa"); seleção por execução entre candidatos
   recupera ~metade do gap (CodeMonkeys 45,8→57,4; R2E-Gym 34,4→51,0); PRM de
   passo: 40,0→50,6 (SWE-PRM); 65% das falhas = raciocínio raso (2509.13941).
5. Loop proposto em 6 fases com tetos duros (contrato→patch mínimo→família
   adversária→2º candidato→gate de conteúdo→entrega) + 7 prompt-keys; teste
   primeiro o "f2p sintético" por tarefa (centavos) e depois o A/B v11 na
   esteira — falsificável se <50% das tarefas admitem repro f2p válido.
