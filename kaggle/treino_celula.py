"""Runner do kernel: instala deps do wheelhouse (offline) e roda o treino."""
import glob
import os
import subprocess
import sys

os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

print("=== inputs disponiveis ===")
for p in sorted(glob.glob('/kaggle/input/*')):
    print(" ", p)

# dependencias de treino vêm do wheelhouse da competição (offline)
whs = glob.glob('/kaggle/input/**/*wheelhouse*', recursive=True)
whs = [w for w in whs if os.path.isdir(w)]
if not whs:
    sys.exit("wheelhouse nao encontrado nos inputs")
wh = whs[0]
print("wheelhouse:", wh)

# bitsandbytes pode nao estar no wheelhouse: o lora_treino.py faz fallback
# para bf16 integral quando bnb ausente (L4 x4 tem 96 GB)
pkgs = ["transformers", "peft", "accelerate", "datasets", "sentencepiece", "tiktoken"]
r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-index",
                    "--find-links", wh, *pkgs], check=False)
print("pip (wheelhouse, offline) returncode:", r.returncode)

# treino: seq 8192 e rank 64 (L4 x4 = 96 GB)
alvos = glob.glob('/kaggle/input/**/sft_trajetorias.jsonl', recursive=True)
print("sft encontrados:", alvos)
if not alvos:
    sys.exit("sft_trajetorias.jsonl nao encontrado nos inputs")
sft = alvos[0]
base = os.path.dirname(sft)
script = os.path.join(base, 'lora_treino.py')
if not os.path.exists(script):
    sys.exit(f"lora_treino.py nao encontrado em {base}")

print("=== treinando ===")
subprocess.run([sys.executable, script,
                "--sft", sft,
                "--saida", "/kaggle/working/adapters/main_lora",
                "--rank", "64",
                "--epocas", "1",
                "--max-seq", "8192"], check=True)

print("=== arquivos do adapter ===")
for p in glob.glob('/kaggle/working/adapters/**/*', recursive=True):
    if os.path.isfile(p):
        print(f"  {p} ({os.path.getsize(p)/1e6:.1f} MB)")
print("ADAPTER OK")
