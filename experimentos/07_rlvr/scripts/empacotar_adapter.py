#!/usr/bin/env python3
"""Empacota um adapter treinado no formato que o compiler do Kaggle aceita.

Entrada: pasta com adapter_model.safetensors + adapter_config.json (saida do treino).
Saida:   experimentos/07_rlvr/adapters/<nome>/ pronto para entrar no submission.zip
         (mesmos requisitos do validator: extensoes .safetensors/.json, pastas adapters/<nome>).

Depois de empacotar: validar com o compilador oficial e rodar o gate A/B com o
adapter montado numa variante antes de qualquer envio.

Uso:
  ./.venv/bin/python experimentos/07_rlvr/scripts/empacotar_adapter.py \
      --origem experimentos/07_rlvr/adapters/lora_v7_run1/adapter_final \
      --nome lora_v7_run1
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
ADAPTERS = RAIZ / "experimentos" / "07_rlvr" / "adapters"
PERMITIDOS = {"adapter_model.safetensors", "adapter_config.json"}


def main() -> None:
    if "--lista" in sys.argv:
        for pasta in sorted(ADAPTERS.glob("*")):
            if pasta.is_dir():
                ok = all((pasta / f).exists() for f in PERMITIDOS)
                print(f"{'ok ' if ok else '?? '} {pasta.name}")
        return
    if "--origem" not in sys.argv or "--nome" not in sys.argv:
        print(__doc__)
        sys.exit(1)
    origem = Path(sys.argv[sys.argv.index("--origem") + 1])
    nome = sys.argv[sys.argv.index("--nome") + 1]
    if not nome.replace("_", "").isalnum() or " " in nome:
        sys.exit(f"nome invalido: {nome} (use minusculas, numeros e _)")
    origem = Path(origem)
    faltando = [f for f in PERMITIDOS if not (origem / f).exists()]
    if faltando:
        sys.exit(f"origem sem {faltando}: {origem}")

    destino = ADAPTERS / nome
    destino.mkdir(parents=True, exist_ok=True)
    for f in PERMITIDOS:
        shutil.copy(origem / f, destino / f)

    # conferencia do config: rank/alpha/dora precisam bater com o treino declarado
    config = json.loads((destino / "adapter_config.json").read_text())
    print(f"ok: {destino}")
    print(f"  peft_type={config.get('peft_type')} | r={config.get('r')} | "
          f"lora_alpha={config.get('lora_alpha')} | use_dora={config.get('use_dora')}")
    print("  proximo passo: montar variante com 'adapter:" + nome + "' no agent.yaml e rodar o gate A/B")


if __name__ == "__main__":
    main()
