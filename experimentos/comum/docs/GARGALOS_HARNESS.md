# Gargalos do Harness — onde o nosso agente ainda falha

> **Como usar este arquivo:** sempre que um trace/placar mostrar um modo de falha novo
> (ou um gargalo resolvido), atualize a entrada correspondente aqui e no
> `GARGALOS_HARNESS.json` (mesma pasta, versão estruturada). Cada gargalo tem:
> evidência (de qual trace/placar veio), o que o harness já faz, e o próximo passo.

**Atualizado:** 24/11/2026 · **v1 no Kaggle:** 0.12 · **v3 no Kaggle:** **0.15** (ref 58736875)

> **Conclusão da comparação v1→v3 (24/11):** o baseline OFICIAL da competição
> (sample submission com os adapters LoRA `main_lora`/`tool_lora` da Google,
> budget de 10 chamadas/1 min) pontua **0.20** — 542 times estão exatamente nele;
> topo em 0.24. Nossa v3 (0.15) e v1 (0.12) rodam **sem adapter** e estão ABAIXO
> do piso da competição. A prioridade deixou de ser só prompt: **recolocar o
> adapter oficial** e re-testar os ganhos de prompt por cima dele.

## Status do alinhamento (22/11/2026)

| Gargalo | Ação aplicada | Commit |
|---|---|---|
| G6 | `verificar_patch.py` re-instala o repo após o patch (falso negativo eliminado) + `diagnosticar_harness.py` correto | bc01317 |
| G2 | Prompt: proibido desistir por orçamento; submit cedo com diff parcial; anti-heredoc no Code Mode; `git status --porcelain` antes de submit | c9f1dcd |
| G5 | Receita docs_src FastAPI no prompt principal (fase 1) e no analyzer (grafo → docs_src → exemplo vizinho) | c9f1dcd, d5308f4 |
| G7 | Perfis prontos: `runpod/vllm_opencode.sh` (hermes) e `runpod/vllm_adk.sh` (gemma4+reasoning, suporta LoRA) | c9f1dcd |
| G3 | Prompt anti-repetição (v3) + regra anti-heredoc; **v0.3 do swe-kit: bloqueio na 3a chamada identica** | c9f1dcd (parcial) |
| G1 | Mitigado no fork OpenCode; ADK depende de LoRA (fora do escopo atual) | — |
| G4 | **swe-kit v0.2: budget duro 30 chamadas com avisos 8/3/0 + bloqueio de exploracao**; calibrar com trace da v3 no Kaggle | dbf9ef4 |

---

## Resumo em uma tabela

| ID | Gargalo | Severidade | Estado atual |
|---|---|---|---|
| G1 | Edição falha por indentação/âncora (`edit_file`) | 🔴 alta | mitigado no OpenCode (fork); ADK depende do modelo+LoRA |
| G2 | Patch vazio / termina sem editar | 🔴 alta | prompt v3 proíbe; **no Kaggle não há loop de reparo** (lacuna) |
| G3 | Para/pergunta/repete chamadas; heredoc dentro do Code Mode | 🟡 média | prompt proíbe perguntas; sintaxe JS inválida ainda não tratada |
| G4 | Orçamento curto: edita tarde, tempo acaba | 🟡 média | v3 = 30 chamadas/7 min (igual campeão 0.20 menos 1 min) |
| G5 | Tarefas de `docs_src` (FastAPI) não reconhecidas | 🟡 média | 1 linha no prompt; **sem receita dedicada** — fastapi = 67/129 tarefas |
| G6 | Verifier local ruidoso (symlink, deps, exit code) | 🔴 **CORRIGIDO 22/11** | re-install pós-patch obrigatório; placar anterior não era confiável |
| G7 | Parsers vLLM divergem (OpenCode `hermes` vs ADK `gemma4`) | 🔴 alta | documentado; faltam perfis prontos de vLLM no runpod/ |
| G8 | LoRA desalinhado (schema antigo; treino estoura VRAM) | 🟡 média | conversores/treino já alinhados; treino ainda não re-executado |

---

## Detalhamento

### G1 — Edição falha por indentação/âncora errada 🔴
- **Evidência:** `requests_7205` (OpenCode 20/11): ideia certa `any(_netrc)`, indentação errada → patch não pontua. `PLACAR_HARNESS.md` chama de "killer nº 1". Traces ADK: `FileReadError` com `start_line` string.
- **Harness atual:** fork do OpenCode com 4º nível de casamento indent-flex (`patches/opencode_swe.patch`); prompt v3 manda copiar âncora curta do `sed -n`. No ADK do Kaggle isso depende do modelo/LoRA.
- **Próximo passo:** medir taxa de edição bem-sucedida v3 vs v1 nos traces; dataset de edições (`src/preparar_dataset_lora.py`) para o LoRA.
- **Tarefas típicas:** `requests_7205`, `rich_3064`, `fastapi_5077`.

### G2 — Patch vazio 🔴
- **Evidência:** gate 20/11: v2 9/13 vazios, v3 5–6/13; runpod 21/11: patches 0 B.
- **Harness atual:** prompt v3 proíbe patch vazio; loop local (`executar_com_loop`) re-invoca a sessão. **O Kaggle não tem loop — o scorer roda 1x.**
- **Próximo passo:** mecânica dentro da submissão: após editar, checar `get_status` (`patch_size > 0`); se 0 e houver chamadas, refazer a edição mínima (já está no prompt, falta **validar com trace** se o modelo obedece).
- **Tarefas típicas:** a maioria das 13 do gate.

### G3 — Trava/pergunta/repete; heredoc no Code Mode 🟡
- **Evidência:** `analisar_traces.py` v1: perguntas ao usuário, chamadas repetidas. 22/11: OpenCode tentou colar heredoc bash dentro do `tools.shell` (Code Mode) → `SyntaxError` → travou.
- **Próximo passo:** regra no prompt ("nunca cole bash multi-linha dentro de code mode; use um comando por chamada") + filtro no conversor SFT para não ensinar esse padrão.

### G4 — Orçamento curto 🟡
- **Evidência:** v1 editou na 22ª chamada com budget 20; campeão 0.20 usa 30/8 min; nós 30/7 min (teto de 12 h na competição).
- **Próximo passo:** ler o trace/keyboard da v3 no Kaggle; se muitos timeouts, testar 25 chamadas/6 min via `gate.py` antes da próxima submissão.

### G5 — `docs_src` (FastAPI) 🟡
- **Evidência:** `fastapi_12942` e `fastapi_5077`: 0/3 variantes no gate. FastAPI = 67/129 tarefas públicas (a maioria modificando exemplos em `docs_src/`).
- **Próximo passo:** skill/fluxo "receita FastAPI": localizar exemplo vizinho, copiar padrão, registrar rota/símbolo, `compileall`. Prioridade alta — é o maior bloco de tarefas ocultas.

### G6 — Verifier local 🟢 → 🔴 **CORRIGIDO em 22/11/2026 (era o pior bug do nosso harness de teste)**
- **Evidência:** `requests_7505` 22/11: patch do agente aplicado e correto em espírito, mas o veredito dava `fail_to_pass: []`. Causa raiz: o venv reutilizado por repo (`/tmp/swe_verificacao_venvs`) instalava o repo **uma única vez**; o `pip install -e` antigo apontava para **cópia estática** no site-packages. O pytest do "depois" rodava contra o **código antigo** → patch nunca exercitado → falso negativo sistemático (e placares anteriores não-confiáveis).
- **Correção aplicada:** `verificar_patch.py` agora **re-instala o repo (`pip install --force-reinstall --no-deps -e`) sempre após aplicar o patch do agente**, e `diagnosticar_harness.py` lê o tamanho do patch de `task_results.jsonl` (fonte correta do fluxo `avaliacao/`).
- **Impacto da correção (re-placar):** `httpx_3672` False→**SIM**, `requests_7205` False→**SIM**; `requests_7328` True→**NAO** (era falso positivo). Gate v3_nova confirmado: **3/13**. A partir de agora os números são confiáveis.
- **Próximo passo:** rodar o piloto completo (19 snapshots) no vLLM real com parser gemma4 para placar definitivo.

### G7 — Parsers vLLM 🔴
- **Evidência:** `RELATORIO_RUNPOD_SERVING.md` §10: hermes = 0 chamadas no ADK; gemma4 = malformado com LoRA antigo. Alinhamento atual: OpenCode → `hermes`; ADK → `--reasoning-parser gemma4 --tool-call-parser gemma4`.
- **Próximo passo:** dois perfis prontos em `runpod/` (ex.: `vllm_opencode.sh`, `vllm_adk.sh`) + comando de troca.

### G8 — LoRA 🟡
- **Evidência:** adapter 25ex treinado com `read_file` (schema antigo) não pode ir; kernel Kaggle 5× ERROR (OOM vLLM/T4).
- **Próximo passo:** gerar SFT com trajetórias do loop v3 → treinar QLoRA no `q4_0-unquantized` (Kaggle L4x4, `max_seq 2048`) → A/B `gate.py` antes de subir.

---

## Piloto comparativo planejado ( configs A/B/C )

Ver `GARGALOS_HARNESS.json → proximo_piloto`:
- **A)** OpenCode melhorado + Gemma 12B local (Ollama) — grátis
- **B)** OpenCode melhorado + GLM/OpenRouter 31B
- **C)** ADK oficial (`avaliar_local.py`) + Gemma 12B local

Tarefas: `requests_6592` (fácil), `requests_7205` (média), `httpx_3672` (difícil).
Placar por `src/verificar_patch.py`; resultado entra em `relatorios/PLACAR_COMPARATIVO.md`.

---

## Laudo 28/11 (tarde) — o que a esteira do experimento 10 achou no INFRA

A esteira (`experimentos/10_esteira_harness/`) roda a submissão REAL no harness
OFICIAL com a GLM e trava cada modo de falha destes 6 gargalos novos. Todos
foram REPRODUZIDOS e MEDIDOS em 28/11 (traces reais, sem palpite):

| ID | Gargalo | Evidência medida | Correção |
|---|---|---|---|
| **G12** | **Sandbox local importa o pacote ERRADO** — no `--sandbox subprocess` o `pip install -e` é no-op; nos repos com layout `src/` o `import requests` caía na cópia ESTÁTICA do `.venv` (requests 2.34.2). O agente "verificava" código que não editou e a fase 2 do harness julgava o PyPI | probe 28/11: `requests.__file__` → `.venv/.../requests/__init__.py`; nos traces do gate 15:05, o pytest do agente reprova 4 testes de `test__parse_content_type_header` que não são da tarefa (mistura lib nova + teste velha) | `.pth` no venv do sandbox põe `<workspace>/src` na frente do `sys.path` (`sandbox_fiel.py`); sonda registra `import_fiel` por tarefa |
| **G13** | **`read_file` rejeita número em string** — o modelo manda `start_line: "125"` → `max("125", 1)` → `FileReadError` ('>' not supported…). O guia do harness PROMETE coerção automática; o swegemma 0.2.7 não coer | gate 15:05: 13 chamadas `read_file` com linhas, **13 erros**; rodada da esteira 18:06: idem | prompt: "start_line/end_line como inteiros JSON"; o agente se recupera com `sed -n` (1 chamada desperdiçada por ocorrência) |
| **G14** | **Prompt manda `/tmp/repro.py`, `write_file` recusa** — `FileWriteError: Path traversal` fora do workspace | gate 15:05: requests_7328 e requests_7505 | prompt: repro só via `run_command` (`python3 -c` ou heredoc em /tmp) |
| **G15** | **Infra de API apaga o patch** — erro litellm no meio da sessão → o harness pula o diff de fallback e DESTRÓI o sandbox no `finally`; proxy em porta FIXA colide entre execuções (8143); sem pré-voo, crédito/401 só aparece queimando tarefas (gate 16:01: 7 tarefas perdidas em erro de crédito do OpenRouter; requests_7505 15:05: 21 chamadas perdidas por conexão + porta disputada) | logs do gate 28/11 | esteira: pré-voo real (mesmo `max_tokens`), porta efêmera por execução, disjuntor (401/402/403 ×3 → para), resgate do `git diff` antes de apagar o sandbox |
| **G16** | **Juiz local injulgável por repositório** — venv por repo com `--no-deps` não instala as dependências de TESTE nem fixa as de runtime: fastapi 10/2025 (`Router.__init__() got an unexpected keyword argument 'on_startup'` + sem `dirty_equals`) e rich 07/2023 (sem `markdown-it-py`) → **o gold reprova** → todo "✗" em fastapi/rich dos painéis anteriores era AMBIENTE | calibração 28/11: fastapi_12942/5077 e rich_3064/3469 com gold reprovando; com overlay → gold aprova | `ambientes.py`: overlay por tarefa com dependências REBAIXADAS à data do snapshot (caseiro do wheelhouse do Kaggle) |
| **G17** | **Baseline do juiz pode PENDURAR** — rich_3772: o bug da tarefa trava o pytest do baseline → 900 s de timeout → f2p contra baseline vazio = falso positivo (`resolved: True` com 22 "f2p") | calibração 28/11: 907 s, `baseline_total: 0` | guarda: `resolved` com baseline vazio **não é veredito** → tarefa `injulgável` |

Correções de PLACAR que isso implica (patches salvos, sem rodar agente de novo):

- fastapi_12942, fastapi_5077, rich_3064, rich_3469: precisam de RE-JULGAMENTO
  com overlay (fastapi e rich_3469: nem tinham como ser aprovados antes).
- rich_3772 "✓ (22 f2p)" do re-julgamento honesto de 28/11 manhã era o falso
  positivo do G17 → volta para injulgável.

Novas provas do valor da verificação: no painel 09 e no gate, "verificar após
editar" continua o preditor mais forte de resolução; na esteira isso agora é
medido com `flags: verificou_apos_editar` contra `desfecho` por tarefa.

---

## Laudo 28/11 — taxonomia das falhas do painel v6 (gate 20261124_221806, 9/19)

Análise patch-do-agente vs patch-oficial (gold) das 10 falhas do painel:

| Modo de falha | Tarefas | Frequência |
|---|---|---|
| **G9 — Lógica errada no arquivo certo** (edição plausível, mas diferente do comportamento exigido pelos testes ocultos) | requests_7433, requests_7502, requests_7505, rich_3469, rich_3772, fastapi_5077, requests_7328 (variante quase certa do fluxo, ordem de linhas diferente) | **7/10** |
| **G10 — Escopo errado** (editou CI/tox.ini em vez do código-fonte) | requests_6757 | 1/10 |
| **G11 — Falso negativo do juiz LOCAL** (patch BYTE-IDÊNTICO ao gold reprovado por teste pass-to-pass quebrar por diferença de ambiente — werkzeug/urllib do Mac; no Kaggle, com wheels fixados, não falharia) | requests_6589 | 1/10 |
| Quase-acerto (67% das linhas do gold, faltou detalhe) | fastapi_12942 | (dentro de G9) |

**Localização NÃO é o gargalo**: 9/10 falhas acertaram o arquivo exato do gold.
O gargalo é **decidir a lógica certa** (capacidade do modelo) — por isso o loop
test-driven (rodar testes existentes/repro no sandbox e iterar) é a alavanca
prioritária: transforma G9 de "1 chute às cegas" em "N tentativas com feedback".

Notas complementares: gold patches grandes (rich_3772: 24 linhas; multi-file)
tivemos baixa cobertura; fastapi docs_src = 67/129 tarefas públicas e as 2 do
painel falharam (1 quase-acerto) — bloco prioritário para receita dedicada.
Painel honesto do v6: **10/19** se excluído o falso negativo do juiz (G11).
