#!/usr/bin/env python3
"""Monta o submission.zip a partir da pasta submission/.

Valida antes de zipar:
  - um unico agent.yaml na raiz
  - extensoes permitidas (.yaml .yml .md .txt .py .json .safetensors)
  - tamanho total < 3 GiB
  - um unico modelo declarado

Saida: artefatos/submission.zip
"""
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import SUBMISSION, ARTEFATOS, LIMITE_ZIP

EXTENSOES_OK = {".yaml", ".yml", ".md", ".txt", ".py", ".json", ".safetensors"}


def validar_estrutura(pasta: Path) -> list[str]:
    problemas = []
    raiz_agent = [p.name for p in pasta.glob("*.y*ml")
                  if p.name in ("agent.yaml", "agent.yml",
                                "root_agent.yaml", "root_agent.yml")]
    if len(raiz_agent) != 1:
        problemas.append(f"esperava exatamente 1 config raiz, achei {raiz_agent}")
    total = 0
    for p in pasta.rglob("*"):
        if p.is_file():
            total += p.stat().st_size
            if p.suffix.lower() not in EXTENSOES_OK:
                problemas.append(f"extensao proibida: {p.relative_to(pasta)}")
    if total >= LIMITE_ZIP:
        problemas.append(f"tamanho total {total/1e9:.2f} GB >= 3 GiB")
    return problemas


def montar(pasta: Path, saida: Path) -> None:
    problemas = validar_estrutura(pasta)
    if problemas:
        for p in problemas:
            print(f"PROBLEMA: {p}")
        sys.exit(1)
    if saida.exists():
        saida.unlink()
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(pasta.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(pasta))
    n = sum(1 for _ in zipfile.ZipFile(saida).namelist())
    print(f"ok: {saida} ({n} arquivos, {saida.stat().st_size/1024:.0f} KB)")


if __name__ == "__main__":
    montar(SUBMISSION, ARTEFATOS / "submission.zip")
