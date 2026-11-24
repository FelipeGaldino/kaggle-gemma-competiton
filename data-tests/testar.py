#!/usr/bin/env python3
"""Roda a variante do experimento 06 (default: v6) no painel de testes locais.

Encadeia: montar_variantes.py --gate (symlink) -> gate.py (harness ADK real +
juiz verificar_patch.py) -> imprime o placar do run mais recente.

Canais: zai (GLM glm-5.3-flash, chave glm do .env — default) | openrouter (pago)
| studio (cota 16K TPM). LEMBRETE: o canal local serve o modelo CRU — o teste
valida prompt/skill/harness, nao o efeito dos adapters LoRA (so no Kaggle).

Uso:
  ./.venv/bin/python data-tests/testar.py --tarefas requests_6592 requests_7205
  ./.venv/bin/python data-tests/testar.py                 # painel completo
  ./.venv/bin/python data-tests/testar.py --variante baseline_oficial --experimento 05_adapter_oficial
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
GATE = RAIZ / "experimentos" / "comum" / "avaliacao" / "gate.py"
GATE_ARTEFATOS = RAIZ / "experimentos" / "comum" / "artefatos" / "gate"
PY = RAIZ / ".venv" / "bin" / "python"

# painel enxuto por dificuldade (as demais ficam para runs longos)
PAINEL_FUMACA = ["requests_6592", "requests_7205"]


def rodar(cmd: list[str]) -> None:
    print(f"+ {' '.join(str(c) for c in cmd)}", flush=True)
    subprocess.run([str(c) for c in cmd], check=True, cwd=RAIZ)


def main() -> None:
    parser = argparse.ArgumentParser(description="Teste local de variante (harness ADK + juiz)")
    parser.add_argument("--variante", default="v6")
    parser.add_argument("--experimento", default="06_v6",
                        help="pasta do experimento com scripts/montar_variantes.py")
    parser.add_argument("--tarefas", nargs="*", default=PAINEL_FUMACA,
                        help="task_ids (vazio = todas com snapshot)")
    parser.add_argument("--canal", choices=["zai", "openrouter", "studio"], default="zai")
    parser.add_argument("--chamadas", type=int, default=30)
    parser.add_argument("--minutos", type=float, default=7)
    parser.add_argument("--porta", type=int, default=8143)
    args = parser.parse_args()

    montar = RAIZ / "experimentos" / args.experimento / "scripts" / "montar_variantes.py"
    if not montar.exists():
        sys.exit(f"montar_variantes.py nao encontrado em {montar}")

    # 1. empacota + liga a variante ao gate
    rodar([PY, montar, "--gate"])

    # 2. roda o gate no painel pedido
    rodar([PY, GATE, args.variante,
           "--canal", args.canal,
           "--chamadas", str(args.chamadas),
           "--minutos", str(args.minutos),
           "--porta", str(args.porta)]
          + (["--tarefas"] + args.tarefas if args.tarefas else []))

    # 3. placar do run mais recente
    runs = sorted(GATE_ARTEFATOS.glob("2*"))
    if runs:
        relatorio = runs[-1] / "relatorio.md"
        print("\n=== PLACAR ===")
        print(relatorio.read_text())


if __name__ == "__main__":
    main()
