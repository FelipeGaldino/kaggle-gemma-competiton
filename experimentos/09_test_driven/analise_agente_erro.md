# Análise do agente test-driven — onde está errando

Gerado em 2026-11-28 ~11:22 (America/Sao_Paulo). Execuções analisadas: **22** (21 consolidadas em `dados_diagnostico/diagnostico.jsonl` + 1 em andamento `rich_3772` sem veredito). Custo de API gasto nesta análise: zero (apenas leitura de disco).

> Atenção: 3 execuções antigas (`094514`? não — `094602` e `094813`, mais a `094514` é anterior à correção do juiz às 09:56) rodaram com o **juiz doente**. Seus vereditos ✗ podem ser artefato. As demais usam o juiz honesto. Além disso, cobertura exata de linhas do gold é métrica fraca (correções equivalentes escritas diferente pontuam 0% — a `requests_6592` RESOLVIDA tem 0%).

## 1. Quadro por tarefa

| # | Execução | Tarefa | Resolvido? | Fase onde quebrou | Evidência curta (log/veredito) | Tokens (ent/saí) |
|---|----------|--------|------------|-------------------|-------------------------------|------------------|
| 1 | 094514 | requests_6592 | ✓ | — (resolveu) | veredito: fail_to_pass_ok=true, regressoes=[] | 16731/356 |
| 2 | 094602 | requests_7433 | ✗ | patch não aplicou (arquivo ca) | veredito erro: "patch: **** 'tests/certs/mtls/client/ca' is not a normal file--can't patch" | 26013/1351 |
| 3 | 094813 | requests_7433 | ✗ | juiz doente (artefato provável) | veredito: patch_aplicado=true, fail_to_pass_ok=false, fail_to_pass=[] | 10619/455 |
| 4 | 095730 | requests_7433 | ✓ | — | veredito: fail_to_pass_ok=true (test_getattr_proxy_stream_follows_redirect) | 6705/268 |
| 5 | 105645 | requests_6592 | ✓ | — | veredito: fail_to_pass_ok=true | 16445/467 |
| 6 | 105853 | requests_6592 | ✓ | — | veredito: fail_to_pass_ok=true, motivo_fim=PRONTO | 5880/295 |
| 7 | 110017 | requests_6629 | ✓ | — | veredito: fail_to_pass_ok=true (json decode serializable) | 8825/327 |
| 8 | 110152 | requests_7309 | ✗ | patch não aplicou (teste editado) | veredito erro: "4 out of 4 hunks ignored" em tests/test_utils.py | 14482/822 |
| 9 | 110220 | requests_7205 | ✓ | — | veredito: fail_to_pass_ok=true | 34772/4481 |
| 10 | 110310 | requests_6589 | ✓ | — | veredito: fail_to_pass_ok=true | 13600/388 |
| 11 | 110443 | requests_6644 | ✗ | edição aplicada no lugar errado | patch aplicou, fail_to_pass_ok=false; fix colocado em send() em vez de request_url() | 12891/1545 |
| 12 | 110520 | requests_6757 | ✗ | desistiu (sem EDITAR) + ca | NACOES sem EDITAR; patch_final só ca; veredito erro ca | 24182/2629 |
| 13 | 110601 | requests_7315 | ✗ | edição removeu linha necessária | patch removeu `url = request.path_url` junto com o if; fail_to_pass_ok=false | 12554/474 |
| 14 | 110626 | requests_7328 | ✗ | edição aplicada mas lógica invertida | patch: `hist.append(resp)` depois `resp.history = hist[:]` (self-ref); regressoes 3 | 17194/4538 |
| 15 | 110857 | requests_7427 | ✓ | — | veredito: fail_to_pass_ok=true | 10986/501 |
| 16 | 110922 | requests_7433 | ✓ | — | veredito: fail_to_pass_ok=true, motivo_fim=PRONTO | 8397/336 |
| 17 | 111149 | requests_7502 | ✗ | desistiu (sem EDITAR) + ca | NACOES sem EDITAR; patch_final só ca | 15047/789 |
| 18 | 111255 | requests_7505 | ✓ | — | veredito: fail_to_pass_ok=true | 34084/1028 |
| 19 | 111531 | httpx_3672 | ✗ | desistiu (sem EDITAR) | NACOES sem EDITAR; patch_final 0 bytes; tarefa de 258 linhas | 36536/470 |
| 20 | 111600 | rich_3064 | ✗ | desistiu (sem EDITAR) | NACOES sem EDITAR; patch_final 0 bytes | 20972/1222 |
| 21 | 111640 | rich_3469 | ✗ | desistiu (sem EDITAR) | NACOES sem EDITAR; patch_final 0 bytes | 28247/1841 |
| 22 | 111720 | rich_3772 | (em andamento) | 1 EDITAR falhou | sem veredito/fim ainda; patch_final 0 bytes | 44369/5640 |

Resumo: 10 resolvidas / 11 não resolvidas / 1 em andamento. Taxa de resolução (excluindo em andamento): 10/21 = 47,6%.

## 2. Investigação minuciosa dos não-resolvidos

### 094602 — requests_7433 — patch não aplicou (ca)
- **Gold exige**: em `src/requests/models.py`, trocar `elif isinstance(fp, _SupportsRead):` por `elif isinstance(fp, _SupportsRead) or hasattr(fp, "read"):` (issue de proxy `__getattr__`).
- **Modelo fez**: editou a condição em `prepare_body` (linha ~599) para `(isinstance(data, Iterable) or hasattr(data, "__iter__"))`, ou seja, mexeu no lugar errado (`_encode_params` em vez de `_encode_files`) e, de quebra, alterou o symlink `tests/certs/mtls/client/ca` (../../expired/ca/ → ../../expired/ca).
- **Momento exato**: volta 6 EDITAR "bloco 1: OK em src/requests/models.py"; a contaminação do `ca` aparece no patch_final.
- **Leitura**: erro do PIPELINE (patch não aplicou por causa do arquivo `ca` não normal) + erro do MODELO (escopo: editou a condição errada). Hipótese: o modelo confundiu as duas condições semelhantes (`isinstance(data, Iterable)` vs `isinstance(fp, _SupportsRead)`).

### 094813 — requests_7433 — juiz doente (artefato provável)
- **Gold exige**: mesma mudança acima.
- **Modelo fez**: `(isinstance(data, Iterable) or hasattr(data, "__iter__")) and not isinstance(...)` — equivalente ao gold.
- **Momento exato**: volta 4 EDITAR OK; volta 5 RODAR passou (12 passed); volta 6 RODAR erros de setup (ambiente).
- **Leitura**: provável ARTEFATO do juiz doente (execução anterior à correção 09:56). A mudança é correta. Não contar como falha de lógica.

### 110152 — requests_7309 — patch não aplicou (teste editado)
- **Gold exige**: em `_parse_content_type_header`, pular parâmetro malformado (sem `=`); manter `no_equals` fora do dict.
- **Modelo fez**: editou o código corretamente (skip quando `index_of_equals == -1`), mas também **removeu a entrada `"no_equals": True` do teste** parametrizado em `tests/test_utils.py` para forçar verde.
- **Momento exato**: volta 8 EDITAR em `tests/test_utils.py` (removeu `"no_equals": True`).
- **Leitura**: erro do MODELO (editou teste em vez de código) + PIPELINE (o patch conflita com o test_patch do juiz → "4 out of 4 hunks ignored"). Conclusão: proibir edição de testes no prompt.

### 110443 — requests_6644 — edição no lugar errado
- **Gold exige**: em `HTTPAdapter.request_url`, se `url.startswith("//")`, colapsar para `"/" + url.lstrip("/")`.
- **Modelo fez**: colocou o mesmo if dentro de `send()`, **depois** de `request_url` já ter sido chamado e `url` já atribuído — tarde demais; o patch aplicou mas o teste continuou falhando.
- **Momento exato**: volta 5 EDITAR OK em adapters.py (mas na função send, linha ~465).
- **Leitura**: erro do MODELO (localização errada dentro do arquivo). O agente achou a string certa (`//`) mas no método errado.

### 110520 — requests_6757 — desistiu
- **Gold exige**: detectar urllib3 1.x/2.x em `compat.py` e condicionar `super_len` (str → bytes só em 2.x).
- **Modelo fez**: explorou 8 voltas (setup.py, __init__, CI), tentou 3 EDITAR que falharam ("não encontrei o arquivo do SEARCH"), nunca editou código. patch_final só contém a mudança espúria do `ca`.
- **Momento exato**: voltas 6-8 EDITAR com erro "não encontrei o arquivo do SEARCH".
- **Leitura**: erro do MODELO (não localizou o alvo) agravado por EDITAR frágil (SEARCH não casou). Hipótese: o agente não leu `compat.py`/`utils.py:super_len` antes de tentar editar.

### 110601 — requests_7315 — escopo da edição
- **Gold exige**: remover as 2 linhas do if `url.startswith("//")` em `request_url`, **mantendo** `url = request.path_url`.
- **Modelo fez**: removeu também `url = request.path_url`, deixando `url` indefinido (NameError em runtime).
- **Momento exato**: volta 6 EDITAR "bloco 1: OK" + "bloco 2: ERRO — não encontrei o arquivo do SEARCH".
- **Leitura**: erro do MODELO (edição em bloco grande demais, removeu linha necessária). O segundo bloco falhou porque o SEARCH não casou — sinal de que o agente tentou editar sem reler.

### 110626 — requests_7328 — lógica invertida
- **Gold exige**: `resp.history = hist[:]` **antes** de `hist.append(resp)` (evita self-reference).
- **Modelo fez**: manteve `hist.append(resp)` e trocou `hist[1:]` por `hist[:]`, incluindo o próprio resp na history → regressão (3 testes de redirect falham).
- **Momento exato**: volta 6 EDITAR OK.
- **Leitura**: erro do MODELO (ordem das duas linhas invertida). O agente entendeu "remover o [1:]" mas não a ordem.

### 111149 — requests_7502 — desistiu
- **Gold exige**: em `_encode_files`, `elif isinstance(fp, _SupportsRead) or hasattr(fp, "read"):`.
- **Modelo fez**: explorou 8 voltas, leu `_types` e o teste, mas **nunca editou**. patch_final só `ca`.
- **Momento exato**: voltas 1-8 sem EDITAR.
- **Leitura**: erro do MODELO (desistiu antes de editar) — possivelmente porque o teste de proxy é complexo. Hipótese: falta um passo explícito "agora edite".

### 111531 — httpx_3672 — desistiu (tarefa grande)
- **Gold exige**: refatoração grande (~258 linhas) renomeando `complete()` → `reset()`, keep-alive, fechar streams no server exit, etc.
- **Modelo fez**: 8 voltas só lendo; 0 EDITAR; patch_final vazio.
- **Leitura**: erro do MODELO/escopo (tarefa multi-arquivo grande demais para 8 voltas) + possivelmente o loop não dá contexto suficiente. Hipótese: max_voltas=8 é insuficiente para essa tarefa; precisa de mais voltas ou decomposição.

### 111600 — rich_3064 — desistiu
- **Gold exige**: em `TableElement.__rich_console__`, guards `if self.header is not None ...` (evitar assert em tabelas vazias).
- **Modelo fez**: leu markdown.py, rodou testes, mas 0 EDITAR.
- **Leitura**: erro do MODELO (não converteu exploração em edição). Hipótese: o agente não soube qual bloco editar (os asserts estão em outro método).

### 111640 — rich_3469 — desistiu
- **Gold exige**: `if new_line and node_type != "inline":` (um token).
- **Modelo fez**: 8 voltas lendo/rodando, 0 EDITAR.
- **Leitura**: erro do MODELO (desistiu) — tarefa trivial, sinal de que o loop não empurra para edição quando a exploração é longa.

### 111720 — rich_3772 — em andamento
- **Gold exige**: adicionar `_visited_exceptions` para evitar recursão em ExceptionGroup.
- **Modelo fez**: leu traceback.py, reproduziu o RecursionError, tentou 1 EDITAR que falhou ("não encontrei o arquivo do SEARCH").
- **Leitura**: ainda rodando; erro de EDITAR frágil (SEARCH não casou) — mesmo padrão de 6757. Hipótese: o agente tenta editar um bloco grande e o SEARCH não casa por indentação/whitespace.

## 3. Padrões agregados

**Modos de erro (21 consolidadas):**

| modo | n | exemplos |
|---|---|---|
| resolvida | 10 | 6592×4, 6629, 7205, 6589, 7427, 7433, 7505 |
| patch_nao_aplicou_ou_juiz_erro | 4 | 7433 (ca), 7309 (teste), 6757 (ca), 7502 (ca) |
| logica_errada total (G9) | 3 | 7433, 6644, 7315 |
| patch_vazio | 3 | httpx_3672, rich_3064, rich_3469 |
| quase (faltou detalhe) | 1 | 7328 |

**Por repositório:**

| repo | execs | resolvidas | taxa |
|---|---|---|---|
| psf/requests | 18 | 10 | 55,6% |
| encode/httpx | 1 | 0 | 0% |
| Textualize/rich | 2 (+1 em andamento) | 0 | 0% |

**Verificação após editar vs resolução:**

| grupo | n | resolvidas | taxa |
|---|---|---|---|
| usou verificação | 13 | 9 | 69,2% |
| não usou | 8 | 1 | 12,5% |

Correlação forte: quem roda pytest/repro depois de editar resolve ~5,5× mais.

**Tokens por resultado:**

| resultado | n | média tokens (ent+saí) |
|---|---|---|
| resolvida | 10 | ~16.500 |
| não resolvida | 11 | ~21.400 |
| patch_vazio (desistência) | 3 | ~29.800 |

Os casos que desistem consomem **mais** tokens (exploração longa sem convergir) — sinal de loop ineficiente.

**Acerto de localização:** 16/21 (76%) acertaram o arquivo do gold; mas cobertura exata de linhas do gold é ~0-14% (métrica fraca). Os 5 que erraram o arquivo são justamente os que desistiram (httpx, rich, 6757, 7502).

## 4. Top 3 conclusões acionáveis (para submissão Kaggle)

1. **Obrigar verificação após edição no loop.** Correlação 69% vs 12,5%. O loop deve rejeitar `PRONTO` se não houve um `RODAR pytest/repro` depois do último `EDITAR` (ou re-promptar "rode o teste antes de finalizar"). Isso sozinho deve converter parte dos "desistências" em resoluções.

2. **Limpar o patch e proibir edição de testes.** 4/11 falhas vêm de ruído no diff (symlink `tests/certs/mtls/client/ca`) e 1 de editar `tests/test_utils.py` (conflita com o test_patch do juiz). Ajustar o gerador de diff para ignorar arquivos fora de `src/` (e qualquer arquivo em `tests/`), e adicionar ao prompt "não edite testes, só código de produção". Validar com `git apply --check` antes de finalizar.

3. **Encurtar o escopo da edição e aumentar voltas em tarefas grandes.** Os erros de lógica (6644, 7315, 7328) vêm de edições em bloco que removem/invertem linhas. Pedir no prompt "leia a função alvo, edite apenas a linha mínima, não reescreva blocos" e validar com diff pequeno. Para httpx (258 linhas) e rich, max_voltas=8 é insuficiente — aumentar para ~12-15 ou decompor a tarefa. O erro recorrente "não encontrei o arquivo do SEARCH" indica que o formato SEARCH/REPLACE é frágil a whitespace; usar âncoras menores (3-5 linhas) ou fallback para diff unificado.

---
*Análise baseada em 22 execuções presentes no disco em 2026-11-28 ~11:22. O painel pode ter adicionado novas execuções depois; re-rodar a análise para incluí-las.*
