# Experimento 09 — Agente test-driven isolado (a solução SEM o harness ADK)

**O que é:** o ciclo completo `problema → ler → editar → RODAR teste → ler o
erro real → corrigir → PRONTO → juiz`, isolado num único arquivo Python que
roda no Mac com o GLM via API. É a prova de conceito do gargalo G9 (lógica
errada no arquivo certo — 7/10 das falhas do painel do v6) e do plano
test-driven para o Kaggle.

**Resultado dos primeiros testes (28/11, modelo glm-5.3-flash):**

| Tarefa | Agente cego (painel v6) | Agente test-driven (este) | Voltas | Custo | Tempo |
|---|---|---|---|---|---|
| requests_6592 (fácil) | ✓ | **✓ RESOLVIDA** | 8 | US$0,0027 | 42 s |
| requests_7433 (falha G9) | ✗ (patch com 0% do gold) | **✓ RESOLVIDA** | 6 | US$0,0011 | 103 s |

## Arquivos

- `src/agente_test_driven.py` — tudo: protocolo LER/RODAR/EDITAR/PRONTO,
  casamento SEARCH/REPLACE flexível (estilo aider), patch filtrado, juiz final.
- `verificacoes/teste_protocolo.py` — 12 testes do protocolo sem API/custo.
  Rodar: `./.venv/bin/python experimentos/09_test_driven/verificacoes/teste_protocolo.py`
- `execucoes/<data>_<tarefa>/` — log_voltas.jsonl (o "raio-X" de cada volta),
  patch_final.patch, veredito.json e o workspace do juiz.

## Como rodar

```bash
./.venv/bin/python experimentos/09_test_driven/src/agente_test_driven.py \
    --tarefa requests_6592 --max-voltas 8
```

Chave: variável `glm` no `.env` da raiz. Outro endpoint: `--modelo`/`--base-url`.

## O que o loop tem de diferente (a tese)

O agente cego chuta a edição e entrega. Este agente é OBRIGADO pelo protocolo
a verificar antes de entregar: roda pytest (ou um repro `python -c`) no
workspace, lê o erro REAL e itera. É a mesma mecânica que o sandbox do Kaggle
permite (`run_command`), embutida num loop simples sem ADK.

## TRÊS bugs encontrados e corrigidos hoje (28/11) — valeram o teste

1. **Patch contaminado por ruído do ambiente (macOS).** A extração do snapshot
   altera symlinks de teste (`tests/certs/mtls/*/ca`), o `git diff HEAD` sai
   com essa sujeira e o `git apply` recusa o patch INTEIRO — mesmo com o fix
   correto dentro. **Fix:** patch filtrado só pelos arquivos que o agente
   editou (`patch_do_workspace(ws, editados)`).
2. **Venv do juiz sem pytest-httpbin → tarefas INJULGÁVEIS.** venv criado com
   `system_site_packages` herda os site-packages do python BASE (uv), NÃO os
   do .venv do projeto. Sem o plugin, o conftest do requests cria dependência
   recursiva na fixture `httpbin` → ~200 testes morrem no setup → o teste
   oculto NUNCA passa → f2p vazio. Prova: **o patch oficial da Google dava
   `resolved: False` nessa mesma tarefa.** Fix: `_garantir_deps_teste()` no
   juiz (`verificar_patch.py`), idempotente, inclusive para venvs reutilizados.
3. **Baseline do juiz importava o código de OUTRA execução (até corrigido!).**
   `pip install -e` de mesma versão diz "already satisfied" e NÃO re-aponta o
   caminho. O workspace do agente (com fix) era instalado antes; o baseline do
   juiz importava esse código → o teste oculto "passava com bug" → f2p vazio.
   Fix: o baseline também é sempre instalado com `--force-reinstall`.

**Implicação histórica:** os painéis/gates de 20–24/11 rodaram com esses bugs
(same-repo tasks compartilham venv). Os 9/19 do v6 podem ser tanto mais quanto
menos que o real. Placar honesto novo exige re-painel com o juiz corrigido.

## Conexão com a submissão Kaggle

O loop destas provas conceituais vira, no ADK, disciplina de prompt/fases:
editar cedo → `run_command` pytest/repro → ler saída → iterar → só então
`submit_patch`. Os orçamentos default do scorer são SEM LIMITE — o relógio
global de 12h (~6 min/tarefa em média) é o teto real; a política de triagem
(quantas voltas por tarefa) é o próximo A/B.
