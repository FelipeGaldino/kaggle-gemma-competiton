# Síntese da investigação — o problema real e o que fazer

> Consolidação dos 6 relatórios desta pasta (01–06), cruzada e deduplicada.
> Nada aqui trata de prazos, datas ou logística — só do problema técnico:
> **fazer o agente acertar a lógica do patch e passar nos testes ocultos**.
> Cada afirmação aponta para o relatório de origem, que por sua vez cita arquivo/URL.

---

## 1. Quatro correções de premissa que mudam o diagnóstico

Estas descobertas invalidam partes dos relatórios anteriores do repo. Antes de
otimizar qualquer coisa, o retrato de "onde estamos" mudou:

### 1.1 O "G9 7/10" estava contaminado pelo juiz doente (rel. 03)
Conferindo patch a patch contra o gold (`data-tests/tasks.jsonl`): quase todos os
"G9" do painel v6 eram **comportamentalmente corretos** — equivalentes ao gold com
arquitetura diferente (requests_7433/7502/7505/7328, fastapi_5077 no v6,
fastapi_12942). Só **rich_3469** era falha de lógica genuína; rich_3772 ficou
injulgável (baseline pendura, G17). Quando o agente acerta o contrato, acerta até
com arquitetura diferente — o problema nunca foi "não sabe escrever o patch".

**O G9 real tem uma assinatura única**: o agente editou, verificou, ficou VERDE —
e o teste oculto reprova. Casos com trace: fastapi_5077 v8 (repro de wrapper
único; o teste oculto embrulha 2×) e rich_3469 (hipótese por palavra-chave,
nenhuma repro do sintoma). Corolário: **"cobertura do gold" é métrica inválida**
(fastapi_12942 passou com 67% de sobreposição; requests_6592 passou com 0%).

### 1.2 Os placares locais não são comparáveis entre si (rel. 05)
O juiz foi "corrigido" 2× (G6 → G16) e a 2ª correção invalidou placares emitidos
depois da 1ª. Três números "do v6" circulam (9/19, 10/19, 14/18-15/19) — cada um
com um juiz diferente, nenhum igual ao que o scorer mediria. O retrato mais
honesto de hoje: **v8 = 15/19 no juiz com overlay, rodando GLM** (P7/P8, rel. 05)
— acima do piso oficial 0.20, *mas* sujeito às duas ressalvas abaixo. `erro_juiz`
existe no código mas está fora da taxonomia documentada e já contaminou placares
(rich_3064 contada como julgada; requests_6757 ×3).

### 1.3 Toda a evidência comportamental foi coletada com o modelo ERRADO (rel. 05, W1/P18)
O canal zai reescreve para `glm-5.3-flash` (`proxy_studio.py:235`). A taxonomia
de falhas, os prompts, os budgets e a tese test-driven foram calibrados com GLM.
A submissão roda **Gemma**. A transferência é a incógnita existencial (Q1) — se
os modos de falha divergirem, otimização de prompt bate no alvo errado.

### 1.4 "67/129 docs_src" estava errado — o mapa de valor é outro (rel. 04)
67/129 (51,9%) é o nº de tarefas **fastapi**; só **15/129 (11,6%)** tocam
`docs_src/` no gold. O dataset é **87,6% src** e **50% micro-fix de 1 arquivo
(≤10 linhas)**. Consequência: a prioridade "receita docs_src" (G5) estava
superestimada. Os dois bolsões de perda reais são **rich micro-fix (26 tarefas,
taxa ~0,11)** e **fastapi src pequeno (36 tarefas, taxa ~0,08)**. Taxa por
família nas 119 runs: requests **0,67** · httpx 0,33 · rich **0,11** · fastapi
**0,08**.

**Bônus decodificado (rel. 04 §1.4)** — o scorer oficial (`verification.py`):
roda pytest **só nos arquivos tocados pelo test_patch**, exige **exit 0 no
arquivo inteiro** (não só o f2p novo), e **reseta todo arquivo de teste que o
agente tocar** (mexer em teste é inútil por construção). E **65,9% dos
arquivos-alvo pré-existem** (rich 47/48, requests 12/13) → dá para rodar na fase
1 exatamente o que será julgado. Em fastapi o alvo é 1 arquivo novo (p2p local
= 0 → risco de regressão mínimo).

---

## 2. A alavanca convergente — três relatórios chegaram nela de forma independente

Os relatórios 01 (estado da arte), 03 (G9) e 06 (fora da caixa) concluíram o
mesmo mecanismo por caminhos distintos:

> **Tirar a decisão de lógica das mãos do modelo: gerar vários candidatos baratos
> e deixar um ORÁCULO EXECUTÁVEL + FILTROS MECÂNICOS escolher.**

O modelo faz o que faz bem (localizar — 9/10 acertam o arquivo; ler/interpretar
o issue) e para de fazer o que faz mal (decidir a semântica exata que 1 teste
pinça). Evidência de ganho da literatura:

| Camada | Técnica | Ganho medido | Fonte (rel.) |
|---|---|---|---|
| **Candidatos** | Best-of-N re-amostrando SÓ a edição (mesma exploração; temp 0/0.6/0.8; ~1 chamada cada) | DeepSWE 42,2→59,0 · Skywork 38→47 · SWE-Gym 20,6→32,0 · SWE-RL 33,6→41,0 | 01-T1 |
| | Personas/estratégias distintas no pool + motores determinísticos (diff de versão futura, mutação AST) | CodeT +18,8pp pass@1 · ChatRepair 162 bugs/US$0,42 | 06-#1,#3,#4 |
| **Oráculo** | Repro do issue que **FALHA pré-fix** ("pela razão certa") — filtro, não sugestão | SWT-bench ~20→47,8 (dobra precisão) · libro 15,9→18,5 · Otter: precisão 65–92% | 01-T2, 03-a |
| | **Família adversária**: compor N≥2 o mecanismo citado no issue (duplo wrap, proxy, recursão) | mata a sub-causa S1 (caso fastapi_5077) | 03-Fase C |
| | Poda de testes que o fix pode legitimamente mudar (P2P do juiz local) | Agentless §3.3.2 | 01-T2-5 |
| **Eleição** | Seleção por execução entre 2+ candidatos | CodeMonkeys 45,8→57,4 · R2E-Gym 34,4→51,0 Best@26 | 03-b |
| | Ranker de propriedades (assinatura preservada, 1 arquivo, sem tests/, minimidade) | Prophet/survey APR | 06-#7 |
| | Desempate: juiz LLM pairwise — **só como desempate** | +1,1pp em SWE (Nemotron) | 01-#8 |
| **Guardrails** | Lint/py_compile automático pós-edição (feedback de tool, sem gastar chamada) | +7,7pp (SWE-agent) | 01-T3 |
| | Detector de repetição (≥10 ações repetidas = 89% de falha) | preditor barato de trajetória morta | 01-T3 |
| | Teto duro de exploração (~8 chamadas) + skeleton/repomap; viradas de editar→testar valem mais que contexto | Devstral 36,8→46,8 (30→50 turnos); contexto maior dá ≤2pp | 01-T5 |
| | `git log/show` do snapshot (o `.git` está completo nos tgz) = few-shot de patches vizinhos grátis | Repository Memory (arXiv 2510.01003) | 03-d |

### O loop de reparo concreto (rel. 03, cabe em ~24–28 de 30 chamadas)
6 fases com tetos duros: **A** contrato (grep símbolo → arquivo de teste vizinho
→ repro que FALHA pré-fix; sem repro vermelho, não edita) → **B** patch mínimo
3–6 linhas + feedback (máx. 2 ciclos; se não verdegear, voltar a A, nunca editar
às cegas) → **C** estressar o contrato (repro_2 = família adversária N≥2) →
**D** 2º candidato só se C falhar (2 candidatos × 2 repros) → **E** regressão no
arquivo de teste vizinho + **gate de conteúdo** (a saída do pytest precisa citar
o que o diff altera; verde irrelevante não conta) → **F** entrega + reserva.
Os 7 prompt-keys prontos estão em `03_g9_logica_certa.md` §3.

### Adaptação por segmento (rel. 04 §6 — complementa o loop genérico)
- **rich micro (26)**: repro-de-renderização (`Console(record=True)`, compare
  byte a byte); enunciado é um título de 138 chars — alocar repro, não análise.
  Regra dura: **nunca terminar sem patch** (rich_3469 deu patch vazio 2× com
  gold de 1 linha).
- **fastapi src (36)**: repro do exemplo do PR (13/67 trazem código) via
  TestClient; alvo é arquivo novo (sem p2p local); para docs_src+core, só o
  fluxo do exemplo do tutorial precisa funcionar (não a feature de 184 linhas).
- **requests (13)**: mudança cirúrgica — o arquivo-alvo tem ~324 testes e o juiz
  exige exit 0; proibido "melhorar" além do estrito (proteger p2p).
- **multi-arquivo 2-5 (21)**: grep de todas as chamadas do símbolo antes de
  editar; pontos-que-mudam-junto como checklist obrigatório.
- **abandonar por design**: módulo-novo / >40 linhas / 12k linhas (7 tarefas) —
  fallback único "submeta algo plausível e saia".

Matemática do potencial (rel. 04 §5): hoje ≈ 16-17/129 ≈ **0,13**; fechando
rich micro e fastapi src para ~0,35 e multi para ~0,60: **0,24–0,27** — o dobro,
sem depender de melhorar o raciocínio do modelo.

---

## 3. Pós-treino: o que muda o patamar (mas só depois do pool)

O relatório 02 desfaz dois diagnósticos errados do repo e dá a receita:

1. **O pool é o gargalo, não o método.** 19 tarefas com snapshot geram 43–66%
   de grupos GRPO silenciosos (o smoke local mediu reward 100% zero). GRPO sobre
   19 tarefas não tem sinal — sintetizar **300–800 tarefas** com o pipeline
   SWE-smith nos 4 repos já clonados (variantes procedurais por AST custam zero,
   yield ~40%) e pré-filtrar por pass@4 ∈ (0,1–0,9).
2. **"SFT perdeu do base" foi artefato de dados, não veredito.** Eram 4–5
   trajetórias sem filtro. A literatura (SWE-Gym: <500 trajetórias boas → +14%;
   Learnability Gap/BREAD) pede: rejection sampling, cap de 3/tarefa, trajetórias
   mínimas (1,5× do mínimo), sem heredoc/repetição (G3), mix 80/20 simples+
   complexo, aluno-corrige-professor no 1º erro (SCoRe).
3. **Reward com gate multiplicativo**: `R = 0 se qualquer regressão P2P; senão
   fração_f2p` + degrau de formato 0,1 + **veto com contador para patch que toca
   `tests/`** (o hack dominante: 2%→33% em 164 passos). A fórmula atual dá +0,1
   com regressão — exchange-rate explorável.
4. **Hiperparâmetros**: LoRA r=32/α=64 (zona estável sob RLVR; colapso em 64–128),
   **lr 2e-5** (o 1e-5 atual é lr de full-FT), `mask_truncated_completions=True`,
   `scale_rewards=False`, `epsilon_high≈0.28`, β=0 — TRL 1.x já suporta; faltam
   flags no `treinar_grpo.py`.
5. **max_seq 2048 torna o loop multi-turno intratável no treino** — assumir a
   formulação agentless: estágio pivot single-turn com reward funcional de
   tool-call (sem juiz, ~4× mais barato — PivotRL/Nemotron SWE1→SWE2) antes do
   GRPO e2e com o juiz. **O prompt de treino tem que ter a forma do prompt de
   reparo no serving**, senão o adapter sai de distribuição.

---

## 4. Plano de execução ordenado (cada passo falsificável)

| # | Experimento | Custo | Confirma se… | Falsifica/aborta se… | Origem |
|---|---|---|---|---|---|
| E0 | **Higiene documental**: sync `GARGALOS_HARNESS.json` ↔ MD (v3=0.15, IDs G9-G11 faltam, evidência G4), anotar que o gate 24/11 rodou GLM, marcar placares pré-28/11 como juiz-específico, `erro_juiz` na taxonomia | ~zero | — | ignorar = toda decisão futura pode herdar número errado | 05-Q10, C1/C4/C8/C10 |
| E1 | **Transferência GLM→Gemma** (existencial): 5 tarefas representativas no Gemma local (Ollama) comparando flags/desfechos com o run GLM | grátis (Ollama) | desfechos coincidem em ≥4/5 | divergência forte em ≥2/5 → congelar otimização de prompt e priorizar regras mecânicas/infra | 05-Q1 |
| E2 | **Tradução orçamentária do loop**: re-simular os traces do 09b sob 30 chamadas/7 min | zero API (parse dos eventos.jsonl) | ≥70% sobrevivem | <70% → fixar teto maior ou política de entrega antecipada (2/9 falhas já morreram por TEMPO com chamadas de sobra) | 05-Q2, W4 |
| E3 | **F2P sintético por tarefa**: 1 repro por issue (GLM fora do agente, crítico "falhe pela razão certa"), validar falha pré-fix + passe pós-gold | centavos | ≥12/19 tarefas com repro válido → o loop da seção 2 está confirmado | <50% → o loop N não tem sinal; gargalo volta a ser capacidade bruta | 03-§4 |
| E4 | **Recuperação por versão futura** (sem LLM): diff AST entre função do snapshot e a cópia instalada no venv/wheelhouse | horas, script | ≥2/10 tarefas G9 recuperáveis → alavanca determinística nova | 0/10 (checar wheels mais novos antes de abortar) | 06-#1 |
| E5 | **Guardião de propriedades** (zero modelo): scorear os 19 patches reais do painel | zero | separa ≥6/10 plausíveis-errados sem rebaixar acertos | correlação ~0 | 06-#7 |
| E6 | **Oracle coverage do ensemble**: 5 candidatos nas 10 falhas G9 | baixo | ≥3/10 com candidato promissor no pool | pools idênticos (temperatura não diversifica → usar personas) | 06-#4 |
| E7 | **A/B v11** = v8 + 7 prompt-keys + tetos por fase, nas 7 tarefas duras (5077, 3469, 6757, 6644, 7315, 7328, 3772) ×2 reps, depois painel completo | ~US$0,3 | as 3-alvo viram ✓ sem regredir as 12 estáveis | G9 persiste nos mesmos pontos **com** repro vermelho rodado → próximo degrau é seleção externa, não prompt | 03-§4 |
| E8 | **Síntese do pool + treino** (Fases A→E do rel. 02): SWE-smith procedural → trajetórias filtradas → SFT → pivot GRPO → e2e com juiz | CPU + L4x4 | reward médio +0,15 em ≤100 passos; gate A/B +2 sem regressão | reward flat 30 passos / patch-vazio subindo / truncadas >30% | 02-§3 |

**Ordem lógica**: E0–E2 não têm dependência e são quase grátis; E3 decide se o
loop (E7) vale; E4–E6 alimentam a camada de seleção que o loop usa; E8 só
depois do pool existir. O E1 corta o caminho inteiro se a transferência falhar.

---

## 5. O que abandonar / parar de fazer

- **"docs_src é o maior bloco"** — era 15/129, não 67. Prioridade real: rich
  micro (26) e fastapi src (36). (rel. 04)
- **GRPO sobre as 19 tarefas** — sem sinal por construção; sintetizar pool
  primeiro. (rel. 02)
- **Métrica "cobertura do gold"** — não prediz nada (67% passou, 0% passou). (rel. 03)
- **Escalar contexto/tokens** — ≤2pp medidos (DeepSWE); retorno está em rollouts
  e seleção. (rel. 01)
- **LLM-as-judge como sinal primário** — só desempate (+1,1pp em SWE). (rel. 01)
- **Simplificar o scaffold para bash-only** — modelo pequeno faz 9,0% bash-only
  vs 40,2% em scaffold estruturado; manter ACI. (rel. 01)
- **Placares pré-28/11 como referência** (9/19, 10/19 sem qualificar o juiz) e o
  orçamento "5,5 min sweet spot" da v10 (documentado como erro de leitura pela
  linha 06 e nunca reconciliado). (rel. 05, C5/C9)
- **Prompts emocionais** ("gorjeta $2000") — medido que PIORA. (rel. 01)
- **Mais leitura como resposta a falha** — falhas consomem 3,5× mais passos; o
  antídoto é repro empírico, não análise. (rel. 03/04)

---

## 6. Riscos vigiados

1. **Transferência GLM→Gemma não testada** (E1) — todas as regras atuais podem
   apontar para um modelo diferente do que roda na submissão.
2. **Falso-verde**: "verificou e ficou verde" já entregou patch errado
   (fastapi_5077) e a correlação verificação↔resolução desaba nas difíceis
   (88% → 38–43%). A resposta não é verificar mais — é **verificar com
   falsificador** (repro que falha pré-fix). (rel. 05 C6, 03)
3. **Fidelidade juiz↔scorer**: overlay caseiro ≠ wheelhouse do Kaggle; nas
   fastapi com overlay o juiz local exige só f2p (`pass_to_pass_ok: 0`) —
   "resolvida" local pode ser menos exigente que o scorer. (rel. 05 W5)
4. **rich_3772 injulgável** (baseline pendura) — 1/19 zona cega; cache do
   baseline resolve com custo único. (rel. 05 W12/Q9)
5. **Vício de amostra**: fastapi tem n=2 no painel (1 sempre-acerto); conclusões
   sobre fastapi com n=2 são frágeis — o mapa do rel. 04 mitigou com as 129
   tarefas, mas o A/B local continua pequeno. (rel. 05 W13)

---

## 7. Índice dos relatórios

| Arquivo | Conteúdo |
|---|---|
| `01_estado_da_arte_swe.md` | 14 técnicas ranqueadas com números e URLs; top-5 detalhadas; o que a literatura mede sobre G9 |
| `02_pos_training_lora_grpo.md` | crítica ao plano de treino + receita Fases A–E executável em L4x4/max_seq 2048 |
| `03_g9_logica_certa.md` | descontaminação do G9, sub-causas S1–S6 com trace, loop de 6 fases + 7 prompt-keys, experimento falsificável |
| `04_mapa_das_tarefas.md` | anatomia das 129, decodificação do scorer, padrões resolvida×falha, mapa de valor, técnicas por segmento (script: `scripts/minerar_tarefas.py`) |
| `05_livro_razao_fraquezas.md` | 20 provados / 12 afirmados / 10 contraditórios; 15 fraquezas fora da lista G; 10 perguntas com experimento mínimo |
| `06_fora_da_caixa.md` | 7 ideias não-óbvias com teste barato de falsificação e ranking |
