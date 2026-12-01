# 05 — Livro-razão: o que está provado, o que é afirmado, o que é contraditório

> Auditoria técnica dos relatórios existentes (G1–G17, painéis, esteira, experimento 11).
> Critério: **PROVADO** = existe artefato medido neste repo (arquivo + valor).
> **AFIRMADO** = decisão/base externa ou declarada sem medição local.
> **CONTRADITÓRIO** = dois relatórios dizem coisas incompatíveis.
> Fonte de cada item citada como `arquivo:linha` ou valor de JSON. Sem repertório de
> prazos/logística; foco exclusivo em solução técnica.

---

## (a) Livro-razão

### A.1 PROVADO com número (medido neste repo)

| # | Fato | Número | Fonte |
|---|---|---|---|
| P1 | v1 no Kaggle | 0.12 | `experimentos/01_submissao_adk/v1_score_0.12/` (nome do artefato) + `GARGALOS_HARNESS.md:8` |
| P2 | v3 no Kaggle | 0.15 (ref 58736875) | `GARGALOS_HARNESS.md:8` · CONTRA: `README.md:31` e `GARGALOS_HARNESS.json:12` dizem "pending" (ver C1) |
| P3 | Piso da competição (baseline oficial com adapters) | 0.20, topo 0.24 | `GARGALOS_HARNESS.md:10-15` (leitura do LB em 24/11; não re-verificada desde então) |
| P4 | Painel v6 (gate 24/11) | 9/19, 0 patches vazios, 0 regressões, "modelo-api: gemma-4-31b-it" (rótulo hoje sabido errado) | `comum/artefatos/gate/20261124_221806/relatorio.md` |
| P5 | Painel 09 (agente test-driven reimplementado, 8 voltas) | 7/19 · US$0,0746 | `09_test_driven/painel_09_resultado.md:27` |
| P6 | Painel 09b (mesmo agente, 12 voltas) | 10/19 · US$0,1073 | `09_test_driven/painel_09b_resultado.md:27` |
| P7 | Esteira v8 + GLM (28/11) | 15/18 julgáveis · 281 chamadas, 0 erros de API, ~4,1 M tok in · 18/18 verificaram após editar · 15/17 resolvidas entre quem editou+verificou (88%) | `10_esteira_harness/docs/Anotacoes.md:96-98,113-121,138` |
| P8 | Re-julgamento fiel do v6 (mesmos patches, juiz + overlay) | 14 entradas `resolved:true`, 4 `false`, 1 injulgável (rich_3772), **1 erro do juiz** (rich_3064, `FileNotFoundError` no junit) | `10_esteira_harness/resultados/rejulgamento_v6_fiel.json` (entradas 1–19) |
| P9 | Calibração do juiz por tarefa: gold reprova sem overlay em fastapi_12942/5077 e rich_3064/3469; com overlay, gold aprova | 4 tarefas | `GARGALOS_HARNESS.md:112` (G16) + `resultados/calibracao/*.json` |
| P10 | rich_3772: baseline do juiz pendura (900 s), `baseline_total: 0`, `resolved: true` com 22 f2p falsos | 907 s | `GARGALOS_HARNESS.md:113` (G17) + `resultados/calibracao/rich_3772.json` |
| P11 | G13: `read_file` com linha em string falha 100% das vezes | 13/13 no gate 15:05 · 17 FileReadError na esteira 28/11 · 5/9 e 3/3 nos fumegas | `GARGALOS_HARNESS.md:109`; `Anotacoes.md:117`; relatórios dos fumegas |
| P12 | G15: erro de crédito queimou 7 tarefas inteiras no gate 16:01; 21 chamadas perdidas em requests_7505 | 7 e 21 | `GARGALOS_HARNESS.md:111` |
| P13 | Taxonomia das 10 falhas do painel v6: 7/10 = lógica errada no arquivo certo (G9); 9/10 acertaram o arquivo exato do gold | 7/10, 9/10 | `GARGALOS_HARNESS.md:132-139` |
| P14 | `repo-index` (BM25/FTS5, sem LLM): localiza o arquivo do gold no top-5 em 13/19; **não muda o placar** (9/19 → 9/19, mesmas tarefas) | 13/19 · 9/19 | `06_v6/README.md:69-73` |
| P15 | Índice semântico oficial (grafo/embeddings): buscas vazias | 140/142 vazias | `11_harness_classificacao/README.md:8` |
| P16 | Fumega 3 tarefas difíceis × 3 reps: fastapi_5077 3/3 sempre resolvida; requests_6757 0/3; rich_3469 0/3 — e rich_3469 deu **3 desfechos diferentes** (logica_errada, arquivo_errado, patch_vazio) | 3/9 nos 3 braços (v8 congelado, v8 treinado, v8 treino2); v10_final 1/3 | `resultados/20261129_112343…/relatorio.md`, `…113838…`, `…121005…`, `…184051…` |
| P17 | `ParallelAgent` executa de fato no google-adk 1.39.1 (2 ramos, 0,31 s; `output_key` grava; `ExceptionGroup` derruba todos os ramos) | teste empírico registrado | `11_harness_classificacao/docs/RELATORIO_5_INVESTIGADORES.md:10` |
| P18 | O canal zai **reescreve o modelo**: todas as rodadas locais "gemma" rodaram `glm-5.3-flash` | `proxy_studio.py:~231-235` (`MODELO_REESCRITO = "glm-5.3-flash"`) | `03_opencode/scripts/proxy_studio.py`; `RELATORIO_5_INVESTIGADORES.md:9` |
| P19 | Orçamentos reais das submissões: v1 = 40 chamadas/3,5 min; v3/v6 = 30/7 min; v10_final = 40/5 min, temp 0.2 | ver yamls | `01_submissao_adk/v1_score_0.12/submission/eval_config.yaml`; `06_v6/variantes/v6/eval_config.yaml`; `11_harness_classificacao/variantes/v10_final/eval_config.yaml` |
| P20 | "erro_juiz" existe no código de diagnóstico mas **não** está na taxonomia de desfechos documentada | — | `10_esteira_harness/src/diagnostico.py:287` vs `README.md (10):155` |

### A.2 MERAMENTE AFIRMADO (sem medição local; fonte externa ou declaração)

| # | Afirmação | Onde | Qual é a lacuna |
|---|---|---|---|
| F1 | Skill `robust-edit` resolve G1 (backtick/indentação): "43% → 1,2%" é de **estudo do fórum**; os "20/20 testes" são da suíte **do autor** | `06_v6/README.md:22` | Nunca medimos %APPLIED de primeira nem taxa de recuperação das nossas edições no nosso pipeline (o próprio G1 lista isso como "próximo passo" desde 22/11) |
| F2 | Sampling da v6 (temp 1.0, top_p 0.95, thinking 4096 + summaries) | `06_v6/variantes/v6/configs/sampling.yaml` | Todos os números (23/129, 35/129, 48 vs 51) são do fórum 157, com Gemma; nenhum A/B local |
| F3 | Budget 30 chamadas/7 min "PROVADO completar as 12h" | `06_v6/eval_config.yaml` | O que está provado é que a v3 *terminou* sem estourar; não há A/B de placar entre orçamentos |
| F4 | G7: dois perfis vLLM prontos resolvem a divergência de parsers | `GARGALOS_HARNESS.md:24` · `02_lora/runpod/vllm_{opencode,adk}.sh` | Os scripts existem (em `02_lora/runpod/`, não `runpod/` da raiz como o doc diz); última evidência do parser gemma4 foi "malformado com LoRA antigo". Nenhuma sessão validada com Gemma + adapters oficiais |
| F5 | G8/LoRA: conversores alinhados, "treino ainda não re-executado" | `GARGALOS_HARNESS.json` (G8) | Nenhum adapter próprio treinado, nenhum A/B; todo o eixo LoRA é papel |
| F6 | GRPO/DoRA (07_rlvr): plano F0–F5 pronto | `07_rlvr/README.md` | Zero experimento executado; reward = juiz local que acabou de ser recalibrado 2× |
| F7 | `v9_harness`, `v9_sequential`, `v9_parallel5` (11): "Compila; NÃO medido" | `RELATORIO_5_INVESTIGADORES.md:26-30`; `11/README.md:14` | Compilar ≠ resolver; o critério de matar está escrito mas nunca rodou |
| F8 | "SequentialAgent tem bugs medidos (recomeça do stage 1)" | `11/README.md:9` | A fonte é o fórum (119), não um experimento local; "medido" é forte demais |
| F9 | v10_final: "5.5 min Kaggle = sweet spot, 40 calls (teto da linhagem lb-0-22-3-tweaks 0.22)" | `v10_final/eval_config.yaml` (comentário) | Números de terceiros no Kaggle com Gemma; a própria `06_v6/README.md:35-36` classifica a leitura "5,5 min sweet spot" como **erro de leitura** (ver C5) |
| F10 | "verificar após editar continua o preditor mais forte de resolução" | `GARGALOS_HARNESS.md:122-124` | Correlação medida em mistura com tarefas fáceis (88%); nos fumegas só-difíceis caiu para 38–43% (ver C6) |
| F11 | Treinador de prompts (`--evoluir`) melhora a submissão | `10/README.md:68-100` | 6 gerações no fumega-treino2 **não** resolveram nenhum alvo (requests_6757, rich_3469); sem braço controle no painel completo |
| F12 | Overlay de dependências "equivalente caseiro do wheelhouse fixado do Kaggle" | `10/README.md:190-200` | Rebaixamento por data no PyPI ≠ wheelhouse oficial; fidelidade nunca contrastada |

### A.3 CONTRADITÓRIO entre relatórios

| # | Contradição | Lado A | Lado B | Consequência |
|---|---|---|---|---|
| C1 | Score da v3 | 0.15 — `GARGALOS_HARNESS.md:8`, `RELATORIO_5_INVESTIGADORES.md:9` | "pending (ref 58736875)" — `README.md:31`, `GARGALOS_HARNESS.json:12` | O JSON de gargalos está dessincronizado do MD; qualquer consumo automático do JSON usa valor errado |
| C2 | rich_3064 no re-julgamento fiel | "✗ (−1; falso positivo do G12)" — `Anotacoes.md:134` | O JSON registra **erro do juiz** (`FileNotFoundError` no junit), não julgamento — `rejulgamento_v6_fiel.json` (entrada rich_3064) | O placar "v6 fiel 14/18 julgáveis" conta uma tarefa **não julgada** como julgada: o número honesto é 14/17 concluídos + 1 erro de juiz + 1 injulgável |
| C3 | Orçamento da v1 | 40 chamadas/3,5 min — `v1_score_0.12/submission/eval_config.yaml` | "v1: editou na 22ª chamada com budget 20" — `GARGALOS_HARNESS.json` (evidência G4) | A evidência do G4 é de uma rodada antiga; a análise de "edita tarde" pode ter base desalinhada do artefato real |
| C4 | Modelo do gate 24/11 | "canal zai (modelo-api: gemma-4-31b-it)" — `gate/20261124_221806/relatorio.md` | Era GLM — `proxy_studio.py:231-235`; `RELATORIO_5_INVESTIGADORES.md:9` | O relatório primário do placar 9/19 tem o rótulo do modelo errado; leituras futuras sem a correção herdariam o erro |
| C5 | "5,5 min é sweet spot" | **Erro de leitura** — `06_v6/README.md:34-36` (correção à mineração nº 1) | Adotado como base do orçamento da v10_final — `v10_final/eval_config.yaml` | A variante mais recente da linha 11 usa um orçamento que a linha 06 documentou como equívoco; ninguém reconciliou |
| C6 | Valor preditivo da verificação | "preditor mais forte" · 88% — `GARGALOS_HARNESS.md:122`, `Anotacoes.md:96-98` | 3/7 (43%), 3/8 (38%), 1/2 (50%) nos fumegas só com tarefas difíceis — relatórios 112343/113838/121005/184051 | A correlação confunde "verificou" com "tarefa fácil". Como regra de *decisão* (ex.: confiar no gate verde para submeter), ela já falhou: fastapi_5077 verificou verde e foi reprovada (wrapper duplo), `Anotacoes.md:67-87` |
| C7 | Estado do juiz local | "CORRIGIDO 22/11 … a partir de agora os números são confiáveis" — `GARGALOS_HARNESS.md:40,75` (G6) | G16 (28/11): os painéis v6/09/09b emitidos *depois* da correção de 22/11 eram **novamente** não-confiáveis em fastapi/rich (injulgáveis por ambiente) — `GARGALOS_HARNESS.md:112,117` | Duas correções sucessivas de placar; a segunda invalidou placares emitidos após a primeira. Nenhum número local anterior a 28/11 é reutilizável sem re-julgamento |
| C8 | IDs de gargalo MD vs JSON | MD tem G9, G10, G11 (laudo 28/11) e o README do 09 cita "gargalo G9" | `GARGALOS_HARNESS.json` **não contém** G9/G10/G11 (pula de G8 para G12) | O JSON "versão estruturada" está incompleto em relação ao MD |
| C9 | Placar "do v6" | 9/19 (gate, juiz doente) · 10/19 ("honesto" excluindo G11) — `GARGALOS_HARNESS.md:147` · 14/18 (re-julgado fiel) — `Anotacoes.md:138` | três números para o mesmo artefato | Cada um com juiz diferente; nenhum corresponde ao que o scorer do Kaggle mediria; citar "o placar do v6" sem qualificar o juiz é ambíguo |
| C10 | read_file com string | Evidência do **G1** ("ADK traces: FileReadError com start_line string") — `GARGALOS_HARNESS.json` (G1) | G13 é exatamente este sintoma, como gargalo próprio (28/11) | Duplicação: o mesmo modo de falha vive em dois IDs; as tarefas_afetadas de G1 confundem causa de edição com causa de leitura |

### Duplicações semânticas (mesma causa sob IDs diferentes)

- **G6 ≈ G16 ≈ G11**: "verifier ruidoso" (22/11) → "juiz injulgável por repo" (28/11) → "falso negativo por ambiente". O G6 deveria apontar para o G16 em vez de coexistir com estado "corrigido".
- **G1 ⊃ G13**: o sintoma do read_file está dentro do G1 e no G13.
- **G9/G10 vs desfechos da esteira**: `logica_errada` ≈ G9, `arquivo_errado` ≈ G10 — duas taxonomias para o mesmo fenômeno, uma no MD de gargalos, outra no diagnóstico da esteira (`README.md (10):155`).
- **G2 vs `patch_vazio`**: idem.

---

## (b) Contradições e duplicações — síntese

1. **O placar local mudou de significado 3×** sem que os documentos antigos fossem marcados como obsoletos nos próprios arquivos (só o MD novo corrige). Risco: qualquer relatório futuro citar "9/19" ou "10/19" como se fossem comparáveis ao 15/18.
2. **O erro do juiz não é cidadão de primeira classe**: aparece em rich_3064 (re-julgamento) e em requests_6757 ×3 (`erro_juiz`, fumega-treino 113838), não entra na taxonomia documentada e **contamina placares** (C2).
3. **Nomes/valores de modelo incorretos em relatórios primários** (C4) e no JSON (C1) — a descoberta do GLM nunca foi retro-anotada nos arquivos antigos.
4. **A linha 11 adotou um orçamento que a linha 06 classificou como erro de leitura** (C5) sem registro da divergência.
5. **ID de gargalo não sincronizado entre MD e JSON** (C8) e sintoma duplicado em dois IDs (C10).

---

## (c) Pontos fracos FORA da lista G1–G17

| # | Fraqueza | Evidência de que não foi medida/tratada |
|---|---|---|
| W1 | **Todo o acerto local foi medido com o modelo errado (GLM, não Gemma)** — inclui a taxonomia G9 ("é capacidade do modelo") e todas as regras de prompt/budget derivadas de comportamento observado | P18; `RELATORIO_5_INVESTIGADORES.md:9,21` aceita o achado, mas **nenhum experimento de transferência GLM→Gemma foi rodado**; o meta do JSON ainda planeja "gemma-4-12b (Ollama)" que nunca entrou nos painéis |
| W2 | **Variância por tarefa desconhecida até 29/11 e enorme**: mesma tarefa produziu 3 desfechos distintos (rich_3469: logica_errada/arquivo_errado/patch_vazio); painéis de 1 amostra por tarefa não estabilizam veredito | P16; σ declarado ~1,5 tarefas/run (`RELATORIO_5_INVESTIGADORES.md:13`), mas nenhum placar citado no repo vem de ≥3 repetições exceto o fumega de 3 tarefas |
| W3 | **Taxa de edição bem-sucedida nunca contada** (o "próximo passo" do G1 desde 22/11): %APPLIED de primeira, %recuperadas na chamada seguinte, por variante | `Anotacoes.md:94-95` cita `edicao_falhou em 5 tarefas, recuperado na chamada seguinte` — contagem manual de 1 rodada; nenhum script agrega isso sobre os traces existentes |
| W4 | **Custo do loop test-driven em unidades do scorer**: 09/09b medem "voltas" (6–12); o scorer limita `max_tool_calls` e `max_time_minutes`. A conversão voltas→chamadas não existe publicada | `painel_09b_resultado.md` (12 voltas); 2/9 falhas por `orcamento_tempo` no fumega com 19–21/30 chamadas (`121005/relatorio.md:105-106`) — ou seja, estourou **tempo** com chamadas de sobra |
| W5 | **Fidelidade global juiz↔scorer não estimada**: calibração garante o gold por tarefa, mas o juiz roda no macOS, com overlay caseiro e suíte reduzida (nas fastapi com overlay, `pass_to_pass_ok: 0` — só f2p é exigido) | `rejulgamento_v6_fiel.json` (fastapi: `pass_to_pass_ok: 0`); G11 documenta 1 divergência anecdótica; nenhuma estimativa de taxa de discordância |
| W6 | **Perfis vLLM sem validação registrada** (G7): scripts existem, mas nenhuma sessão documentada com Gemma + adapters oficiais + parser gemma4 funcionando ponta a ponta | `GARGALOS_HARNESS.json` (G7): "documentado"; última evidência real é "malformado com LoRA antigo" |
| W7 | **Sampling da v6 é tuning de papel para Gemma** (F2) e não pode nem ser validado com GLM — decisão tomada sem A/B próprio | `sampling.yaml` (v6) cita só fórum |
| W8 | **`erro_juiz` fora da taxonomia** e sem contador em placar (já comeu rich_3064 e requests_6757×3) | P20; `113838/relatorio.md` (desfecho `erro_juiz` ×3) |
| W9 | **Evolução de prompts sem critério de parada nem validação cruzada**: 6 gens contra 3 tarefas, sem ganho; risco de overfit citado nos guardas (não citar tarefa) mas não no **critério de promoção** | `121005/relatorio.md:70-78` (gens 1–6) |
| W10 | **requests_6757 é recaída tripla de `arquivo_errado`** e as ações propostas (gate por conteúdo) não foram implementadas nem testadas | `Anotacoes.md:30-48`; 0/3 no fumega |
| W11 | **Tensão não resolvida**: a v6 ensina localização via node-id do grafo, mas o índice semântico do grafo está colapsado (140/142 buscas vazias). Chamadas de grafo podem ser desperdício de orçamento | P14 vs P15; ninguém contou chamadas de grafo nos traces da esteira |
| W12 | **rich_3772 permanentemente injulgável** e o juiz sem baseline em cache — 1/19 do painel não tem veredito e cada tentativa custa ~15 min | `Anotacoes.md:19-21,155-158` |
| W13 | **Cobertura de perfil do painel**: fastapi = 67/129 públicas, mas o painel tem 2 fastapi (1 trivialmente resolvida em todas as rodadas). Conclusões sobre "receita fastapi" derivam de n=2, sendo 1 sempre-acerto | P16; `GARGALOS_HARNESS.md:69` |
| W14 | **Comparação v8 vs v10 sem controle**: o fumega do v10 mudou prompt + budget (40/5) + sampling (temp 0.2) em relação ao v8 (30/7, temp 1.0) — 3 variáveis de uma vez, 1 amostra, 3 tarefas | P19 + `184051/relatorio.md` |
| W15 | **"Verificação verde" como gatilho de submit já demonstrou falso seguro** (fastapi_5077: repro próprio verde, patch reprovado por caso duplo-wrapped que nenhum teste existente cobre) — a regra "teste verde = pronto" é falível por construção | `Anotacoes.md:67-87` |

---

## (d) Perguntas abertas, ranqueadas por impacto esperado no resolve rate

### Q1 — O comportamento transferiu-se para o Gemma? (impacto: existencial)
- **Por que importa:** W1. Toda decisão (budget, prompt, skills, taxonomia G9 "capacidade do modelo", prioridade test-driven) foi tomada observando **GLM**. A submissão roda **Gemma 4**. Se os modos de falha divergirem (ex.: Gemma não comete G13; ou comete outros), as correções batem em alvo errado — e o teto real de 0.20→0.24 com o baseline oficial sugere que o modelo base importa mais que qualquer prompt local.
- **Experimento mínimo:** rodar a esteira com Gemma servido localmente: (i) `gemma-4-12b` via Ollama no Mac (já previsto no meta do JSON) em 5 tarefas representativas (1 requests fácil, requests_6757, rich_3469, fastapi_5077, httpx_3672), comparando **flags/desfechos** com o run GLM correspondente; ou (ii) no RunPod com `vllm_adk.sh` + gemma-4-31b-it. Custo: 0 API no (i).
- **Resultado muda qual decisão:** se desfechos divergirem fortemente (ex.: Gemma erra onde GLM acerta em ≥2/5), congelar otimização de prompt e priorizar **infra de serving + regras mecânicas** (G13, guardas de orçamento) que são independentes de modelo.

### Q2 — O loop test-driven cabe no orçamento do scorer? (impacto: alto)
- **Por que importa:** W4. O 10/19 do 09b foi obtido com até 12 voltas; o scorer dá `max_tool_calls` (30–40) e minutos. Se 1 volta = k chamadas e o pytest da verificação come o `timeout_seconds`, a tese test-driven pode ser inviável no orçamento real — ou exigir voltas máximas menores (que o painel 09 com 8 voltas rendeu 7/19, pior).
- **Experimento mínimo:** zero API — parsear os `eventos.jsonl`/`api.jsonl` existentes: distribuição de chamadas de ferramenta por volta e tempo por volta; re-simular os traces do 09b com teto de 30 chamadas/7 min e contar quantos patches sobrevivem.
- **Resultado muda qual decisão:** se <70% das trajetórias caberem, fixar `max_tool_calls` maior (40–50, como v10) **ou** cortar voltas com política de entrega antecipada; escolher entre os dois com um fumega A/B de 2 braços × 3 reps nas 3 tarefas do fumega.

### Q3 — v10 (triage + regras + budget 40/5 + temp 0.2) vale algo sobre a v8? (impacto: médio-alto)
- **Por que importa:** W14 + F7. O 1/3 do v10 vs 3/9 do v8 no mesmo fumega é ruído com confundimento triplo. O experimento 11 foi construído inteiro e nunca julgado.
- **Experimento mínimo:** o A/B já escrito (`esteira.py rodar --variante v8 --repeticoes 3` vs `--variante …/v10_final --repeticoes 3`, painel 19; ~US$0,2), decidendo por **modos mecânicos** (`sem_patch`, `arquivo_errado`, `chamada_rejeitada`) + `resolved` pareado, como o próprio README 11 define.
- **Resultado muda qual decisão:** v10 só entra na submissão se reduzir modos mecânicos sem perder tarefas; senão, descartar a linha 11 e manter v8 (ou v6+v8 prompts evoluídos).

### Q4 — "Verificou e ficou verde" é regra de parada segura? (impacto: médio-alto)
- **Por que importa:** C6 + W15. O único caso estudado a fundo (fastapi_5077) mostra verificação verde com patch errado. Se a taxa de falso-verde em tarefas difíceis for alta, o hábito "18/18 verificaram" não é a alavanca — o que falta é **teste que falsifique** (repro adversarial), não mais verificação.
- **Experimento mínimo:** zero API — recalcular, sobre todos os r1/r2/r3 + traces do painel 28/11, a taxa `verificou_apos_editar ∧ resolved` estratificada por nº de f2p (dificuldade); e auditar manualmente os traces de falha: quantos verificaram verde e falharam.
- **Resultado muda qual decisão:** se falso-verde >~30% nas difíceis, trocar a regra do prompt de "verifique e submeta" por "submeta só após um repro que FALHA antes e PASSA depois" (critério f2p caseiro), mesmo que custe 1–2 chamadas.

### Q5 — O gate por conteúdo resolve requests_6757 (e o bloco CI-flavored)? (impacto: médio)
- **Por que importa:** W10; 0/321 f2p significa que a tarefa pune 100% do painel; a ação proposta 3× nunca saiu do papel.
- **Experimento mínimo:** 1 regra no prompt/skill ("o teste que você rodou como gate precisa citar símbolo/arquivo do seu diff; senão, não é gate") + fumega de 3 reps em {requests_6757, requests_7502, requests_7315}. Custo ~US$0,03, ~15 min.
- **Resultado muda qual decisão:** se 6757 mudar de `arquivo_errado` para outra coisa em ≥2/3, incorporar a regra à variante; se não, aceitar que é limite do modelo e parar de gastar gens de prompt nela.

### Q6 — O treinador de prompts (--evoluir) ganha de congelado no painel completo? (impacto: médio)
- **Por que importa:** F11/W9. Hoje o único dado é 3/9 vs 3/9 em 3 tarefas (empate) e 6 gens sem resolver nenhum alvo. É o mecanismo de promoção da esteira — se não ganha, o "congelado" é a resposta e o esforço de evolução para.
- **Experimento mínimo:** 2 braços × painel 19 × 2 reps (o desenho do README 10, seção "Experimento A/B"). ~US$0,3–0,4.
- **Resultado muda qual decisão:** treinador só continua se ganhar ≥2 tarefas pareadas sem regressões; caso contrário, congelar a última gen atual e dedicar esteira a A/Bs de variantes.

### Q7 — Chamadas de grafo (node-id) ajudam ou só queimam orçamento? (impacto: baixo-médio)
- **Por que importa:** W11: índice colapsado (140/142 vazias) vs receita v6 que instrui `search_similar_code` com node-id. Chamadas inúteis = orçamento.
- **Experimento mínimo:** zero API — grep nos traces da esteira por chamadas de grafo: quantas por tarefa, quantas retornaram candidatos úteis (arquivo do gold no retorno).
- **Resultado muda qual decisão:** se retorno útil <~10% das chamadas, remover/rebaixar a receita de grafo do prompt e liberar 2–4 chamadas/tarefa para repro.

### Q8 — O juiz local ignora P2P nas tarefas com overlay (falso otimismo vs Kaggle)? (impacto: baixo-médio na *medida*, não no agente)
- **Por que importa:** W5. Nas fastapi com overlay, `pass_to_pass_ok: 0` — "resolvida" local pode ser menos exigente que o scorer (que roda F2P + P2P). Isso inflaria expectativa de placar.
- **Experimento mínimo:** 1 tarefa (fastapi_12942): rodar o veredito com a suíte completa (sem redução de overlay) e comparar `resolved`; repetir em rich_3064.
- **Resultado muda qual decisão:** se `resolved` mudar, ajustar `verificar_patch.py`/overlay para exigir P2P mínimo, e re-denominar os placares locais de fastapi/rich.

### Q9 — Tornar rich_3772 julgável com baseline em cache (impacto: baixo, custo fixo uma vez)
- **Por que importa:** W12 — 1/19 do painel é zona cega permanente.
- **Experimento mínimo:** implementar cache do baseline por tarefa (mencionado como "próximo passo" do G17); rodar 1× (aceitando os 900 s uma única vez).
- **Resultado muda qual decisão:** painel passa de 18 para 19 julgáveis; se o v8 resolve rich_3772, +1 tarefa real nas comparações futuras.

### Q10 — Higiene documental: reconciliar JSON/MD e anotar obsolescência (impacto: baixo, custo quase zero, risco alto se ignorado)
- **Por que importa:** C1, C2, C4, C8, C10 — qualquer decisão futura baseada no `GARGALOS_HARNESS.json` herda score errado, IDs faltantes e evidência duplicada.
- **Experimento mínimo:** sem experimento: sync do JSON com o MD (v3=0.15; adicionar G9/G10/G11; corrigir evidência G4 para budget 40; marcar G6→G16 como sucedâneo; anotar em `gate/20261124_221806/relatorio.md` que o modelo real era GLM).
- **Resultado muda qual decisão:** elimina a classe inteira de erros "citei o número do documento errado".

---

## Resumo executivo — as 5 fragilidades mais graves

1. **Placar local com modelo trocado**: 100% das evidências comportamentais (taxonomia G9, regras de prompt, budgets) vieram de GLM; nenhuma medição com Gemma existe. Transferência não testada (Q1).
2. **Confiança nos números ainda instável**: o juiz foi "corrigido" 2× e a 2ª invalidou placares emitidos após a 1ª; o re-julgamento conta erro de juiz como falha julgada (rich_3064); `erro_juiz` está fora da taxonomia; três placares "do v6" (9/19, 10/19, 14/18) incomparáveis circulam.
3. **Delta central abaixo do ruído e A/B sujo**: "v8 ≥ v6" é +1 tarefa (15/18 vs 14/18) vindo de re-julgamento, não de A/B limpo; "verificação = preditor forte" (88%) desaba para 38–43% nas tarefas difíceis — correlação com dificuldade, não causalidade.
4. **Tese test-driven sem tradução orçamentária**: 12 voltas do 09b nunca foram convertidas para chamadas/minutos do scorer; 2/9 falhas por tempo com chamadas de sobra mostram que o vínculo é tempo, não chamadas — e ninguém simulou o corte.
5. **Blocos inteiros afirmados sem medição**: LoRA/GRPO (nada executado), sampling v6 (só fórum), perfis vLLM (scripts sem validação), linha 11 inteira (não medida) — e a v10 adota o orçamento "5,5 min sweet spot" que a linha 06 documentou como erro de leitura, sem reconciliação.
