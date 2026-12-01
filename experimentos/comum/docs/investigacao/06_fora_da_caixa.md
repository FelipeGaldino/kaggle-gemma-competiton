# Investigação 06 — FORA DA CAIXA: reparar sem confiar na "decisão" do modelo

> **Perspectiva adotada:** o modelo pequeno é o componente caro e frágil — e o gargalo
> medido (G9: 7/10 falhas = "lógica errada no arquivo certo") é exatamente a decisão de
> lógica, a coisa que ele faz pior. Então estas ideias **retirram a decisão de lógica das
> mãos do modelo**: localizar ele já localiza bem (9/10), e quase tudo mais pode virar
> **recuperação determinística, busca em espaço estruturado, ou eleição mecânica** entre
> alternativas prontas. Nada aqui é o loop test-driven, nem prompt, nem LoRA/GRPO,
> nem receita docs_src, nem budget — tudo isso já está documentado em outro lugar.
>
> **Fato do repo que motivou a ideia nº 1 (G12/G16 do GARGALOS_HARNESS.md):** o sandbox
> já carrega **cópias estáticas de versões futuras** das bibliotecas nos venvs
> (ex.: `requests 2.34.2` instalado, snapshots muito mais antigos) e o wheelhouse do
> Kaggle tem wheels variados de onde os overlays são montados. Ou seja: **o código já
> corrigido provavelmente está DENTRO do ambiente onde o agente roda.**

---

## Ideia 1 — Recuperação por versão futura: o fix já está no sandbox (backporting invertido)

**(1) A ideia.** Como o venv do sandbox e o wheelhouse contêm versões **posteriores** da
mesma biblioteca do snapshot (e o fix upstream foi incorporado nessas versões), o patch
correto pode ser **recuperado por diff mecânico**, não inventado: localizar a função-alvo
(o agente acerta 9/10), abrir o arquivo correspondente na cópia instalada do pacote,
calcular o diff AST entre a função antiga e a nova, e gerar os hunks candidatos. O modelo
só faz uma **múltipla escolha**: "qual destes 2–4 hunks resolve o problema descrito?".

**(2) Por que funciona com modelo fraco.** A decisão deixa de ser "gerar lógica" (o que o
modelo erra) e vira "escolher entre hunks prontos, extraídos do código real já corrigido
por humanos" — uma comparação de leitura, não uma síntese. A parte difícil (a lógica certa)
já foi escrita pelo maintainer upstream; o resto é sincronismo de nomes/linhas, 100%
determinístico (a mesma família de transformação do backporting entre versões).

**(3) Evidência externa.** Backporting/morphing de patches entre versões do MESMO projeto
é linha de pesquisa consolidada: FixMorph backporta 75,1% de 350 patches do Linux
mecanicamente (https://github.com/rshariffdeen/FixMorph); PortGPT alcança 89,15% de
sucesso em backporting com um agente que só adapta hunks prontos
(https://arxiv.org/html/2510.22396); patch transplantation entre programas similares
resolve 20/24 casos (https://dl.acm.org/doi/fullHtml/10.1145/3412376).

**(4) Teste barato (SEM LLM, sem agente).** Script offline: para cada um dos 19 snapshots,
achar o arquivo-alvo do gold, abrir o mesmo módulo na cópia instalada do venv (e nos wheels
do wheelhouse), diffar AST da função, medir: "o hunk da versão futura contém ≥50% das linhas
alteradas do gold?". **Sucesso:** ≥2 das 10 tarefas G9 do painel recuperáveis. **Abort:** 0/10
(ou seja, as versões instaladas são anteriores ao fix na maioria — nesse caso medir com
wheels mais novos no wheelhouse antes de abortar de vez).

**(5) Risco principal.** A versão instalada pode ter divergido demais da linha do snapshot
(refatorações entre a data do snapshot e a versão nova) → hunk não aplicável; e para
tarefas `docs_src` (FastAPI) não há "versão futura do exemplo" no pacote instalado.

---

## Ideia 2 — Patch por memorização: o fix é público, pedir ao modelo que o LEMBRE

**(1) A ideia.** Os identificadores das tarefas (`requests_7205`, `rich_3064`...) apontam
para **issues/PRs públicos e reais** dos repos upstream — o gold é literalmente o conteúdo
de um PR público que está no corpus de pré-treino de qualquer modelo. Em vez de resolver o
problema, o agente faz **recuperação de memória**: "qual foi o fix oficial do PR X?" com N
amostras, e um normalizador mecânico alinha a lembrança com o snapshot (nomes/linhas).

**(2) Por que funciona com modelo fraco.** Memorização é ortogonal a capacidade de
raciocínio: um modelo pequeno treinado sobre o GitHub "decorou" trechos populares mesmo sem
saber raciocinar sobre eles. É a mesma assimetria do "código copiado de docs" que já se
explora em exemplos vizinhos — aqui a "doc" é o próprio PR.

**(3) Evidência externa.** "The SWE-Bench Illusion" mostra que modelos reproduzem funções
do gold verbatim (até 31,6% de match exato; 5-gram overlap 35% vs 18% em tarefas fora do
benchmark) (https://arxiv.org/abs/2506.12286); "Does SWE-Bench-Verified test agent ability
or model memory?" confirma contaminação específica por instância
(https://doi.org/10.48550/arxiv.2512.10218).

**(4) Teste barato.** Probe offline com o Gemma 12B local (Ollama, grátis) e com o GLM:
para 5 tarefas, 5 amostras zero-contexto ("complete a função corrigida"), medir 5-gram
overlap contra o gold; controle = 5 issues inventadas. **Sucesso:** overlap médio ≥3× o
controle em ≥2 tarefas. **Abort:** overlap ≈ controle (modelo pequeno sem memória
instância-específica) — aí a ideia morre em 1 tarde e custou ~centavos.

**(5) Risco principal.** Modelo pequeno pode simplesmente não ter memorizado nada
instância-específico (os números da literatura são de modelos SoTA); e lembrança parcial
pode "colar" código de outro PR do mesmo repo (falso recall) — o normalizador mecânico e o
filtro de propriedades (ideia 7) mitiga, mas não elimina.

---

## Ideia 3 — Reparo por mutação AST dirigida (PraPR para Python): enumerar, não gerar

**(1) A ideia.** Na função localizada (que o agente acerta), um motor determinístico
**enumera exaustivamente** os candidatos de reparo por família de bug: troca de operador de
comparação (`<`↔`<=`, `==`↔`!=`, `and`↔`or`), off-by-one em índices/limites, inserção de
guarda `is None`/early-return, troca de constante/valor default, inversão de condição —
dezenas de variantes geradas por AST (libcst), sem o modelo inventar nada. O modelo
(apenas 1 chamada) ranqueia os finalistas; o resto é filtro mecânico.

**(2) Por que funciona com modelo fraco.** A maioria dos golds dessas tarefas é
pequena e "local" — exatamente o espaço que mutação clássica cobre. Enumeração exaustiva
transforma "decidir a lógica certa" em "cobrir o espaço e filtrar", e filtros baratos
(compila, testes visíveis passam, diff mínimo) fazem o trabalho que o modelo não consegue.

**(3) Evidência externa.** PraPR (mutação de bytecode com 44 mutadores) corrigiu 43 bugs
reais do Defects4J, superando APR SoTA com 10× menos tempo — mutação simples e exaustiva
ganha de técnicas "inteligentes" (https://arxiv.org/abs/1807.03512,
https://github.com/prapr/prapr); AlphaRepair mostra que preencher o ponto exato do bug
(infilling) com ranking probabilístico funciona sem qualquer treino
(https://arxiv.org/abs/2207.08281).

**(4) Teste barato.** Motor de ~50 linhas com 6 mutadores libcst; rodar sobre as funções
dos golds das 10 tarefas G9 (localização = arquivo do gold, sem LLM); medir se algum
candidato é equivalente ao gold (mesmas linhas alteradas). **Sucesso:** espaço coberto em
≥3/10 tarefas com ≤200 candidatos/função. **Abort:** explosão (>200 candidatos) ou cobertura
≤1/10 (bugs são estruturais, não pontuais — aí a família de mutadores precisa ser outra).

**(5) Risco principal.** Sem os testes ocultos, o filtro fica só com testes visíveis (que
não discriminam o bug — por isso o PR adicionou testes) e propriedades → precisa de um
rankeador bom (ideias 5 e 7) para eleger o finalista certo entre os plausíveis.

---

## Ideia 4 — Ensemble de cabeças fracas + juiz determinístico (gerar N, eleger 1)

**(1) A ideia.** Em vez de 1 patch do 1 chute, gerar 4–6 candidatos com **estratégias
diferentes e baratas** (mesmo modelo, personas/configs distintas: "one-liner minimalista",
"estilo upstream", "defensivo com guarda", temp 0.2 vs 1.0, mais os motores das ideias 1 e 3)
e elegir por **juiz 100% mecânico**: compila → teste visível passa → diff mínimo →
consenso de equivalência sintática entre candidatos (voto = quantos candidatos "concordam").

**(2) Por que funciona com modelo fraco.** Cada cabeça erra de jeito diferente; o erro
aleatório cancela no voto, o erro sistemático aparece nos filtros. A evidência de
autoconsistência/execução mostra que seleção entre N amostras vale muito mais do que
melhorar a amostra única — inclusive com modelos medíocres, contanto que o alvo esteja
**no pool** (pass@N ≫ pass@1).

**(3) Evidência externa.** CodeT: seleção por acordo dual entre soluções e testes gerados
sobe pass@1 do HumanEval em +18,8pp absolutos (https://arxiv.org/abs/2207.10397);
ChatRepair (gerar-e-validar conversacional) corrigiu 162/337 bugs por US$0,42 cada —
o paradigma "muitos candidatos + validação mecânica" é o estado da prática em custo
(https://dl.acm.org/doi/10.1145/3650212.3680323).

**(4) Teste barato.** Reaproveitar as 10 falhas G9 do painel: para cada uma, gerar 5
candidatos (1 chamada cada, prompts de 3 personas) e medir **oracle coverage** — existe
candidato no pool que passa nos testes visíveis e difere do chute único perdedor?
**Sucesso:** ≥3/10 tarefas com candidato promissor no pool. **Abort:** pools ~idênticos
(temperature não diversifica o suficiente → mudar para estratégias de persona/estrutura,
não de sampling).

**(5) Risco principal.** Custo de chamadas (5× por tarefa num budget fechado) — exige
motores determinísticos (ideias 1/3) dentro do pool para não gastar 5 chamadas de modelo;
e o juiz sem testes ocultos pode eleger o candidato errado mesmo com o certo no pool.

---

## Ideia 5 — Inversão de papel: o modelo só escreve ASSERTS, o motor escolhe o patch

**(1) A ideia.** O modelo NÃO escreve código de correção — escreve **3–5 asserts
executáveis** do comportamento esperado, extraídos do texto do issue (`assert f(x) == y`,
casos-limite citados no texto). Esses asserts + os testes visíveis viram o oráculo; o
motor (ideias 1/3/4) produz candidatos e **o oráculo elege**. Compreender um issue em
linguagem natural é a tarefa que o modelo fraco faz melhor; sintetizar lógica é a que faz pior.

**(2) Por que funciona com modelo fraco.** Divide o problema na linha exata da capacidade:
leitura/extração (forte) vs. decisão de lógica (fraca). Um assert errado rebaixa um
candidato, mas 5 asserts independentes com voto majoritário são robustos; e o oráculo
é reutilizável pelos outros motores — é infraestrutura, não mais uma aposta.

**(3) Evidência externa.** CodeT formaliza exatamente isso: testes gerados pelo próprio
modelo selecionam soluções com ganho enorme (https://arxiv.org/abs/2207.10397); Syzygy
(SpecMiner) mostra que especificação minerada/extraída guiando geração com validação por
teste escala para programas reais (https://arxiv.org/abs/2412.14234).

**(4) Teste barato.** Em 3 tarefas G9 com gold conhecido: pedir asserts ao modelo, executar
contra (a) o código com gold, (b) o patch errado do painel. **Sucesso:** asserts discriminam
em ≥2/3 (gold passa na maioria dos asserts, patch errado falha em ≥1). **Abort:** os asserts
do próprio modelo reprovam o gold (especificação extraída pior que inútil — sinal de que o
issue não descreve comportamento observável).

**(5) Risco principal.** O issue pode não conter exemplos concretos o suficiente para
asserts executáveis; asserts gerados por um modelo fraco podem codificar a MESMA intuição
errada que gerou o patch errado (correlação de erros entre oráculo e gerador).

---

## Ideia 6 — "A lógica certa já existe no repo": transplantar de uma função irmã

**(1) A ideia.** Em vez de inventar o comportamento correto, **procurar no snapshot onde
esse comportamento já está implementado**: função irmã no mesmo módulo, outro call-site do
mesmo padrão já com a comparação/guarda correta, ou o par bugado/correto em módulos
espelhados. Um transformador mecânico de nomes/porta o trecho irmão para a função-alvo
(theirs→yours com rename determinístico).

**(2) Por que funciona com modelo fraco.** A correção por analogia interna é busca +
alinhamento de identificadores — problemas clássicos de ferramenta, não de modelo. O modelo
só confirma "este trecho irmão é o comportamento que o issue pede" (escolha, não síntese).

**(3) Evidência externa.** Estudo de 5.735 fixes: até 41,3% dos fixes reutilizam estruturas
de fixes passados quando nomes são traduzidos (https://people.cs.vt.edu/~nm8247/publications/Zhong_et_al-2018-Empirical_Software_Engineering.pdf);
patch transplantation entre programas "irmãos" validou 20/24 correções por teste diferencial
(https://dl.acm.org/doi/fullHtml/10.1145/3412376).

**(4) Teste barato (manual + grep, sem LLM).** Nos 10 golds G9 do painel: verificar à mão
se existe no snapshot um trecho com a lógica correta do gold (irmã/clone). **Sucesso:**
≥3/10 com "irmã correta" presente e porta por rename plausível. **Abort:** ≤1/10 (o padrão
do bug é único no repo — analogia interna sem material).

**(5) Risco principal.** O trecho irmão pode ser sutilmente diferente (não equivalente
semântico do gold) — transplante gera patch plausível-e-errado, o mesmo G9, só que agora
com confiança indevida; depende de filtro de propriedades (ideia 7) para não piorar.

---

## Ideia 7 — Guardião de propriedades: um score mecânico que reprova patch plausível-errado

**(1) A ideia.** Um **ranker determinístico** aplicado a QUALQUER patch (do agente ou dos
motores 1–6): assinatura da função preservada (AST), 1 arquivo só, sem tocar `tests/`/CI
(anti-G10), sem novos imports, tamanho ≤ K linhas (golds são pequenos), edição dentro da
função localizada, e — a propriedade mais forte — **distância mínima ao código-irmão da
ideia 1** quando ela existe. patches que violam propriedades caem no ranking automaticamente.

**(2) Por que funciona com modelo fraco.** Não exige nada do modelo — é 100% pós-processamento
e pode reordenar/rejeitar os patches que a esteira já produz hoje. Propriedades do patch
(minimidade, escopo, assinatura) correlacionam com correção na literatura de APR desde
Prophet, que elegia patches por features mecânicas.

**(3) Evidência externa.** Prophet: ranking por features aprendidas sobre candidatos
elimina a maioria dos plausíveis-errados (survey: https://arxiv.org/html/2301.03270v3);
o estudo de inversão bugs↔patches mostra que ferramentas mecânicas de mutação/patch
separam bem correto de plausível quando há propriedades envolvidas
(https://arxiv.org/html/2303.00303v1).

**(4) Teste barato (zero custo de modelo).** Calcular o score para os 19 patches reais do
painel v6 (9 acertos + 10 falhas) e medir separação: **Sucesso:** ≥6/10 dos
plausíveis-errados pontuam abaixo da mediana dos acertos, sem rebaixar nenhum dos 9 acertos.
**Abort:** correlação ~0 entre score e desfecho (as propriedades não discriminam nessa
distribuição).

**(5) Risco principal.** Golds grandes/multi-arquivo (ex.: rich_3772, 24 linhas) violam a
própria "propriedade de minimidade" — o guardião só pode **rebaixar**, nunca reprovar
sozinho, senão vira falso negativo mecanizado.

---

## Ranking (impacto potencial × barateza do teste)

| # | Ideia | Impacto no G9 | Custo do teste | Veredito |
|---|---|---|---|---|
| 1 | **Recuperação por versão futura (venv/wheelhouse)** | Alto (ataca G9 com o gold real) | Mínimo (script sem LLM) | **Testar primeiro** |
| 2 | **Guardião de propriedades** | Médio (filtra plausíveis-errados de tudo) | Mínimo (dados do painel já existem) | **Testar junto** |
| 3 | **Ensemble + juiz determinístico** | Alto (pass@N ≫ pass@1) | Baixo (reusa traces do painel) | **Testar junto** |
| 4 | Memorização do PR upstream | Alto se houver memória | Mínimo (probe 1 tarde) | Probe barato, expectativa moderada |
| 5 | Mutações AST por família (PraPR-Python) | Médio-alto | Baixo (motor de 50 linhas) | Depende do ranker (ideias 5/7) |
| 6 | Asserts como oráculo (inversão de papel) | Médio | Baixo | Multiplicador das outras |
| 7 | Transplante de função irmã | Médio | Mínimo (análise manual) | Depende da presença de irmã |

Sequência sugerida de verificação (tudo sem rodar agente): primeiro o script da ideia 1 e
a análise manual da 7 (horas, zero custo de modelo); se a 1 recuperar ≥2 tarefas, ela muda
o patamar porque é determinística; a 3 e a 5 entram como camada de eleição por cima.

---

## Resumo (as 3 mais promissoras)

1. **Recuperação por versão futura** — o sandbox já contém versões novas das bibliotecas
   (requests 2.34.2 instalada sobre snapshots antigos, wheelhouse do Kaggle); o fix real
   upstream pode ser extraído por diff AST mecânico e o modelo só escolhe entre hunks
   prontos. Evidência: FixMorph/PortGPT (75–89% de sucesso em backporting). Teste: script
   sem LLM sobre os 19 snapshots; sucesso = ≥2/10 G9 recuperáveis.
2. **Guardião de propriedades** — ranker 100% determinístico (assinatura preservada,
   minimidade, escopo único, anti-CI) rebaixa patches plausíveis-errados de qualquer
   gerador; Prophet mostra que features mecânicas separam correto de plausível. Teste:
   scorear os 19 patches já existentes do painel; sucesso = separa ≥6/10 sem rebaixar acertos.
3. **Ensemble + juiz mecânico** — 4–6 candidatos de estratégias distintas (incluindo os
   motores determinísticos) + eleição por consenso/filtros; CodeT (+18,8pp pass@1) e
   ChatRepair (162/337 por US$0,42) provam o paradigma. Teste: oracle coverage em 10 falhas
   G9 com 5 candidatos; sucesso = ≥3/10 com candidato promissor no pool.
