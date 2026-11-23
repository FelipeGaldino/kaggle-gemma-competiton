#!/usr/bin/env python3
"""Ativa um adapter LoRA na submissao (copia, edita os YAMLs e valida).

Uso:
  .venv/bin/python src/ativar_lora.py <pasta_do_adapter>
  .venv/bin/python src/ativar_lora.py dados/sample_submission/adapters/main_lora   # dry-run

O que faz:
  1. copia a pasta para submission/adapters/main_lora
  2. adiciona `adapter: main_lora` em agent.yaml e em cada sub_agents/*.yaml
  3. roda o validador oficial (compilador do scorer)
  4. monta artefatos/submission.zip
"""
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from config import SUBMISSION

NOME = "main_lora"


def ativar(origem: Path) -> None:
    if not (origem / "adapter_config.json").exists():
        sys.exit(f"ERRO: {origem} nao tem adapter_config.json")
    destino = SUBMISSION / "adapters" / NOME
    if destino.exists():
        shutil.rmtree(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(origem, destino)

    yamls = [SUBMISSION / "agent.yaml"] + sorted((SUBMISSION / "sub_agents").glob("*.yaml"))
    for y in yamls:
        texto = y.read_text()
        if re.search(rf"^adapter:\s*{NOME}\s*$", texto, re.M):
            continue
        if re.search(r"^adapter:\s*\S+", texto, re.M):
            texto = re.sub(r"^adapter:\s*\S+", f"adapter: {NOME}", texto, flags=re.M)
        else:
            texto = re.sub(r"^model:\s*(\S+)\s*$", rf"model: \1\nadapter: {NOME}", texto, count=1, flags=re.M)
        y.write_text(texto)
        print(f"adapter ativado em {y.relative_to(SUBMISSION)}")

    import subprocess
    r = subprocess.run([sys.executable, str(SUBMISSION.parent / "scripts" / "validar_submissao.py")])
    if r.returncode != 0:
        sys.exit("validacao falhou")

    r = subprocess.run([sys.executable, str(SUBMISSION.parent / "scripts" / "montar_submissao.py")])
    if r.returncode != 0:
        sys.exit("montagem falhou")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("uso: src/ativar_lora.py <pasta_do_adapter>")
    ativar(Path(sys.argv[1]))
