---
name: triage
description: "Indexa o problema e classifica a tarefa de forma deterministica, sem LLM. Extrai identificadores da issue, rankeia arquivos-candidatos por busca lexica no repo, lista pontos que mudam juntos (sync/async, __all__, re-exports, chamadores), acha testes relevantes e classifica o tipo. Rodar UMA vez no inicio, antes de ler arquivos."
---

# triage

Custo: **1 chamada**, nenhum modelo. Saida curta em texto + JSON em `.git/agent/triage.*`.

## Como chamar (string simples, sem listas; `file_path` e string!)

`run_skill_script` com skill_name `triage`, file_path `scripts/triage.py`, args `issue_file` = `/tmp/issue.txt` (ou `.git/agent/issue.txt`).

Se nao tiver arquivo, passe o texto da issue no arg `issue`. Sem argumento, roda so o inventario do repo. file_path e STRING, nunca lista.

## O que ele devolve

1. `classe` — `docs_example` | `ci_or_config` | `sparse_issue` | `multi_site` | `bug_fix` | `feature` | `unknown`
2. `identificadores` — nomes de funcao/classe/modulo/erro tirados da issue
3. `candidatos` — top-N arquivos de CODIGO (nao-teste) que citam esses identificadores, com contagem (grep+BM25 simples)
4. `pontos_que_mudam_juntos` — outros arquivos com o mesmo identificador; `__all__`; germe sync/async; re-exports
5. `testes_candidatos` — arquivos de teste que citam o identificador ou o modulo
6. `docs_src` — se o alvo parece ser exemplo em `docs_src/`/`examples/`

Use `candidatos[0..2]` como hipotese, CONFIRME lendo, e NUNCA edite ponto fora da lista sem antes `git grep` o identificador. A classe seleciona QUAIS regras aplicar (ver system.md "Roteamento por classe"); ela nao substitui ler o codigo.
