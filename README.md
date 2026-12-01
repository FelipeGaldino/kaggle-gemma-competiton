# kaggle-gemma-competiton

Solução da competição **Google - The Gemma 4 Developer Agent** (Kaggle).
Post-treinar e configurar o Gemma 4 para atuar como agente autônomo que corrige
bugs reais em repositórios Python (estilo SWE-Bench). **Entrega final: 02/12/2026.**

> O repositório está organizado **por experimentos**: cada linha de trabalho tem
> uma pasta com TUDO dentro (código, docs, submissões, placar). A raiz não tem
> nada além do mapa.

---

## O mapa

```
experimentos/
├── 01_submissao_adk/   linha ADK do Kaggle: v1 (0.12) e v3 (0.15) enviadas + scripts
├── 02_lora/            treino do LoRA: datasets SFT, Kaggle e RunPod
├── 03_opencode/        OpenCode melhorado: fork + loops de geração de trajetórias
├── 04_nova_solucao/    linha NOVA: design novo + swe-kit + repos estudados
├── 05_adapter_oficial/ adapters oficiais da Google: baseline (0.20) + v3 por cima
├── 06_v6/              v6 = evolução consolidada (skill robust-edit + fixes do fórum)
├── 07_rlvr/            evolução do LoRA: GRPO com recompensa = juiz (paper ICML 2026)
├── 09_test_driven/     prova de conceito test-driven SEM o harness (GLM + juiz)
├── 10_esteira_harness/ esteira local: submissão REAL × harness OFICIAL × GLM
└── comum/              o que serve a TODOS: juiz, gate, avaliador, dados e caches
```

| Experimento | O que é | Placar/estado |
|---|---|---|
| **01_submissao_adk** | Agente ADK declarativo enviado ao Kaggle | v1 = **0.12** · v3 = **PENDING** (ref 58736875, enviada 23/11) |
| **02_lora** | LoRA sobre as trajetórias resolvidas (só entra na submissão se vencer o A/B) | pipeline pronto; treino em andamento |
| **03_opencode** | Fork do OpenCode que gera as trajetórias (professor fora da submissão) | funcionando (loops + guard + edição flexível) |
| **04_nova_solucao** | Reconstrução do agente com lições de aider/trae/pr-agent/superpowers | design v0.1 aprovado |
| **05_adapter_oficial** | Subir do piso: adapters oficiais da Google (baseline 0.20) + v3 por cima | zips prontos; A/B decisivo no Kaggle |
| **06_v6** | Evolução consolidada: adapters + skill robust-edit + fix backtick + node-id graph + edição cedo | zip validado no compilador; enviar ~26-28/11 |
| **07_rlvr** | Evolução do LoRA: GRPO com reward = juiz + DoRA (paper ICML 2026 de PEFT sob RLVR) | paper + 4 repos clonados; plano F0-F5 pronto |
| **09_test_driven** | Prova de conceito do loop test-driven sem o harness (GLM + juiz do repo) | painel 09b: 10/19 com o juiz corrigido |
| **10_esteira_harness** | Esteira local: submissão REAL no harness OFICIAL, modelo via API GLM, com calibração do juiz, sandbox fiel e diagnóstico por tarefa | rodando (28/11) |
| **comum** | Juiz `verificar_patch.py`, gate A/B, avaliador local, `dados/`, `artefatos/`, `harness/` | — |

## Regras de convivência

1. **A linha velha (01–03) está congelada** como base de comparação — só recebe
   atualização de placar do Kaggle.
2. **A linha nova (04) experimenta dentro da própria pasta**; o que provar valor
   sobe para o resto do repo por decisão explícita.
3. **O juiz é único** (`experimentos/comum/src/verificar_patch.py`) para as duas
   linhas — veredito robusto baseline vs patch, sem falsos positivos de ambiente.
4. **A/B decisivo do 05 é o Kaggle** (o adapter só existe no vLLM de lá). Ordem
   real (24/11, limite de 2/dia): `v3_adapter` enviada primeiro (meta >0.20),
   `baseline_oficial` no slot seguinte (piso ~0.20); a diferença é o que o nosso
   prompt vale por cima do LoRA oficial.

## Comandos do dia a dia

```bash
# veredito confiável de um patch (o juiz)
./.venv/bin/python experimentos/comum/src/verificar_patch.py <snapshot.tgz> --patch caminho/do.patch

# validar/empacotar a submissão ADK com o compilador oficial
./.venv/bin/python experimentos/01_submissao_adk/scripts/validar_submissao.py
./.venv/bin/python experimentos/01_submissao_adk/scripts/montar_submissao.py

# portão A/B entre duas variantes (quem vira campeã)
./.venv/bin/python experimentos/comum/avaliacao/gate.py <variante_A> <variante_B> --campeao <variante_A>

# gerar trajetórias com o OpenCode melhorado
./.venv/bin/python experimentos/03_opencode/scripts/loop_paralelo.py --agentes 3 --minutos 15
```

## Caminhos rápidos

- Detalhes de cada experimento: o `README.md` dentro de cada pasta.
- Onde o harness ADK falha (G1–G8): `experimentos/comum/docs/GARGALOS_HARNESS.md`.
- Relatórios técnicos: `experimentos/01_submissao_adk/docs/`,
  `experimentos/02_lora/docs/`, `experimentos/comum/docs/`.
- Configuração central de caminhos: `config.py` (a raiz é `KAGGLE_GEMMA_HOME`
  se definida no ambiente, senão a pasta deste arquivo).
