#!/bin/bash
# A/B test do loop RSI: roda as mesmas tarefas com duas submissoes e compara.
# Uso: ./experimentos/ab_test.sh <pasta_A> <pasta_B> <modelo_ollama> <task_id...>
set -u
cd "$(dirname "$0")/.."
A="$1"; B="$2"; MODELO="$3"; shift 3
TAREFAS=("$@")

export OPENAI_BASE_URL=http://localhost:11434/v1 OPENAI_API_KEY=ollama
export PYTHONPATH="$PWD/harness"

cat > /tmp/models_ab.yaml << EOF
models:
  gemma-4-31b-it-qat-w4a16-ct:
    path: openai/$MODELO
    api_base: http://localhost:11434/v1
    api_key: ollama
EOF

for T in "${TAREFAS[@]}"; do
  for VARIANTE in A B; do
    PASTA=$([ "$VARIANTE" = "A" ] && echo "$A" || echo "$B")
    SAIDA="artefatos/ab/${VARIANTE}_${T}"
    rm -rf "$SAIDA"
    echo "=== $VARIANTE ($PASTA) / $T ==="
    .venv/bin/python -m swegemma.cli eval \
      --tasks dados/tasks.jsonl --snapshots-dir dados/snapshots \
      --submission-dir "$PASTA" --results-dir "$SAIDA" \
      --task-id "$T" --sandbox docker --timeout-seconds 180 \
      --max-time-minutes 5 --max-tool-calls 20 --max-turns 30 \
      --models-yaml /tmp/models_ab.yaml 2>&1 | grep -E "Resolved|resolved|Error" | head -3
  done
done

echo
echo "=== TAXONOMIA ==="
for VARIANTE in A B; do
  echo "--- variante $VARIANTE ---"
  for D in artefatos/ab/${VARIANTE}_*; do
    [ -d "$D/traces" ] && .venv/bin/python src/analisar_traces.py "$D" | tail -8
  done
done
