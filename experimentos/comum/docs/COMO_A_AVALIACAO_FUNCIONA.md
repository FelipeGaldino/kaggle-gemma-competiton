# Como a avaliação funciona, anotada (com exemplo real)

Fonte: código oficial do scorer em `experimentos/comum/harness/` (swegemma 0.2.7,
adk-submission, adk-eval-core) + dataset público em `data-tests/tasks.jsonl`
(129 tarefas). Tudo abaixo é verificado nos fontes, não é palpite.

---

## 1. O que é uma tarefa

Cada tarefa é um **bug real** de um repositório Python famoso (requests, fastapi,
httpx, rich...) que foi corrigido num commit da história do projeto. O Kaggle
pega aquele momento e "desfaz" a correção. Campos do registro (exemplo real
`requests_6592`, 2023-12-16):

| Campo | Conteúdo no exemplo | Quem vê |
|---|---|---|
| `instance_id` | `requests_6592` | scorer e agente (nome da tarefa) |
| `repo` + `base_commit` | `psf/requests` @ `0b4d494...` | define o snapshot |
| `problem_statement` | *"\"TOO_EARLY\" type definition for status code 425 ... Added 'too_early' to type definition of status code 425 ... RFC 4918 and 8470"* — o texto do issue/PR que descreve o bug | **O ENUNCIADO que o agente recebe** |
| `hints_text` | às vezes traz comentários extras do issue (aqui: vazio) | agente |
| `patch` | o diff da correção oficial (aqui: 1 linha, adiciona `"too_early"` ao código 425) | **SÓ O SCORER (oculto)** — nunca vai para o agente |
| `test_patch` | diff que ADICIONA os testes novos (`test_status_code_425`: `requests.codes.get("TOO_EARLY")` deve funcionar) | **SÓ O SCORER (oculto)** — nunca vai para o agente |

`data-tests/snapshots/<instance_id>.tgz` = o repositório inteiro naquele commit
(aqui: 156 arquivos, com `.git/` incluído), já com o bug re-introduzido. É isso
que vira o `/workspace` do agente no sandbox.

## 2. As duas fases (pipeline de dois containers, `evaluate.py:221`)

### Fase 1 — o agente trabalha (CONTA no relógio de 12h)

1. Sobe o sandbox: container Docker com o snapshot em `/workspace`, wheels
   pré-baixados em `/wheels`, **internet desligada**, Python do ambiente fixado.
2. O agente ADK (nossa submissão) recebe `problem_statement` (+ `hints_text`)
   e as ferramentas declaradas: `run_command`, `read_file`, `write_file`,
   `edit_file`, `get_status`, `submit_patch` (+ grafo de código).
3. O agente lê código, edita arquivos e chama `submit_patch()`
   (faz `git add -N .` + captura `git diff HEAD`). Se não chamar, o scorer
   usa o diff do diretório como fallback — MAS se der
   `ContextWindowExceededError`, o patch é descartado (fallback só cobre
   timeout e limite de chamadas).

### Fase 2 — validação do patch (NÃO conta no relógio de 12h)

Em cima do MESMO workspace, resetado:

1. Aplica o patch do agente (`git apply --recount`, com fallbacks
   `-p1 -3`, normalização de prefixos e `-p0` — `container_setup.py:595-801`).
   **Não aplicou = tarefa perdida.**
2. Aplica o `test_patch` (os testes ocultos da correção).
3. Roda os testes duas vezes (lógica SWE-bench, `sample_verification.py:261`):
   - **Baseline**: teste PATCH sem a correção → tem que FALHAR (prova que o
     teste detecta o bug).
   - **Patchado**: teste com o patch do agente → tem que PASSAR (`exit 0`).
4. Passou = `resolved: True`. A nota é a fração de tarefas resolvidas
   (~120 ocultas; LB público = 58; 1 tarefa ≈ 0.017).

## 3. Consequência estratégica (a base do plano test-driven)

O agente **NUNCA vê** os testes ocultos (`test_patch` só entra na fase 2).
MAS na fase 1 ele pode:

1. **Rodar os testes que JÁ EXISTEM no repositório** (`pytest` via
   `run_command`). Estudo do próprio dataset (tópico 016 do fórum): ~34% dos
   testes pré-existentes são "spec change" — eles exigem o comportamento
   CORRETO e por isso **falham no código com bug**. Ou seja: em ~1/3 das
   tarefas, rodar a suíte existente dá feedback real de acerto/erro.
2. **Escrever um teste de reprodução** a partir do enunciado (ex.: no
   `requests_6592`, um `assert requests.codes.get("TOO_EARLY") is not None`
   rodado direto no Python) e usá-lo como juiz interno antes de submeter.
3. **Iterar N vezes com esse feedback** (editar → rodar teste → ver o erro →
   corrigir), em vez de 1 tentativa às cegas.

Por isso os 4 campos de orçamento (`timeout_seconds`, `max_tool_calls`,
`max_time_minutes`, `max_turns`) importam tanto: default do scorer = **sem
limite** — o único teto real é o relógio global de 12h (120 tarefas
sequenciais ≈ 6 min/tarefa em média, incluindo o setup de cada sandbox).

## 4. Armadilhas que zeram (registradas; fonte em MINERACAO_ACHADOS.md)

- Patch vazio / que não aplica / que quebra a suíte = 0 na tarefa.
- Estourar a janela de contexto (32.768 tokens) = patch descartado.
- Tool chamada mas não declarada no `agent.yaml` = sessão termina, patch perdido.
- Skill com nome fora de kebab-case = agente não compila = 0.00 silencioso.
- Ultrapassar 12h no total = **erro na submissão inteira** (não só nas tarefas
  que demoraram).

## 5. Onde conferir no repositório

- Código do scorer: `experimentos/comum/harness/swegemma/`
  (`evaluate.py`, `harness/container_setup.py`, `harness/verification.py`,
  `tools/`).
- Tarefas públicas: `data-tests/tasks.jsonl` + `data-tests/snapshots/`.
- Nosso juiz local (réplica honesta da fase 2):
  `experimentos/comum/src/verificar_patch.py`.
- Páginas e fórum oficial baixados: `experimentos/comum/dados/desafio_kaggle/`.
