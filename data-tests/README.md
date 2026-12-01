# data-tests — dados do desafio (19→129 snapshots)

*(README reescrito em 30/11 após o incidente filter-repo; o original foi perdido.)*

| arquivo | o que é |
|---|---|
| `tasks.jsonl` | as 129 tarefas públicas: `instance_id`, `repo`, `base_commit`, `patch` (gold), `test_patch` (testes ocultos), `problem_statement`, `hints_text`, `created_at`. **Re-baixado da fonte oficial** em 30/11 (byte-idêntico: 1.984.455 B) após o incidente — verificado contra `experimentos/07_rlvr/dados/tarefas_prompts.jsonl` (129/129 prompts idênticos) |
| `snapshots/*.tgz` | 129 snapshots: worktree do repo no `base_commit` + `.git` packed. **19 originais** (painel histórico) + **110 fabricados** pela fábrica `experimentos/comum/docs/investigacao/scripts/fabricar_snapshots.py` (paridade de formato verificada) |
| `reavaliar.py`, `testar.py` | scripts locais de re-julgamento |

**Atenção:** 24 das 129 tarefas têm gold/test_patch **truncados no dataset** (injulgáveis
mesmo no pipeline do juiz — ver `experimentos/comum/docs/investigacao/RESULTADOS_EXPERIMENTOS.md`
seção E-calibração129). O denominador real é **105**.

Re-download do tasks.jsonl: `./.venv/bin/python experimentos/comum/src/baixar_dados.py --so tasks.jsonl`
(baixa para `experimentos/comum/dados/`; copiar para cá).
