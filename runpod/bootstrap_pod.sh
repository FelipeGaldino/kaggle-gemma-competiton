#!/usr/bin/env bash
# Bootstrap completo no pod RunPod: vLLM + loop paralelo (OpenCode) + empacota resultados.
# Uso (dentro do pod, com repo + snapshots em /workspace):
#   KAGGLE_USERNAME=... KAGGLE_KEY=... bash runpod/bootstrap_pod.sh
set -euo pipefail

WORKDIR=${WORKDIR:-/workspace}
REPO=${REPO:-$WORKDIR/kaggle-gemma-competiton}
MODEL_DIR=${MODEL_DIR:-$WORKDIR/models/gemma-4-31b-it-qat-w4a16-ct}
VLLM_PORT=${VLLM_PORT:-8000}
TP=${TP:-1}
MAX_LEN=${MAX_LEN:-32768}
AGENTES=${AGENTES:-3}
MINUTOS=${MINUTOS:-15}
export WORKDIR MODEL_DIR

cd "$REPO"

echo "== 1/6 dependencias =="
pip install -q -U vllm 2>&1 | tail -3
pip install -q transformers peft bitsandbytes accelerate datasets sentencepiece 2>&1 | tail -2

echo "== 2/6 OpenCode =="
if ! command -v opencode >/dev/null 2>&1; then
  curl -fsSL https://opencode.ai/install | bash || true
fi
export PATH="$HOME/.opencode/bin:$PATH"
# persiste o binario no volume (sobrevive a restart do pod)
mkdir -p /workspace/.opencode/bin
cp -f /root/.opencode/bin/opencode /workspace/.opencode/bin/opencode 2>/dev/null || true
command -v opencode || { echo "OpenCode nao instalou"; exit 1; }
opencode --version || true

echo "== 3/6 modelo (w4a16-ct, ~19 GB) =="
if [ ! -f "$MODEL_DIR/config.json" ]; then
  mkdir -p "$WORKDIR/models"
  if [ -z "${KAGGLE_USERNAME:-}" ] || [ -z "${KAGGLE_KEY:-}" ]; then
    echo "falta KAGGLE_USERNAME/KAGGLE_KEY"; exit 1
  fi
  mkdir -p ~/.kaggle
  printf '{"username":"%s","key":"%s"}' "$KAGGLE_USERNAME" "$KAGGLE_KEY" > ~/.kaggle/kaggle.json
  chmod 600 ~/.kaggle/kaggle.json
  cd "$WORKDIR/models"
  kaggle models instances versions download \
    google/gemma-4/other/gemma-4-31b-it-qat-w4a16-ct/2 \
    -p "$WORKDIR/models" --untar
  ENCONTRADO=$(find "$WORKDIR/models" -name config.json -printf '%h\n' | head -1)
  [ -n "$ENCONTRADO" ] || { echo "config.json nao encontrado"; exit 1; }
  ln -sfn "$ENCONTRADO" "$MODEL_DIR"
  cd "$REPO"
fi
ls -la "$MODEL_DIR" | head -3

echo "== 4/6 sobe vLLM =="
pkill -f "vllm.entrypoints.openai.api_server" 2>/dev/null || true
sleep 3
export VLLM_USE_FLASHINFER_SAMPLER=0
nohup python -m vllm.entrypoints.openai.api_server \
  --model "$MODEL_DIR" \
  --served-model-name gemma \
  --host 0.0.0.0 --port "$VLLM_PORT" \
  --dtype auto --max-model-len "$MAX_LEN" \
  --tensor-parallel-size "$TP" \
  --gpu-memory-utilization 0.90 --enforce-eager \
  --enable-auto-tool-choice --tool-call-parser hermes \
  > "$WORKDIR/vllm.log" 2>&1 &
echo $! > "$WORKDIR/vllm.pid"

echo "aguardando vLLM..."
for i in $(seq 1 180); do
  if curl -fsS "http://127.0.0.1:$VLLM_PORT/health" >/dev/null 2>&1; then
    echo "vLLM pronto"; break
  fi
  sleep 5
  if ! kill -0 "$(cat "$WORKDIR/vllm.pid")" 2>/dev/null; then
    echo "vLLM morreu; log:"; tail -30 "$WORKDIR/vllm.log"; exit 1
  fi
done
curl -fsS "http://127.0.0.1:$VLLM_PORT/v1/models" | head -c 200; echo

echo "== 5/6 loop paralelo (OpenCode) =="
python experimentos/loop_paralelo.py \
  --base-url "http://127.0.0.1:$VLLM_PORT/v1" \
  --agentes "$AGENTES" --minutos "$MINUTOS" 2>&1 | tee "$WORKDIR/loop_run.log"

echo "== 6/6 empacota resultados =="
cd "$REPO"
tar -czf "$WORKDIR/loop_resultados.tar.gz" artefatos/loop
echo "RESULTADOS em $WORKDIR/loop_resultados.tar.gz"
echo "Baixe com: scp -P <porta_ssh> root@<ip>:$WORKDIR/loop_resultados.tar.gz ."
echo "Pronto."