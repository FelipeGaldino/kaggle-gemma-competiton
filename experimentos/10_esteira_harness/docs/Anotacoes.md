# Anotações da rodada — o que o modelo acerta e onde ainda erra

Run: `resultados/20261128_175717_v8` · variante **v8** · modelo **glm-5.3-flash**
(via API Z.ai) · 19 tarefas do painel, 3 agentes em paralelo · sandbox fiel
(import do workspace) + overlay de dependências nas tarefas fastapi/rich.

Cada anotação foi escrita LENDO a linha do tempo do trace da execução
(`esteira.py tarefa --execucao <pasta> --tarefa <id>`), não só o placar.

## Placar

| fonte | placar |
|---|---|
| **Juiz local (baseline vs patch) — o que vale** | **15/18 julgáveis** |
| Exit-code do harness (fase 2) | 13/19 (4 divergências explicadas abaixo) |
| Comparação: v6 no gate 24/11 (juiz doente) | 9/19 |
| Comparação: v6 re-julgado juiz honesto (28/11 manhã, sem overlay) | 14/19 — mas fastapi/rich eram injulgáveis e rich_3772 era falso positivo |

**Injulgável:** rich_3772 (o baseline do juiz pendura — é o bug da tarefa;
`resolved` com baseline vazio não é veredito; o agente produziu patch de
2.268 B e o comportamento foi normal).

**Divergências harness × juiz (as 4):** requests_6589/6592/6629 o harness
reprova porque `tests/test_requests.py` tem a falha `localhost:-1` (werkzeug do
macOS) que JÁ existia no baseline — a sonda do ambiente captura isso e o juiz
compara baseline vs patch, então aprovam. rich_3772 = injulgável.

## Os 3 desfechos ruins (julgáveis) — lidos um a um

### 1. requests_6757 — `arquivo_errado` (recaída do G10, 3ª vez na MESMA tarefa)

- **Gold:** `src/requests/compat.py` + `src/requests/utils.py` (detectar
  urllib3 1.x/2.x e condicionar `super_len`). Os testes ocultos exercitam
  **321 testes** da biblioteca.
- **O modelo fez:** editou `.github/workflows/run-tests.yml` (adicionou eixo
  `urllib3-version` na matriz do CI) — 13 chamadas, editou na 10ª (139 s),
  verificou o YAML com `python3 -c` + `yaml.safe_load` e rodou
  `tests/test_help.py` (3 passed) como "gate", e submeteu confiante.
- **Por que errou:** o enunciado fala de cobertura de CI para urllib3 1.26 e o
  modelo seguiu o texto ao pé da letra. A regra do system prompt ("se o issue
  parece de CI/config, os testes ocultos exercitam código da BIBLIOTECA")
  existe mas não foi aplicada. O "gate" de verificação passou com um teste que
  NÃO exercita o arquivo alterado — o gate atual aceita qualquer pytest verde.
- **Ação:** (a) regra mais forte no prompt com EXEMPLO do requests_6757;
  (b) gate por conteúdo: o teste rodado precisa citar (arquivo, função ou
  mensagem) algo do diff; (c) no 6757 especificamente, o mapa de símbolos já
  mostrava `check_compatibility(urllib3_version…)` em `src/requests/__init__.py`
  — pista ignorada porque o modelo foi para `.github/`.

### 2. rich_3469 — `patch_vazio` (exploração sem convergência; já foi igual no painel 09)

- **Gold:** 1 linha em `rich/markdown.py` (`if new_line and node_type != "inline"`).
- **O modelo fez:** 28 de 30 chamadas, TODAS de leitura: minerou CHANGELOG,
  `git grep` por "superfluous/space", leu `rule.py`, `logging.py`, `panel.py`,
  `cells.py`, `_log_render.py`, `text.py` — passou perto (`markdown.py:397`
  apareceu numa resposta) e nunca editou. Ainda perdeu a 28ª chamada com o
  `read_file` de string (G13).
- **Por que errou:** o enunciado é curto e não cita símbolo; sem um plano
  "onde POSSIVELMENTE é, edite a hipótese mais provável e RODE o teste para
  falsificar", o agente entra em loop de exploração. O orçamento não força
  edição (30 chamadas, ele usou 28 lendo).
- **Ação:** regra de orçamento duro no prompt: "se nas chamadas 12-15 você não
  localizou o alvo, escolha o melhor candidato e edite" + no skill repo-index,
  busca por TRECHO do comportamento (ex.: `test_markdown.py` é o teste que
  falha — rodar o teste alvo e LER o assertion diz exatamente onde é).

### 3. fastapi_5077 — `logica_errada` (diagnóstico exato, confirmado em 2 sessões)

- **Gold:** `inspect.unwrap(call)` para obter `globalns` em DUAS funções:
  `get_typed_signature` E `get_typed_return_annotation` (`inspect.unwrap`
  segue a CADEIA inteira de `__wrapped__`).
- **O modelo fez (sessão limpa, sem restart):** corrigiu as DUAS funções, mas
  na segunda usou desembrulho de UM nível:
  `getattr(getattr(call, "__wrapped__", call), "__globals__", {})`.
- **Por que o teste oculto reprova:** o teste embrulha a função DUAS vezes —
  `app.post("/endpoint2")(passthrough(passthrough(forwardref_method)))` — e o
  desembrulho de 1 nível não chega na função original → a forward ref do
  response model não resolve. O primeiro endpoint (1 wrapper) passa.
- **A ironia da verificação:** o agente fez mais due diligence do que nunca —
  rodou `pytest tests/test_dependency_wrapped.py`, `pytest tests -k "wrapped or
  forward"` (todos verdes, porque os testes EXISTENTES não cobrem o caso
  duplo-wrapped) e 4 repros próprios, todos com wrapper único → verificação
  verde, patch reprovado. **Repro próprio que passa não prova o patch: o teste
  que falta é o que ninguém escreveu ainda.**
- **Ação:** no prompt: "quando o issue disser 'like get_type_hints', use a
  MESMA função da stdlib (inspect.unwrap), não reimplemente o loop"; e "testes
  existentes verdes não validam comportamento novo — só reprovm regressão".

## O que o modelo está ACERTANDO (padrões consistentes em 15 tarefas)

1. **Localização quase sempre certa** — 16/17 patches tocaram arquivo do gold;
   nos 15 resolvidos, a primeira edição veio cedo (mediana ~8 chamadas) e foi
   via robust-edit com SEARCH/REPLACE de 3-6 linhas, APPLIED de primeira na
   grande maioria (`edicao_falhou` em 5 tarefas, recuperado na chamada
   seguinte).
2. **O gate de verificação virou hábito** — 18/18 tarefas verificaram depois
   da última edição (vs 69% no painel 09 com o agente reimplementado). Entre
   as que editaram e verificaram: 15/17 resolvidas (88%).
3. **Higiene de diff** — `git status --porcelain`/`git diff --stat` antes do
   submit em 18/18; repros em `/tmp` (4 tarefas criaram rascunho, nenhum
   vazou no patch); `submit_patch` 1× em 18/18 (nenhum submit múltiplo).
4. **Recuperação de erro de ferramenta** — o `read_file` com string falha
   (G13) e o agente volta para `sed -n` SEM travar; o `functools.unwrap`
   inexistente foi descoberto e corrigido para `inspect.unwrap` dentro da
   mesma sessão (fastapi_5077, chamadas 28→32).
5. **Investigação de falha pre-existente** — 5 tarefas fizeram
   `git stash` + rerun para provar que a falha do pytest era pre-existente
   antes de seguir (o comportamento certo diante do ruído do ambiente).
6. **fastapi com ambiente certo funciona** — fastapi_12942 foi RESOLVIDA de
   ponta a ponta (juiz + harness exit 0) com o overlay de dependências; nos
   painéis anteriores ela era ✗ por ambiente (G16).

## Custos e ruído da rodada

- 281 chamadas de API, **0 erros**, ~4,1 M tokens de entrada / ~180 K de saída.
- Ferramenta: 24 `CommandError` (repros do próprio agente falhando — normal),
  17 `FileReadError` (G13, 100% das chamadas com linhas), 2 `FileEditError`,
  1 `FileWriteError` (G14).
- Nenhum `BudgetExceeded`, nenhum timeout de sessão, nenhum erro de API no
  meio (o resgate do sandbox não precisou entrar em ação nesta rodada).

## Comparação com o v6 no MESMO pé (juiz fiel + overlay, sem rodar agente de novo)

Re-julgamento dos patches que o v6 produziu no gate de 24/11
(`resultados/rejulgamento_v6_fiel.json`) com o juiz atual e os overlays:

| tarefa | v6 gate 24/11 (juiz doente) | v6 re-julgado FIEL | v8 (esta rodada) |
|---|---|---|---|
| fastapi_12942 | ✗ | **✓** (+1; era injulgável) | ✓ |
| fastapi_5077 | ✗ | **✓** (+1; era injulgável) | ✗ |
| httpx_3672 | ✓ | **✗** (−1; falso POSITIVO do G12: passava contra o httpx do PyPI) | ✓ |
| requests_6589 | ✗ | ✓ | ✓ |
| requests_7328/7433/7502/7505 | ✗ | ✓ (o juiz doente reprovava) | ✓ |
| rich_3064 | ✓ | **✗** (−1; falso positivo) | ✓ |
| rich_3469 | ✗ | ✗ | ✗ (patch vazio) |
| rich_3772 | ✗ | injulgável (G17) | injulgável (G17) |
| demais requests (8) | ✓ | ✓ | ✓ |
| **Total** | 9/19 | **14/18 julgáveis** | **15/18 julgáveis** |

Leitura honesta:

1. **v8 ≥ v6 no mesmo juiz** (15/18 vs 14/18), com o ganho vindo exatamente
   onde o ambiente ficou honesto (httpx, rich_3064) — e a perda (fastapi_5077)
   é o caso do desembrulho de 1 nível documentado acima.
2. Os patches do v6 foram gerados num ambiente DOENTE (o agente via feedback
   falso), então isto NÃO é um A/B limpo de prompt contra prompt — é o placar
   honesto do que cada um entregou. O A/B limpo é rodar o v6 nesta esteira
   (~25 min com `--paralelo 3`).
3. O re-julgamento confirmou os dois sentidos do G12: falsos negativos
   (fastapi/rich reprovados por ambiente) E falsos positivos (httpx e
   rich_3064 aprovados contra a cópia do PyPI).

## Pendências desta rodada

- [x] Placar honesto do v6: re-julgado com juiz atual + overlays → 14/18
      (seção acima; zero API).
- [ ] rich_3772: injulgável por baseline pendurado — só vale a pena com juiz
      de baseline em cache (senão são 15 min por julgamento).
- [ ] A/B limpo v6 × v8 nesta esteira (`rodar --variante v6 --paralelo 3`,
      ~25 min) — os patches do v6 de 24/11 nasceram no ambiente doente.
- [ ] Prompt v9 com as 3 correções das anotações (CI ≠ código; editar cedo
      quando a exploração não converge; usar a função da stdlib citada pelo
      issue + "teste verde existente não valida comportamento novo").
