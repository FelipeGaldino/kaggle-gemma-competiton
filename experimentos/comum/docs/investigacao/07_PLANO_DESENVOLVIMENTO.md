# Plano de desenvolvimento — as ideias fora da caixa viram cartões de build

> Complemento da síntese (`00_SINTESE.md`): aqui as 7 ideias do relatório 06
> deixam de ser conceitos e viram **cartões de desenvolvimento** — o que
> construir, em qual arquivo, onde encaixa na infraestrutura que já existe
> (esteira `10`, loop v11 do `03`, skills da variante, juiz `comum`), esforço
> e o teste barato que confirma ou mata cada uma.
>
> Restrição estrutural que molda tudo: **no Kaggle o agente só leva prompt +
> skills + as tools do harness** (read/write/edit/run_command). Componentes
> mecânicos pesados rodam LOCAL (esteira) ou viram RECEITA DE PROMPT; nada
> depende de infra nova na submissão. Checkpoint de viabilidade marcado onde
> importa (CP1).

---

> **REVISÃO CRÍTICA (29/11) — mudança de direção no C1:**
> A ideia de embarcar versões futuras dos 4 pacotes (`requests 2.34.2`, `rich 15.0.0`,
> `fastapi 0.141.1`, `httpx 0.28.1`) na submissão foi **REJEITADA como mecanismo de
> solução**. Motivo: é **vazamento de benchmark / gabarito** — só funciona em bugs
> históricos desses 4 repos (0% de ganho em bugs reais inéditos ou repos fora desses 4),
> contradizendo o objetivo de construir uma solução genuinamente boa.
>
> **O que aproveitamos da investigação do C1:** ao auditar `robust-edit/scripts/setup.py`,
> descobrimos o mecanismo real de instalação de ferramentas no sandbox (`run_skill_script`
> → `find_workspace()` → copia `scripts/*.py` para `.git/agent/`, fora do `git diff`).
> Isso destrava um **toolkit determinístico 100% generalizável** (funciona em QUALQUER
> repo Python) a **zero chamadas extras de setup**:
> - `.git/agent/context.py` (call-sites/irmãs C6 + teste vizinho + `git log` few-shot)
> - `.git/agent/gate.py` (verificação mecânica **red-before/green-after** + **content gate**
>   anti-S4 + **guardião E5** + **checkpoint best-so-far** do E2 + **eleição Best-of-N** C4)
>
> O E4 fica registrado apenas como achado diagnóstico de ambiente (por que o G12 vaza
> versões novas localmente). A variante **`v11`** implementa o toolkit generalizável.

---

## Mapa geral: onde cada cartão encaixa

```
                    ┌─────────────────────────────────────────────┐
                    │            LOOP DO AGENTE (submissão)       │
  issue ──► FASE A  │  contrato ──► repro que FALHA pré-fix       │◄── C5 (asserts)
  snapshot ─►       │      │                                       │◄── C6 (irmã)
                    │      ▼                                       │◄── C1-skill (upstream)
                    │  patch mínimo ──► família adversária ──►     │
                    │  FASE D: N candidatos ──────────────────┐    │◄── C4 (ensemble)
                    │                                         ▼    │
                    │  FASE E: gate de conteúdo + entrega          │
                    └──────────────────────────────────┬──────────┘
                                                       │ patch
        ┌──────────────────────────────────────────────▼──────────────┐
        │                 ESTEIRA LOCAL (esteira.py)                   │
        │  C1 recuperador (hint/hunk) ─► candidatos ─► C4 eleição      │
        │  C3 motor de mutação (candidatos extras) ─────────────┘      │
        │  C2 guardião de propriedades ─► re-rank/flag ─► juiz         │
        │  diagnostico.py: flags novas (repro_falhou_pre_fix,          │
        │  gate_de_conteudo, familia_adversaria, guardiao_score)       │
        └─────────────────────────────────────────────────────────────┘
```

---

## C1 — Recuperador de fix upstream (ideia 1 do rel. 06) · prioridade ALTA

**O que construir** — `experimentos/10_esteira_harness/src/recuperador_upstream.py`:
1. Input: workspace da tarefa + nome da lib + arquivo-alvo (o agente acerta 9/10).
2. Localizar a versão INSTALADA do módulo: `site-packages` do venv do sandbox
   (G12 provou que a cópia estática está lá — `requests 2.34.2` sobre snapshot
   antigo) e, localmente, os wheels do wheelhouse.
3. Extrair a função/classe alvo das duas versões (libcst ou `ast` + `unparse`),
   gerar hunks candidatos (diff das duas árvores, recortado na janela da função),
   ranquear por keywords do issue.
4. Saída: 2–4 hunks prontos com 5 linhas de contexto cada.

**Onde encaixa**:
- **Local**: como gerador de candidatos do ensemble (C4) e como "hint" medido
  na esteira — mede cobertura real nas 19 sem gastar chamada de agente.
- **Submissão**: skill de prompt — "antes de decidir a lógica, leia a versão
  INSTALADA do módulo e compare a função-alvo com sua cópia; se a instalada
  diverge de forma que resolve o issue, porte o hunk (nomes/linhas do snapshot)".

**CP1 (checkpoint antes de investir na skill)**: confirmar com 1 trace que o
sandbox do Kaggle expõe `site-packages` via `run_command`/`read_file`.

**Teste que decide (E4)**: script SEM LLM sobre os 19 snapshots.
✅ Sucesso: ≥2/10 tarefas G9 com o hunk do gold recuperável → alavanca
determinística nova. ❌ Abort: 0/10 (checar wheels mais novos antes de abortar).

**Esforço**: 1–2 dias de script. **Risco**: refatoração entre versões; docs_src
não tem "versão futura" (mas docs_src são só 15/129 — ver síntese §1.4).

---

## C2 — Guardião de propriedades (ideia 7) · prioridade ALTA · custo ZERO de modelo

**O que construir** — `experimentos/comum/src/guardiao_patch.py`:
checks determinísticos sobre qualquer diff: assinatura da função preservada
(AST) · nº de arquivos ≤2 · nada em `tests/`/CI (anti-G10) · sem imports novos
(ou ≤1) · tamanho ≤K linhas (golds são micro: mediana 8 add, rel. 04 §1.2) ·
edição dentro da função localizada · score composto. **Rebaixa, nunca reprova
sozinho** (golds grandes violariam a própria minimidade — risco do rel. 06).

**Onde encaixa**: no esteira entre patch e juiz (re-rank + flag
`guardiao_score` no `diagnostico.py`) · como gate pré-submit na Fase E do v11 ·
como eleitor dentro do C4.

**Teste que decide (E5)**: scorear os 19 patches reais do painel (já existem).
✅ Separa ≥6/10 plausíveis-errados sem rebaixar os acertos. ❌ Correlação ~0.

**Esforço**: ~1 dia. É o cartão de melhor razão custo/benefício do plano.

---

## C3 — Motor de mutação AST (ideia 3) · prioridade MÉDIA

**O que construir** — `experimentos/comum/src/motor_mutacao.py`: libcst com 6
mutadores (troca de operador `<`↔`<=`, `==`↔`!=`, `and`↔`or`; off-by-one;
inserção de guarda `is None`/early-return; troca de constante/default; inversão
de condição). Input: função localizada. Saída: candidatos filtrados por
(compila + testes visíveis + propriedades do C2). O modelo só ranqueia
finalistas (1 chamada) — ou nem isso, se o C2/C4 decidir.

**Onde encaixa**: LOCAL primeiro — candidato extra do ensemble (C4) + mineração
(qual família de bug é mutação-coverável → vira receita de prompt). Na
submissão, só se CP1 permitir carregar script e rodar via `run_command`
(hard-coded: **não investir** em versão in-harness antes disso).

**Teste que decide**: cobertura — algum mutante equivalente ao gold em ≥3/10
tarefas G9, com ≤200 candidatos/função. ❌ Explosão combinatória ou ≤1/10 (bugs
são estruturais → trocar a família de mutadores e re-testar 1× antes de abortar).

**Esforço**: motor ~50 linhas por mutador; 2–3 dias com filtros.

---

## C4 — Ensemble + eleição mecânica (ideia 4) · prioridade ALTA

**O que construir**: extensão da Fase D do loop v11 — o pool de candidatos vira:
1 persona "one-liner minimalista" (temp 0) · 1 "estilo upstream" (saída do C1,
se houver hunk) · 1 "defensivo com guarda" (temp 0.8) · 1 mutante do C3 (se
existir). Eleição em cascata, tudo mecânico:
`repro_1 ∧ repro_2 passam` → `pytest do arquivo de teste vizinho` →
`C2 maior score` → `maioria AST-normalizada` (unparse sem docstrings/comentários,
diff canônico) → `juiz LLM só em empate` (1 chamada).

**Orçamento** (medida do rel. 01-T1): candidatos re-amostam SÓ a edição
(~1 chamada cada; exploração compartilhada). Default N=2 (2 candidatos × 2
repros ≈ Fase D atual); N=4 só se a exploração fechou em ≤8 chamadas.

**Onde encaixa**: Fase D do v11; e no local, como eleição do esteira entre
candidatos do C1+C3+agente.

**Teste que decide (E6)**: oracle coverage — 5 candidatos nas 10 falhas G9;
✅ ≥3/10 com candidato promissor no pool. ❌ Pools idênticos (temperatura não
diversifica → trocar por personas/estrutura, não sampling).

**Esforço**: 2–3 dias após v11 existir. **Depende de**: loop v11 (E7) e C2.

---

## C5 — Asserts como oráculo, inversão de papel (ideia 5) · prioridade ALTA · quase só prompt

**O que construir**: prompt-key na Fase A/C do v11 — antes de editar, o modelo
escreve **3–5 asserts executáveis** do comportamento esperado, extraídos do
texto do issue (`assert f(x) == y`, casos-limite citados). Esses asserts +
repro_2 formam o oráculo dos candidatos. Regra anti-correlação de erro: um
assert que reprova o próprio repro descarta o repro, não o assert.

**Onde encaixa**: v11 Fase A/C (é o repro_2 decomposto); flag
`criou_asserts` no diagnóstico; no treino futuro (rel. 02 Fase B: trajetórias
com essa etapa ensinam o comportamento certo ao LoRA).

**Teste que decide**: 3 tarefas G9 com gold conhecido — asserts do modelo
executados contra (a) gold e (b) patch errado do painel; ✅ discriminam ≥2/3
(gold passa na maioria, patch errado falha em ≥1). ❌ Asserts reprovam o gold
(issue sem comportamento observável → ideia morta nessa distribuição).

**Esforço**: horas (prompt + validação). É o multiplicador mais barato do plano.

---

## C6 — Transplante de função irmã (ideia 6) · prioridade MÉDIA · receita de prompt

**O que construir**: primeiro a análise manual (horas, sem código): nos 10
golds G9 do painel, verificar se existe no snapshot um trecho com a lógica
correta (irmã/clone/call-site). Se a presença for alta, virar prompt-key:
"antes de editar, procure no repo onde ESTE comportamento já existe correto
(irmã/call-site do mesmo padrão) e porte com rename; o gold típico muda o ponto
central + irmãos" — generalização do padrão "todos os sites" que já converteu
7505/5077 (rel. 03, prompt-key 3).

**Onde encaixa**: v11 Fase A (antes da 1ª edição) e receita do segmento
multi-arquivo (rel. 04 §6.4).

**Teste que decide**: análise manual; ✅ ≥3/10 têm irmã correta portável por
rename plausível. ❌ ≤1/10 (padrão único no repo → descartar sem código).

**Esforço**: horas. **Risco**: irmã sutilmente diferente ≠ gold (por isso o C2
rebaixa transplantes que violam propriedades).

---

## C7 — Probe de memorização do PR upstream (ideia 2) · prioridade BAIXA · 1 tarde

**O que construir**: probe offline zero-contexto — Gemma (Ollama, grátis) e
GLM: 5 tarefas × 5 amostras ("complete a função corrigida"), 5-gram overlap
contra o gold; controle = 5 issues inventados.

**Leitura honesta**: se o GLM memorizar e o Gemma não, o uso não é no serving —
é no **professor** (gerar trajetórias SFT do rel. 02 Fase B com o fix real,
fazendo o LoRA aprender o padrão de edição, não decorar). Se ninguém memorizar,
ideia morta por centavos.

**Teste que decide**: ✅ overlap médio ≥3× o controle em ≥2 tarefas.

**Esforço**: 1 tarde. Rodar em paralelo com qualquer outra coisa.

---

## Ordem de execução recomendada (dependência + custo)

| Onda | O quê | Por quê nessa ordem |
|---|---|---|
| **1** | C2 (guardião) + C1-script (recuperador) + E0/E2 da síntese | Zero custo de modelo; C2 melhora TUDO que vem depois; C1 pode revelar alavanca determinística nova |
| **2** | E3 (f2p sintético) + E6 (oracle coverage) + C7 probe + análise manual do C6 | Centavos; decidem se C4/C5/C6 valem a integração |
| **3** | Loop v11 (prompt-keys do rel. 03) **+ C5 (asserts) + C6 (irmã)** → A/B na esteira | É o ciclo de reparo do agente; os cartões de prompt entram junto pra não pagar 2 A/Bs |
| **4** | C4 (ensemble completo) + C3 (motor de mutação) + **CP1** | Depende do v11 e do C2; CP1 decide se C1/C3 ganham versão in-harness ou ficam só locais |
| **5** | Pool sintético + treino (rel. 02 Fases A–E) | Só depois do loop comportamento estar bom — o treino amplifica o comportamento que existe |

**Contribuição esperada por cartão** (sobre o potencial 0,13 → 0,24–0,27 da
síntese §2): C1 é o único com upside fora da curva (determinístico — se ≥2/10
recuperáveis, muda o patamar); C2+C4+C5 atacam o G9 real por 3 ângulos
complementares (filtro, eleição, oráculo); C3 e C6 cobrem os segmentos onde
mutação/analogia funcionam; C7 é opção de valor assimétrico.

## Revisão por CUSTO DE TESTE (medido, não estimado)

> Premissa verificada em 29/11: a esteira **já roda em paralelo** (`--paralelo N`,
> default 3, porta efêmera desde o G15, juiz serializado 1 por repo com lock) e
> a máquina local é **M1 Pro 8 cores / 16 GB**. Custos empíricos do painel v8:
> **281 chamadas ≈ US$0,30** (4,07M tok in / 182K out) · fase de agente =
> **52 min sequenciais para 19 tarefas** (mediana ~2,3 min/tarefa, 93–425 s).

### Tabela de custo real por item do plano

| Item | Chamadas GLM (USD) | Wall-clock sequencial | Com `--paralelo 3-4` | Gargalo real |
|---|---|---|---|---|
| E0 higiene docs | 0 | — | — | **horas de edição manual** |
| E2 simulação de budget | 0 | minutos (parse de traces) | — | dev: meio dia de script |
| E5/C2 guardião | 0 | minutos (AST sobre 19 patches) | — | dev: ~1 dia |
| E4/C1 recuperador | 0 | minutos (19 snapshots) | — | dev: 1–2 dias |
| C6 análise de irmãs | 0 | — | — | **leitura manual 2–4 h** |
| E3 f2p sintético | ~60 (US$0,06) | ~40 min (19×~3 chamadas + juiz) | **~5–10 min** (disparar as 19 de uma vez) | juiz por repo (serial) |
| E6 oracle coverage | ~50 (US$0,05) | ~2 h (50 pytest de 30–90 s) | **~30–45 min** | pytest (CPU local) |
| E7 A/B v11 (7×2) | ~380 (US$0,40) | ~1,5 h (agente 52 min + juiz) | **~25–40 min** | juiz por repo |
| E7 painel completo (19×2) | ~1.060 (US$1,15) | ~3–4 h | **~1–1,5 h** | juiz por repo |
| E1 transferência Gemma | **0** (Ollama) | ⚠️ 3–5 h para 5 tarefas (modelo ~10–20 tok/s no M1) | **não ajuda** — model-bound, o Ollama divide o mesmo chip | **modelo local** |
| E8 dados do treino (Fases A–B) | 11–28 mil (US$12–30) | 20–50 h | **~5–12 h** (`--paralelo 6`) | CPU + rate de API |
| E8 treino GPU | 0 (Kaggle L4x4) | horas/dias de GPU | — | quota Kaggle |

### O que essa revisão muda

1. **A hipótese está confirmada com dados**: API GLM + harness local + paralelo
   corta o wall-clock **~3–4×** nos itens de agente, e o custo em dólar das
   **ondas 1–4 inteiras é < US$2**. O gargalo de verdade é **hora de
   desenvolvimento** (scripts/skills), não custo de teste — a ordem das ondas
   continua certa, mas agora dá para sobrepô-las: enquanto um script é escrito,
   os testes de outro cartão rodam em background.
2. **E6 sem harness** (ataalho novo de custo): a pergunta do oracle coverage só
   precisa de *candidatos* — geração de patch é 1 chamada de API com
   issue+contexto num script standalone (sem loop de agente, sem esteira).
   Cai de "rodar a esteira 10×" para "50 chamadas + 50 pytest".
3. **E8 com atalho de triagem (base documentada)**: o pré-filtro pass@4 do pool
   não precisa do modelo treinado — o achado DARE (rel. 04 §4: ordenação de
   dificuldade estável entre populações de agentes, ρ 0,81–0,92) justifica
   triar com **GLM** (barato, rápido) e reservar o modelo treinado para o
   treino. Corta a exposição de US$30+ pela metade na primeira rodada.
4. **E1 é a exceção que confirma a regra**: local+grátis ≠ rápido. Ollama 12B no
   M1 é model-bound (paralelizar não acelera). Duas saídas honestas:
   (a) escopo reduzido — 5 tarefas comparando **flags/desfechos**, não resolve
   completo (a pergunta é "os modos de falha transferem?", não "qual placar");
   (b) RunPod vLLM ~US$0,40/h × 1–2 h = US$<1 para a resposta no mesmo dia.
5. **Teto prático de paralelismo nesta máquina**: 4 agentes simultâneos (8
   cores ocupados por pytest + pip install são disk-IO pesado; 16 GB de RAM);
   o juiz continua 1 por repo (lock) — painel não fica mais rápido que o juiz
   do repo mais lento (rich_3772 = 15 min, outlier injulgável; com cache de
   baseline do G17-Q9, esse teto cai).

### Receita de execução "custo mínimo"

```bash
# onda 1-2 (tudo < US$0,15 e < 1 h de máquina na prática)
./.venv/bin/python experimentos/10_esteira_harness/src/esteira.py rodar \
    --variante v11 --tarefas <7 duras> --repeticoes 2 --paralelo 4   # E7 dirigido
# E3/E6: script standalone contra a API (sem esteira), 19/50 chamadas em voo simultâneo
# E1: Ollama escopo-reducido (flags) OU RunPod 1-2 h se quiser painel completo
```

## Principais riscos técnicos dos cartões

1. **C1**: versão instalada divergiu demais da linha do snapshot → hunk não
   aplicável; mitigação: gerar hunks por FUNÇÃO (não arquivo inteiro) e rankear
   por keywords do issue.
2. **C2**: golds grandes/multi-arquivo violam minimidade → o guardião só
   rebaixa no rank, nunca reprova sozinho (senão é falso negativo mecanizado).
3. **C4**: orçamento de chamadas — N=4 só com exploração ≤8; os motores
   determinísticos (C1/C3) existem justamente pra não gastar chamada de modelo
   por candidato.
4. **C5**: asserts podem codificar a MESMA intuição errada que gerou o patch
   (correlação de erros oráculo↔gerador) — por isso repro_2 (família adversária)
   e asserts são sinais SEPARADOS na eleição.
5. **Todos in-harness**: dependem do CP1 — sem script na submissão, C1/C3 viram
   receita de prompt (menos forte, ainda útil) e maquinaria pesada fica local.
