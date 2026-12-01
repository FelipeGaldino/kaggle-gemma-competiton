# Experimento 10 — Esteira local: submissão real × harness oficial × GLM

**O que é:** uma esteira de teste que roda a submissão de verdade (o
`agent.yaml` + prompts + skills) dentro do harness OFICIAL do Kaggle
(`swegemma`, em `experimentos/comum/harness`), com o modelo servido pela API
do GLM, e que diz — por tarefa — o que o agente acertou, onde errou e se a
culpa é do modelo, do ambiente ou da infraestrutura.

Tudo local. A única rede é a API da GLM (chave `glm` do `.env` da raiz).

**Por que existe:** os testes anteriores mediam três coisas diferentes e
contavam tudo como "falha do modelo". O experimento 09 reimplementava o
agente (outro protocolo, outras ferramentas) — provava a ideia no papel, mas
não dizia como a submissão real se sai com as ferramentas reais do harness.

## Como rodar

```bash
# painel inteiro (todas as tarefas com snapshot local — 19 hoje)
./.venv/bin/python experimentos/10_esteira_harness/src/esteira.py rodar --variante v8

# mais rápido: 3 agentes em paralelo
... rodar --variante v8 --paralelo 3

# retomar uma execução interrompida (mesma pasta)
... rodar --variante v8 --execucao experimentos/10_esteira_harness/resultados/<pasta> --paralelo 3

# fumega (2 tarefas) · A/B contra a v6 · N repetições
... rodar --variante v8 --tarefas requests_6592 rich_3469 --nome fumega
... rodar --variante v6
... rodar --variante v8 --repeticoes 3

# TREINADOR: os prompts da CÓPIA local melhoram conforme as tarefas são julgadas
... rodar --variante v8 --evoluir            # só evolui quando há falha nova
... rodar --variante v8 --evoluir --evoluir-sempre

# retomar uma execução interrompida / refazer juiz e relatório
... relatar --execucao experimentos/10_esteira_harness/resultados/<pasta>

# ler uma tarefa em texto plano (sem o HUD colorido do harness)
... tarefa --execucao <pasta> --tarefa requests_6644

# verificações sem API e sem modelo (24 testes)
./.venv/bin/python experimentos/10_esteira_harness/verificacoes/teste_esteira.py
```

`--variante` aceita uma pasta com `agent.yaml` ou um nome em
`experimentos/comum/artefatos/gate/variantes/` (`v6`, `v8`, `v3_nova`…).
O orçamento por tarefa vem do PRÓPRIO `eval_config.yaml` da variante.

## O que cada tarefa produz (`resultados/<data>_<variante>/r1/<tarefa>/`)

| arquivo | o que é |
|---|---|
| `eventos.jsonl` | trajetória evento-a-evento (cópia à prova de crash) |
| `harness/` | artefatos oficiais do swegemma: `traces/`, `patches/`, `logs/`, `test_outputs/`, `task_results.jsonl` |
| `resgate/` | o `git diff` salvo se o loop morrer por erro de API |
| `resultado.json` | veredito do harness + sondagem do ambiente (de onde importa o pacote, se os testes rodam) |
| `veredito.json` | juiz local: baseline vs patch (`comum/src/verificar_patch.py`) |
| `diagnostico.json` | desfecho × causa × flags (ver abaixo) |
| `evolucao.json` + `prompts_usados/` | com `--evoluir`: a geração de prompts que a tarefa viu, com o texto EXATO |

Na raiz da execução: `relatorio.md` (placar, tabelas, ficha por tarefa),
`resumo.jsonl`, `api.jsonl` (cada chamada à GLM), `calibracao_resumo.json`.
Com `--evoluir`: `variante/` (a cópia de trabalho), `evolucao/gen_N/` (snapshot
de cada geração de prompts) e `evolucao.jsonl` (decisões do treinador).

## Evolução durante a execução (`--evoluir`) — a esteira vira treinadora

Depois de cada tarefa julgada, o próprio modelo olha os prompts atuais + os
diagnósticos acumulados (desfecho × causa × flags) e pode reescrever os
arquivos de `prompts/` — na CÓPIA da variante que vive dentro da pasta da
execução. Como cada tarefa compila a submissão num processo novo, as tarefas
seguintes já nascem com os prompts da geração mais recente. Guardas (em
`src/evolucao.py`): só `prompts/` muda (orçamento intacto), sem citar
tarefa/repo/issue (sem overfit), teto de tamanho por arquivo e do conjunto,
troca atômica por `os.replace`, e proveniência total (cada tarefa grava
`evolucao.json` + `prompts_usados/`; cada gen é arquivada; `evolucao.jsonl`
tem a justificativa). Sem falha nova desde a última gen, o modelo nem é
chamado (`--evoluir-sempre` força o contrário).

**O que vai pro Kaggle é a ÚLTIMA geração, congelada** (`<exec>/variante/`):
no harness oficial não há estado entre tarefas (cada tarefa roda a mesma
submissão), então a evolução é um otimizador LOCAL da submissão fixa — não
algo que roda "dentro" da avaliação oficial. A variante final é copiada pra
`gate/variantes/` e submetida como qualquer outra.

**Rodar o treinador NUM SANDBOX DO KAGGLE** (antes de congelar e submeter) é
viável e é o próximo degrau de fidelidade: a esteira, o juiz, os snapshots e
as tarefas são Python puro + arquivos — cabem num bundle (o mesmo padrão do
`preparar_smoke.py` do experimento 07). Duas configurações possíveis:
CPU com internet (agente e treinador = GLM via API, igual ao local, sem
gastar GPU quota) ou L4x4 offline (agente e treinador = o modelo da própria
competição servido no notebook — mais fiel, mais engenharia: o vLLM no
notebook já quebrou antes, ver `02_lora/docs/RELATORIO_KAGGLE_TREINO.md`).
Ganho real: o painel passa a julgar em Linux, com o wheelhouse deles — o
falso "✗" de ambiente do macOS (ex.: teste de `localhost:-1`) desaparece do
placar. O relógio de 12h e a internet OFF valem para a SUBMISSÃO oficial;
um notebook de treino é sessão normal do Kaggle (com `--execucao` para
retomar entre sessões).

### Com `--evoluir-skills`: o treinador evolui skills, não só prompts

Skills são código determinístico dentro da submissão (`skills/<nome>/` com
`SKILL.md` + `scripts/*.py`), então o treinador pode fazer o que não dá pra
fazer com prompt: **validar de verdade** antes de aplicar.

- **Atualizar** scripts/docs de skills existentes (`skill_updates`) — só
  arquivos que já existem; `.py` tem que passar no `ast.parse`.
- **Criar UMA skill nova por geração** (`new_skills`): nome kebab-case,
  `SKILL.md` com frontmatter (`name` tem que casar com o diretório), ao menos
  um `scripts/*.py` stdlib-only, e um `usage` (uma frase no `system.md`
  ensinando quando chamar). O registro no `agent.yaml` é feito por ESTE
  código (o modelo nunca edita o agent.yaml).
- **Gate final**: a skill candidata é carregada pelo `load_skill_from_dir`
  do ADK — o MESMO loader do compilador oficial. Se ele recusa, a geração
  inteira é descartada com o erro; nada quebrado chega perto da próxima
  tarefa. Custos: zero API, milissegundos.

### Experimento A/B na sua máquina (congelado × treinado)

```bash
E=./.venv/bin/python experimentos/10_esteira_harness/src/esteira.py

# 1) fumega dirigido: as 3 tarefas que o v8 falhou, 3 repetições. O treinador
#    evolui a cada falha nova; cada repetição herda as gerações anteriores.
$E rodar --variante v8 --evoluir --evoluir-skills \
    --tarefas fastapi_5077 requests_6757 rich_3469 --repeticoes 3 --nome fumega-treino

# 2) painel completo, dois braços:
$E rodar --variante v8 --nome congelado                        # controle (v8 parado)
$E rodar --variante v8 --evoluir --evoluir-skills --nome treino # tratamento

# 3) comparação lado a lado (placar, tarefa a tarefa, gens do braço treinado)
$E comparar --a resultados/<data>_v8_congelado --b resultados/<data>_v8_treino
```

Como ler: `comparar` mostra o placar do juiz nos julgáveis, a tabela tarefa a
tarefa (com a geração que rodou cada tarefa do braço treinado) e o histórico
de gerações. No braço treinado, `relatorio.md` tem a coluna `gen`,
`evolucao.jsonl` tem cada decisão do treinador (justificativa, arquivos,
skills novas) e `variante/` é a submissão final congelada da última geração.
O controle pode ser a run de 28/11 (`20261128_175717_v8`, mesmo juiz/modelo)
pra economizar um painel — mas um congelado fresco no mesmo dia isola a
variação da API. Custo do treinador: ~1 chamada pequena por falha nova.
Ressalva honesta: 19 tarefas × 1 amostra é sinal, não prova — diferenças de
+2/18 pedem `--repeticoes` ou o painel do Kaggle pra confirmar.

## Os três eixos do diagnóstico

Misturar os três foi o que confundiu as análises anteriores.

| eixo | pergunta | valores |
|---|---|---|
| **desfecho** | o que o juiz diz do PATCH? | `resolvida` · `parcial` · `logica_errada` · `regressao` · `arquivo_errado` · `patch_vazio` · `patch_nao_aplicou` · `injulgavel` |
| **causa** | por que o agente PAROU? | `submit` · `orcamento_chamadas` · `orcamento_tempo` · `erro_api` · `crash` · `sem_submit` · `fallback_diff` |
| **flags** | como ele se COMPORTOU? | `verificou_apos_editar` · `gate_violado` · `read_file_com_string` · `ambiente_testes_quebrados` · … |

Regra de ouro: **falha de ambiente nunca vira `logica_errada`.**

## As sete garantias da esteira (cada uma é um erro que já custou uma rodada)

1. **Pré-voo da API.** Uma chamada real com o mesmo `max_tokens` da submissão
   antes de qualquer tarefa. Em 28/11 descobriu em 4 s que o OpenRouter estava
   sem crédito (HTTP 402) e a chave do AI Studio inválida (401); o gate das
   16:01 levou ~15 min e perdeu 7 tarefas para chegar à mesma conclusão.
2. **Calibração do juiz.** O patch OFICIAL (gold) precisa ser aprovado pelo juiz
   na tarefa; senão ela é `injulgavel` e não conta contra o modelo. Em 28/11:
   as 2 tarefas fastapi do painel são injulgáveis (o juiz local não roda os
   testes do fastapi) — todos os "✗" em fastapi dos painéis v6/09/09b eram
   ambiente. O cache invalida sozinho quando `verificar_patch.py` muda.
3. **Sandbox fiel.** No Kaggle o container faz `pip install -e /workspace`; no
   `--sandbox subprocess` isso é um no-op, e nos repos com layout `src/`
   (requests, httpx) o `import` caía na cópia ESTÁTICA do `.venv` do projeto
   (requests 2.34.2). O agente "verificava" um código que não editou e a fase 2
   do harness julgava o pacote do PyPI. Um `.pth` no venv do sandbox põe
   `<workspace>/src` na frente do `sys.path`.
4. **Resgate do patch.** Erro de API no meio da tarefa → o harness pula o diff
   de fallback e apaga o sandbox (requests_7505, 28/11 15:05: 21 chamadas
   perdidas). O sandbox da esteira salva o diff antes de apagar.
5. **Processo por tarefa.** Um crash não derruba o painel; `rodar` retoma de
   onde parou; o relatório parcial é reescrito após cada tarefa.
6. **Proxy em porta livre + disjuntor.** O proxy antigo usava porta fixa (8143)
   e dois gates abertos se disputaram (uma tarefa falhou com erro de crédito
   do OUTRO gate). Aqui a porta é efêmera e após 3 erros graves (401/402/403)
   a execução para em vez de queimar tarefas.
7. **Dois vereditos, com explicação.** O juiz local (baseline vs patch) e o
   exit-code do harness. Quando divergem, o relatório diz por quê — de usual
   é teste que já falhava no ambiente (ex.: `localhost:-1` do macOS).
8. **Ambiente de testes por tarefa** (`src/ambientes.py`). A calibração mostra
   que um venv por REPO com `--no-deps` não basta: o fastapi 10/2025 precisa de
   `dirty-equals` + starlette da época (senão nem `FastAPI()` instancia) e o
   rich 07/2023 precisa de `markdown-it-py`. Onde o gold reprova, a esteira
   monta um **overlay** com as dependências do snapshot (`requirements-tests.txt`
   ou extras do `pyproject.toml`; sem receita, descobre pelos ImportError da
   coleta), **rebaixadas para a data da tarefa no PyPI** (o equivalente caseiro
   do wheelhouse fixado do Kaggle) e recalibra. Rede só no setup, uma vez por
   tarefa (~30 s); resultado: fastapi e rich passaram de "injulgáveis" para
   julgáveis. O `rich_3772` segue injulgável: o baseline do juiz PENDURA (é o
   bug da tarefa) e `resolved` com baseline vazio vira guarda, não veredito.
9. **Paralelo com isolamento certo.** `--paralelo N` roda N agentes ao mesmo
   tempo (sandboxes e venvs independentes) e julga com lock POR REPOSITÓRIO
   (o venv do juiz é compartilhado por repo — dois `pip install -e`
   concorrentes no mesmo venv se destruiriam). `--execucao <pasta>` retoma
   uma execução interrompida exatamente onde parou.

## Arquivos

- `src/sandbox_fiel.py` — `SandboxFiel` (import fiel + resgate), sonda de
  ambiente, `AvaliadorEsteira` (o `Evaluator` oficial com ganchos nas bordas;
  nenhuma linha do harness é alterada).
- `src/ambientes.py` — ambiente de testes por tarefa (overlay de dependências
  da época do snapshot) e descoberta de dependências por ImportError.
- `src/api.py` — proxy local em porta efêmera, log por chamada, disjuntor, pré-voo.
- `src/worker_tarefa.py` — UMA tarefa no harness oficial, em processo isolado.
- `src/esteira.py` — orquestrador (pré-voo → calibração → agente → juiz → diagnóstico).
- `src/diagnostico.py` — lê a trajetória e classifica; funciona também nos
  traces antigos do gate (ATIF), para re-analisar rodadas passadas.
- `src/evolucao.py` — o treinador (`--evoluir` / `--evoluir-skills`): reescreve
  prompts e skills da cópia local após cada tarefa julgada (scripts validados
  por `ast` + carregador do ADK; registro de skill nova no `agent.yaml` só por
  este código), com guardas de escopo/tamanho/proveniência.
- `verificacoes/teste_esteira.py` — 24 verificações sem API e sem modelo.
- `docs/Anotacoes.md` — o caderno: por tarefa, o que o modelo errou e acertou.

## Resultados (28/11, run `20261128_175717_v8`)

- **v8 + GLM: 15/18 julgáveis** (rich_3772 injulgável: o baseline do juiz
  pendura). Desfechos: 15 resolvidas · 1 `logica_errada` (fastapi_5077:
  desembrulho de 1 nível vs cadeia inteira do `inspect.unwrap`) · 1
  `arquivo_errado` (requests_6757: editou o CI, 3ª vez na mesma tarefa) · 1
  `patch_vazio` (rich_3469: 28 chamadas, todas de leitura).
- **Gate de verificação virou hábito:** 18/18 verificaram após a última
  edição; 15/17 resolvidas entre as que editaram e verificaram (88%).
- **v6 no mesmo juiz (patches de 24/11 re-julgados): 14/18** — detalhe e
  ressalvas em `docs/Anotacoes.md`.
- API: 281 chamadas, 0 erros, ~4,1 M tokens de entrada.
- Anotações tarefa a tarefa (lidas dos traces): `docs/Anotacoes.md`.
