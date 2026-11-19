# Notebooks do Kaggle

## `lora_treino.ipynb` — treino do adapter LoRA

Treina um adapter PEFT nas 129 tarefas publicas e exporta
`adapters/main_lora/` no formato que o scorer aceita.

**Publicado (privado)** em
https://www.kaggle.com/code/felipegaldinofolk/lora-treino-gemma-agent

### Como rodar

1. Abra o notebook no Kaggle (Settings → Accelerator: **GPU L4x4**; Internet ligada).
2. A competicao e o modelo `gemma-4-12b-it` ja estao anexados pelo `kernel-metadata.json`.
3. Run All. Saidas em `/kaggle/working`:
   - `adapters/main_lora/` (adapter_config.json + adapter_model.safetensors)
   - `submission_adapters.zip` (pronto para juntar a submissao)

### Como usar o adapter

```bash
# baixe o zip do notebook e extraia o adapters/main_lora
./.venv/bin/python src/ativar_lora.py caminho/para/main_lora
# -> copia, adiciona `adapter: main_lora` nos YAMLs, valida e monta o zip
```

### Se treinar no 12B

A regra da competicao exige **um unico modelo** em todos os agentes. Se o
adapter for do 12B, troque `model:` em `agent.yaml` e nos sub-agentes para
`gemma-4-12b-it-qat-w4a16-ct` antes de validar.

### Aviso honesto

129 exemplos e pouco para generalizar; trate o LoRA como um experimento A/B
contra a submissao sem adapter. O ganho maior desta competicao vem do
prompt/harness (v2/v3 ja implementados).

## Sequencia recomendada

1. Medir a v1 (submissao PENDING) e a v3 (sem LoRA) — linha de base.
2. Treinar o LoRA e medir uma submissao com adapter.
3. Se o adapter nao superar a linha de base, manter sem LoRA e investir em
   mais trajetorias de treino (destilacao com o proprio 31B + verificacao).
