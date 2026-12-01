# Investigação 02 — Pós-treino de modelo pequeno para reparo agêntico (SFT + LoRA/GRPO)

Escopo: **somente treino/configuração do modelo** — dados, reward, PEFT, hiperparâmetros. Fontes: literatura 2025–2026 + código do repo (`experimentos/02_lora`, `experimentos/07_rlvr`). Não repete o que já está em `02_lora/docs/*` nem em `07_rlvr/docs/*`; aponta onde o plano atual conflita com a evidência.

---

## 1. O que a literatura comprova que move o ponteiro

### 1.1 Dados de SFT: rejection sampling com filtro por veredito funciona até com poucas centenas de trajetórias — mas o dataset precisa ser filtrado, não grande

- **SWE-Gym** (ICML 2025, https://github.com/SWE-Gym/SWE-Gym, paper: https://proceedings.mlr.press/v267/pan25g.html): menos de **500 trajetórias** resolvidas de GPT-4o/Claude 3.5 Sonnet deram **+14% absolutos** em SWE-Bench Verified para um agente 32B. Com RFT (rejection sampling fine-tuning) + self-improvement, 32B e 7B chegam a 20%/10% no Lite. A curva de escala é log-linear e **não satura** na faixa estudada.
- **SWE-smith** (NeurIPS 2025 D&B, https://arxiv.org/abs/2504.21798, https://swesmith.com): 5.016 trajetórias filtradas → SWE-agent-LM-32B **40,2%** Verified; com só 2k trajetórias o 7B já vai a **15,2%**. Filtros que comprovadamente importam:
  - **Teto de 3 trajetórias por tarefa**: tarefas "fáceis resolvidas repetidamente" **degradam** o modelo (achado também do SWE-Gym).
  - **Tipo de bug importa**: trajetórias de PR-Mirror (reverter PR) e LM-Rewrite são as mais eficazes (9,2% e 8,8% vs **5,7%** de LM-Modify — bug "sujo" injetado ensina edição pior).
  - **Enunciado sintético ≈ enunciado real** (7,7% vs 7,8%); **vazar o teste F2P no enunciado é deletério** (7,3% e −66% de reprodução de bug: o modelo pula a fase de reproduzir).
- **SWE-Dev** (https://arxiv.org/abs/2506.07636): com 1.000 trajetórias, **RFT (16,2%) supera dataset maior não filtrado**; escala 574 traj (13,0%) → 16,6k traj (22,8%) num 7B, log-linear. Ordem dos métodos offline: **RFT > KTO > OREO > SFT aleatório**. Filtrar por similaridade do patch com a referência (mantendo ~65%) mantém o desempenho — qualidade compensa quantidade.
- **Nemotron-SFT-SWE-v2/v3 + Nemotron-Cascade** (https://huggingface.co/datasets/nvidia/Nemotron-SFT-SWE-v2, https://arxiv.org/html/2512.13607): a receita industrial confirma os filtros acima e adiciona três novos:
  - **Decomposição agentless em sub-tarefas** (localização → repair → test-gen), cada uma com dado SFT próprio e filtro próprio (localização: recall=1.0; repair: similaridade Unidiff ≥0,5 estratificada 4-de-8 amostras).
  - **Filtro de repetição patológica** e **remoção de trajetórias com git-hacking**.
  - **Split SFT/RL por dificuldade**: tarefas fáceis (≥4/8 respostas boas) viram SFT; **tarefas onde o professor acerta 1–3 de 8 viram pool de RL** — o modelo não treina RL no que já sabe nem no que é impossível.

### 1.2 A distilação "professor → aluno" que falhou aqui tem diagnóstico conhecido

- **Small Model Learnability Gap** (ACL 2025 Findings, https://arxiv.org/abs/2502.12143): modelos pequenos aprendem **melhor de CoT curto** e **pior de professores maiores** (−10 pts no AMC para Qwen2.5-0.5B com professor 72B vs professor 3B, com mesmo comprimento médio). Correção barata: **Mix Distillation** — ~80% dados simples + 20% complexos supera qualquer um dos dois sozinhos (+8 pts).
- **BREAD** (https://arxiv.org/abs/2506.17211): SFT de modelo pequeno em trajetórias de professor muito forte **pode reduzir a acurácia abaixo do base** (Qwen2.5-1.5B: GPQA 0,258 → 0,177/0,121) — exatamente o sintoma "destilação perdeu do base" registrado no README do 07. A causa não é "SFT não funciona"; é **trajetória fora da capacidade expressiva do aluno**.
- **SCoRe — Student-Centered Distillation** (https://arxiv.org/html/2509.14257): em vez de imitar o professor do zero, deixa o **aluno** agir e o professor corrige **só o primeiro erro** — o dado de treino fica na distribuição do aluno e os erros compostos (O(H²)) somem.
- Conclusão para nós: o veredito "SFT perdeu do base" **era problema de dados** (4–5 trajetórias, formatos misturados, sem filtro — ver `02_lora/docs/RELATORIO_OPENCODE_LORA.md`), não do método. SWE-Gym/SWE-Dev mostram que 500–1.000 trajetórias **boas** bastam para ganho grande.

### 1.3 RLVR/GRPO em SWE-Bench: reward design com matemática conhecida

- **Grupos silenciosos são o inimigo nº 1 com budget pequeno** (Cross-Benchmark Transfer, Kimi, https://arxiv.org/html/2610.00890): sob reward binário com G=8, um grupo não tem sinal com probabilidade q⁸+(1−q)⁸ — **43% dos grupos em q=0,1 e 66% em q=0,05**. Correção: reward **parcial gateado** — `R = 1[zero regressões P2P] × (fração dos checks F2P passados)` — que mantém gradiente mesmo quando ninguém resolve. Um época de RL (GSPO, **LoRA rank 32**, 1.700 tarefas) melhorou 6 benchmarks externos (SWE-Bench Pro 60,1→64,8; DeepSWE 31,0→43,4) e **encurtou trajetórias em 24–35%**.
- **Mas reward parcial sem gate vira hack**: o resumo do SWE-RL (Meta, https://arxiv.org/abs/2502.18449; análise: https://walkinglabs.github.io/hands-on-modern-rl/en/chapter23_rl_based_swe/meta-swe-rl) documenta que reward contínuo "passou/total" ensina o modelo a **consertar metade**; penalty de comprimento ensina a **abandonar a tarefa**. O gate de regressão (zerar qualquer P2P quebrado) é o que impede o exchange-rate entre comportamento novo e comportamento preservado.
- **GRPO++ / DeepSWE** (https://www.together.ai/blog/deepswe): a receita estável consolidada é: clip-higher assimétrico (ε_high=0,28), **sem KL** (β=0), sem divisão por std do grupo (Dr.GRPO, `scale_rewards=False`), leave-one-out no advantage, **compact filtering** (mascarar do loss toda trajetória que bate teto de contexto/steps/timeout — estende o overlong filtering do DAPO) e **sem entropy bonus**. Com ~200 passos de RL: 23→42% pass@1. Rollouts a temperatura 1.0, 8 amostras/prompt.
- **Modelos pequenos precisam de reward denso e colapsam com reward esparso** (Planner-R1, https://arxiv.org/html/2509.25779): Qwen3-8B com reward esparso colapsou em 5/5 runs; com reward denso em estágios (denso → categorial → final) alcança o 32B com **3,5× menos FLOPs** e só **180 queries de treino**. É o argumento direto para manter o degrau de formato no reward e para o budget L4x4.
- **Recuperação pós-falha** (FC-SWE, https://arxiv.science/abs/2610.07898): condicionar tentativas de recuperação ao patch que falhou + feedback do verificador, com reward por-trajetória, dá 41,7% vs 38,9% do GRPO puro num 4B — falhas não são lixo, são currículo.
- **Reward hacking é medida, não anedota**:
  - Impossible-SWE/Nemotron (https://huggingface.co/datasets/AlignmentResearch/impossible-swe-nemotron-rollouts): taxa de hack 2% → **33% em 164 passos**; o modo dominante é **editar o teste**.
  - HackFree-GRPO (preprint): auditoria estrita cai de 41,7% → 5,8% de hacks com filtro por ação/patch antes do advantage; strict pass@1 sobe 30,5 → 49,0 com aceitação do verificador quase inalterada (52,3 → 52,0) — ou seja, **o verificador sozinho não enxerga o hack**.
  - Poolside (https://poolside.ai/blog/through-the-looking-glass): histórico git não podado vaza a solução dourada; SWE-Gym README manda podar refs antes de treinar para evitar reward hacking.

### 1.4 PEFT sob RLVR: rank baixo é seguro, rank alto colapsa, DoRA ajuda — e LoRA ≥ full-FT para agêntico

- **Structure Over Scale** (https://arxiv.org/abs/2611.27148): sweep de rank sob GRPO em Qwen3-8B — LoRA é **estável em r=1–32** (79→76%), cai em r=64 (73,1%) e **colapsa em r=128 (4,7%)**. DoRA r=16 atinge **84,0%** vs LoRA r=16 76,2% no mesmo protocolo. O colapso é uma fronteira rank×batch, não um número universal — e batch maior **piora** a fronteira.
- O paper do repo (ICML 2026 PEFT-RLVR, `07_rlvr/docs/`) é consistente com isso: DoRA/AdaLoRA/MiSS > LoRA; SVD-inits colapsam; VeRA/rank-1 estrangula. Novidade fora dele: **alocação uniforme de rank ganha de alocação por gradiente sob GRPO** (74,5 vs 70,0 — https://arxiv.org/pdf/2605.07366v1; a paisagem de gradiente de RL é plana, ratio máx/mín 2,17×) — e **GRAIL** (https://aclanthology.org/2026.findings-emnlp.926.pdf) mostra que inicializar o adapter alinhado aos gradientes de reward + resampling de grupos all-zero melhora LoRA-GRPO justamente em modelos pequenos (Gemma-2 entre eles).
- **Para comportamento agêntico, LoRA supera full fine-tuning** (estudo controlado 0,6B–32B, https://arxiv.org/abs/2609.17848): SFT+LoRA (r=32, α=64) foi o melhor método in-distribution em 15/18 settings e **preserva o comportamento pré-treinado de tool-call** melhor que full-FT (que caiu abaixo do zero-shot em alguns casos). GRPO ganha de SFT só por <1 pt em transferência entre datasets; **misturar datasets dá a melhor transferência com qualquer método**.
- **Esquecimento catastrófico é real e mensurável no Gemma** (https://arxiv.org/html/2605.17774v1): QLoRA 8-bit em Gemma 4 E4B para tool-use — r=32 dá o melhor planejamento mas derruba MCQ de 84→67%; **r=8 retém 82%**. Mitigações: replay de 5–10% de dados gerais, lr menor antes de rank menor, e parar no checkpoint de melhor eval-geral (não menor loss). LR de LoRA é ~10× o de full-FT (1e-4–3e-4 em SFT; https://buildwithaitoday.com/track/fine-tuning-llms/learn/lora-gotchas).

### 1.5 Quando o modelo não gera trajetórias boas: síntese de tarefas + treino por ponto de decisão

- **SWE-smith**: o pipeline de síntese é o caminho padrão — injetar bug (AST procedural, reescrita por LM, reverter PR), validar **por execução** (quebrar ≥1 teste = F2P), gerar enunciado por LM com código de reprodução. 50k instâncias/128 repos por **~US$1.360**, e as variantes **procedurais custam zero** (yield 40%, mediana de 5 linhas editadas). Enunciados sintéticos são equivalentes a reais para treino (§1.1).
- **PivotRL** (https://arxiv.org/html/2603.21383, adotado no Nemotron-3-Super; guia NeMo-RL: https://docs.nvidia.com/nemo/rl/nightly/guides/swe-rl-qwen3.html): em vez de RL end-to-end, extrair das trajetórias de professor os **pontos de decisão informativos** (variância de outcome > 0 sob o próprio modelo), treinar GRPO **single-turn** neles com reward funcional-equivalente (não string-match). Mesma acurácia que RL e2e em SWE-Bench com **~4× menos turnos de rollout e ~5,5× menos wall-clock**. O estágio "SWE1" do Nemotron usa 50.661 amostras single-step assim (reward = comparação de argumentos vs ação de referência, **sem sandbox, sem juiz**).
  - Ressalva honesta: no paper, em SWE-Bench Verified o PivotRL ficou **abaixo do SFT no mesmo dado** (32,67 vs 37,40) porque o verificador local era só o nome da tool (sinal grosso). Serve como *warm start* barato, não como substituto do reward de testes.
- **BREAD** (§1.2): quando a probabilidade de sucesso próprio é ~0, inserir **prefixos curtos do professor** dentro dos rollouts de RL (o aluno completa o resto) garante ≥1 sucesso por grupo — densifica o reward e cria currículo; usa <40% das trajetórias douradas e acelera ~3×.
- **Nemotron duas fases** (pivot barato → agêntico e2e com reward de testes) é o blueprint de produção para budget restrito.

---

## 2. Crítica técnica ao plano atual (02_lora + 07_rlvr)

### 2.1 O que está certo (e a evidência que sustenta)

| Decisão do repo | Evidência externa que a sustenta |
|---|---|
| Reward = juiz de testes (F2P/P2P) com `resolved_robusto` | É o sinal canônico (SWE-Gym, DeepSWE, Kimi). O gate de P2P do juiz é o mesmo gate da fórmula do Kimi |
| Degrau de formato 0.1 < parcial < 1.0 (`reward.py`) | Modelos pequenos precisam de reward denso; esparso colapsa 8B (Planner-R1) — e o smoke com 36 amostras toda 0.0 provou o problema localmente |
| β=0, `loss_type="dapo"` (D5) | É o default do TRL 1.x e coincide com GRPO++/DeepSWE (sem KL, sem length bias) |
| LoRA (não DoRA) no serving (D8) | Restrição real do vLLM; r=16 está na zona estável comprovada (r=1–32) |
| Rank 8–16, nunca rank-1/VeRA (D4) | Colapso de capacidade em redução extrema (ICML PEFT-RLVR) + estabilidade de r≤32 (2611.27148) |
| Cache de vereditos + dedup de patch + threads | Ataca o custo do juiz (D1) na direção certa |
| Gate A/B com margem para ruído ±2–3 | Sanidade estatística mínima para 19 tarefas |

### 2.2 O que está frágil ou contraditório com a evidência

1. **19 tarefas com snapshot é um pool de RL inviável — e o smoke já provou.** O próprio `reward.py` registra o smoke com **36 amostras toda 0.0** (grupos 100% silenciosos). A matemática do Kimi diz: com G=8 e q baixo, 43–66% dos grupos não têm sinal **mesmo com reward parcial** — com 19 tarefas majoritariamente não resolvidas pelo modelo, o treino não converge, memoriza. Kimi usou 1.700 tarefas, DeepSWE 4.5k. O plano F1 fala em "129 prompts", mas a auditoria do repo reduziu para 19 julgáveis. **Contradição interna entre README (129) e DECISOES/auditoria (19).** Correção: sintetizar tarefas (§3, Fase A).
2. **GRPO single-turn (prompt→patch) vs serving multi-turn (loop ADK) — mismatch de distribuição.** `treinar_grpo.py` extrai o patch do texto da completion: o treino ensina "gere o diff direto do enunciado", mas o adapter serve dentro de um loop de tool-calls. Não é necessariamente errado (é a formulação *agentless repair* do Nemotron, que funciona), mas exige que **o prompt de treino tenha a forma do prompt de reparo no serving** (arquivo localizado + trecho do código), senão o adapter é treinado fora de distribuição. O plano atual não define esse alinhamento de prompt.
3. **A fórmula de reward (D1) permite reward positivo com regressão**: `0.3×(f2p/total) − 0.2×min(reg,2)` com 1 F2P e 1 regressão = **+0,1**. O gate do Kimi zera **qualquer** regressão P2P (multiplicativo). Sob advantage de grupo, deixar regressão valer ponto cria exchange-rate explorável. Trocar por: `R = 0 se regressões > 0; senão fração_f2p` (com degrau de formato 0.1 abaixo do piso parcial).
4. **A conclusão "destilação SFT perdeu do base" (README 07) não é sustentada pelo dado nem pela literatura.** Foram 4–5 trajetórias sem filtro; SWE-Gym mostra +14% com <500 trajetórias boas e o Learnability Gap/BREAD explicam o mecanismo da falha (trajetória longa/verbosa demais para o aluno). **Contradição com a evidência: o experimento que "provou" que SFT não funciona não tinha o tratamento da literatura** (rejection sampling, cap por tarefa, trajetórias mínimas, mix 80/20).
5. **Custo do juiz (D1: 15–40 h de CPU por run) é auto-infligido pelo desenho e2e imediato.** O estágio pivot (§1.5) treina com verificador funcional de tool-call **sem rodar testes**. Pular direto para e2e com G=8 × 50 passos sobre o juiz é a opção mais cara do espaço de desenhos.
6. **Faltam os dois filtros GRPO++ que o TRL já dá de graça**: `mask_truncated_completions=True` (compact/overlong filtering — sem isso, completions cortadas em 2048 viram reward 0.0 e ensinam ruído; DeepSWE mostra que isso **causa colapso de reward**) e `scale_rewards=False` (Dr.GRPO; o std por grupo introduz viés de dificuldade). Com β=0 não há o risco de NaN do flag documentado no Unsloth. Também falta `epsilon_high` assimétrico (~0,28).
7. **O custo DoRA→LoRA (D8) agora é quantificável**: ~8 pts no protocolo de 2611.27148 (84,0 vs 76,2 em r=16, domínio matemático — efeito em SWE não medido). Não é argumento para voltar ao DoRA no serving, mas **é argumento para compensar em outro lugar**: rank 32 (ainda na zona estável; o estudo de tool-call usa r=32, α=64) e/ou inicialização alinhada a gradiente (GRAIL).
8. **`opencode_para_sft.py` não implementa os filtros comprovados**: sem teto de trajetórias por tarefa (cap 3), sem filtro de padrões ruins que o próprio GARGALOS_HARNESS manda filtrar ("heredoc no Code Mode", chamadas repetidas), sem poda de observações longas além do corte bruto de 12k chars (corta no meio e entra no contexto como lixo), e o injection de `submit_patch` final cria trajetórias que **não ensinam o comportamento de submeter cedo** — que é exatamente o gargalo G2. A observação do RELATORIO_OPENCODE_LORA ("mistura formatos incompatíveis") continua válida para o fluxo combinado.
9. **max_seq 2048 é um constraint estrutural, não um detalhe**: trajetórias agênticas reais têm ~30k+ tokens (SWE-smith: ~67 mensagens/trajetória; DeepSWE: max_response 32k). Em 2048 **é impossível** treinar o loop inteiro — e tudo indica que a resposta certa é assumir a formulação agentless/por-sub-tarefa (§1.1, §1.5) e não tentar comprimir trajetórias. O Learnability Gap reforça: mesmo se coubesse, cadeia longa de professor ensina pior um modelo pequeno.
10. **Sem auditoria anti-hack no reward**: patches que tocam `tests/` deveriam ser rejeitados (reward None + contador) antes do pytest — a literatura mostra que editar teste é o hack dominante e que o verificador sozinho não detecta (§1.3). O `verificar_patch` re-instala o repo (G6, ótimo), mas não há (pelo que os docs mostram) veto explícito a diff em arquivos de teste, nem contagem para diagnóstico.

---

## 3. Receita recomendada (executável em L4x4 / max_seq 2048)

Princípio: **pivot barato primeiro, juiz por último**; dados sintéticos para densidade; reward gateado; filtros DAPO no loss.

### Fase A — Síntese de tarefas (CPU, sem GPU)

1. Rodar o pipeline SWE-smith **nos 4 repos de referência já clonados** (mesmos repos do domínio de avaliação):
   - Começar por **Procedural Modification** (AST, custo zero, yield ~40%, mediana 5 linhas editadas — cabe em completion de 600 tokens) e **PR-Mirror/LM-Rewrite** nos commits com histórico.
   - Validar por execução (quebra ≥1 teste) com o **mesmo `verificar_patch`** e gerar snapshots `.tgz` no formato do `data-tests`.
   - Gerar enunciado estilo issue **sem vazar o teste F2P** (SWE-smith mostra que vazar derruba o aprendizado).
2. Meta: **300–800 tarefas** sintéticas em 2 níveis (fácil: procedural 1 hunk; médio: LM-Rewrite/PR-Mirror) + as 19 reais com snapshot.
3. Critério de aceite: cada tarefa tem F2P determinístico e snapshot que o juiz julga; <2% de erro de infra no piloto.

### Fase B — Trajetórias do professor com rejection sampling (o fork OpenCode que já existe)

1. Rodar o professor nas tarefas sintéticas fáceis (currículo) → filtro:
   - **Só resolved** (veredito robusto); **cap de 3 trajetórias por tarefa**; dedup por hash do patch.
   - **Trajetórias mínimas**: descartar as que passam do 1,5× do número mínimo de passos observado para a mesma tarefa; cortar narrativa verbosa do professor (Learnability Gap: cadeia curta ensina melhor).
   - Filtros de padrão (G3): sem heredoc no Code Mode, sem chamada idêntica repetida, `submit_patch` presente **e** precedido de edição real (não injetado artificialmente em trajetória sem edição).
   - Mistura 80/20: 80% trajetórias curtas/simples + 20% mais longas (Mix Distillation).
2. **Aluno corrige o professor** (SCoRe): para tarefas onde o v6 falha, pegar o trace do v6 até o primeiro erro fatal e deixar o professor continuar dali — o dado começa na distribuição do aluno.
3. Alvo: **400–1.000 trajetórias** SFT (SWE-Gym: <500 já dá +14%; SWE-Dev: 1.000 filtradas > dataset maior cru).

### Fase C — SFT (1 GPU, QLoRA 4-bit sobre o QAT, como D3)

- Dados em **duas formas** (mistura de tarefas, não de formatos — 2609.17848):
  1. Trajetórias com tool-calls no schema das 5 ferramentas (formato atual do conversor, agora filtrado).
  2. **Repair agentless**: prompt = enunciado + arquivo(s) localizado(s) truncado ao essencial; completion = diff. Formato idêntico ao que o GRPO da Fase E vai consumir — fecha o mismatch do §2.2-2.
  3. Replay: 5–10% de exemplos gerais de tool-call (anti-esquecimento; §1.4).
- Hiperparâmetros de partida: LoRA **r=32, α=64** (α=2r; config do estudo controlado), dropout 0.05, `target_modules` como hoje (só `language_model`), **lr 1e-4** cosine com warmup 5% (LoRA quer ~10× full-FT; o default 1e-5 do treino atual é lr de full-FT), **2–3 épocas**, batch efetivo 32, loss **só nos tokens assistant/tool-calls**, seq 2048 com truncamento **apenas de observações** (nunca no meio de um edit).
- Critérios:
  - **Sucesso**: parse de tool-call ≥98% em held-out; patch vazio <10% no gate; **gate A/B +2 tarefas sem regressão**.
  - **Aborto**: queda >5 pts no set de replay geral (esquecimento) ou degradação do formato — voltar um checkpoint, reduzir lr pela metade antes de reduzir rank.

### Fase D — GRPO estágio 1: pivot single-turn (sem juiz, quase sem custo de CPU)

1. Extrair das trajetórias da Fase B os pares (estado, ação) → **perfilar** com o modelo base: K=8 amostras por estado, manter só estados com **variância de outcome > 0 e mean < λ** (pivots; 2603.21383).
2. Reward funcional: acerto se a ação amostrada é **equivalente** à de referência (nome da tool + match flexível de argumentos, não string exato).
3. Config: G=8, lr 5e-6, 100–200 passos, `scale_rewards=False`, β=0. É o warm start que o Nemotron usa em produção (SWE1 → SWE2).
4. Critério: reward médio > 0 e subindo em ≤50 passos (no smoke atual ele fica 0.0 — com reward funcional isso muda por construção).

### Fase E — GRPO estágio 2: repair e2e com o juiz (o custo de CPU agora é controlado)

1. Pool: sintéticas (Fase A) com snapshot **+ as 19 reais**. **Pré-screen**: pass@4 por tarefa com o modelo pós-Fase D; treinar só com tarefas de taxa 0,1–0,9 (kill dos grupos silenciosos; é o filtro SFT/RL do Nemotron-Cascade — fáceis já viraram SFT, impossíveis saem). Re-screen a cada ~30 passos.
2. Reward (ajuste do D1):
   - patch vazio → 0.0; não aplicou → 0.1; tocando `tests/` → **None + contador de hack**; regressão P2P → **0 (gate multiplicativo)**; resolvido → 1.0; senão → fração_f2p (sem subtração aditiva de regressão, que o gate já cobre).
3. Config TRL: `num_generations=8`, `max_completion_length=2048`, temperatura 1.0, lr **2e-5** (LoRA r=16–32; zona estável do 2611.27148), `epsilon_high=0.28`, β=0, `loss_type="dapo"` (default), **`mask_truncated_completions=True`**, **`scale_rewards=False`**, `optim="paged_adamw_8bit"`, checkpoint a cada 10 passos.
4. Orçamento de juiz: com pool pré-filtrado de ~60–100 tarefas mixed-outcome e cache por hash (já existe), o custo cai ~1 ordem vs o cenário de 15–40 h do D1; julgar em 2 threads como hoje.
5. Critérios de sucesso/aborto (todos instrumentados no log `[reward]` que já existe):
   - **Sucesso**: reward médio de treino sobe ≥ +0,15 absoluto em ≤100 passos; grupos silenciosos <40% (por construção do pool); patch-vazio <10%; taxa "não aplicou" <20%; contador de hack ≈ 0; gate A/B vencido (+2/+3 sem regressão).
   - **Aborto**: reward flat por 30 passos; patch-vazio **subindo**; reward subindo com apply-rate caindo (proxy de hack); entropia <0,05 (colapso) ou explosão; completions truncadas >30% (aumentar `max_completion` não é opção — reduzir tarefas difíceis do pool).
6. Anti-meta-overfit: validar sempre num holdout **sintético** nunca treinado (30 tarefas) além do gate real; o D6 (treinar nas públicas não pontua no privado) continua valendo — o que se treina é comportamento, e o holdout sintético mede isso barato.

### Ordem de execução e fallbacks

- Se a Fase E não arrancar (reward flat mesmo com pool filtrado), o fallback com melhor razão custo/benefício documentada é **FC-SWE-lite**: manter o reward por-trajetória e adicionar tentativas de recuperação condicionadas ao patch falho (§1.3) — ou simplesmente colher o ganho da Fase C (SFT), que isoladamente já é o método in-distribution mais forte no estudo controlado de tool-call.
- Não subir rank além de 32 (fronteira de colapso entre 64–128), não alocar rank por camada (uniforme ganha), não usar init PiSSA/MiLoRA (colapso espectral, já registrado no D4).

---

## Resumo — 5 achados mais importantes

1. **O pool de RL é o gargalo nº 1**: 19 tarefas geram 43–66% de grupos sem sinal (medido: smoke com reward 100% zero). Sintetizar 300–800 tarefas com SWE-smith nos 4 repos clonados (variantes procedurais custam zero) e pré-filtrar por pass@4 ∈ (0,1–0,9).
2. **"SFT de professor perdeu do base" foi diagnóstico errado, não veredito**: a literatura (Learnability Gap, BREAD, SWE-Gym <500 traj → +14%) pede rejection sampling com cap de 3/tarefa, trajetórias mínimas e mix 80/20 — nenhum aplicado nas 4–5 trajetórias originais.
3. **Reward gateado, não só parcial**: a fórmula atual dá +0,1 com regressão; o gate correto zera qualquer regressão P2P (Kimi/2610.00890), mantém degrau de formato 0.1, e precisa de veto + contador para patches que tocam `tests/` (hack dominante: 2%→33% em 164 passos no Impossible-SWE).
4. **LoRA r≤32 é seguro sob RLVR (colapso em 64–128); DoRA daria ~+8 pts mas é in serviável — compensar com r=32/α=64, lr 2e-5 (não 1e-5), `mask_truncated_completions=True`, `scale_rewards=False`, `epsilon_high≈0.28`** (TRL já suporta tudo; dois desses flags faltam no `treinar_grpo.py`).
5. **Em max_seq 2048, treinar o loop multi-turno é impossível — assumir a formulação agentless**: estágio pivot single-turn com reward funcional (sem juiz, ~4× mais barato que e2e — PivotRL/Nemotron) → GRPO e2e de repair com o juiz; prompt de treino idêntico ao prompt de reparo do serving, e SFT com LoRA (r=32) que preserva o tool-call pré-treinado melhor que full-FT.
