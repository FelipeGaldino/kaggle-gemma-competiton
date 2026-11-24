#!/usr/bin/env python3
"""Monta os submission.zip das variantes do experimento 05 (com adapters oficiais).

Valida cada variante antes de zipar (mesmas regras do 01):
  - um unico agent.yaml na raiz
  - extensoes permitidas (.yaml .yml .md .txt .py .json .safetensors)
  - tamanho total < 3 GiB
Saida: experimentos/comum/artefatos/submission_<variante>.zip

--gate cria symlinks das variantes em comum/artefatos/gate/variantes/
para o gate.py (A/B local) encontra-las pelo nome.

Uso:
  ./.venv/bin/python experimentos/05_adapter_oficial/scripts/montar_variantes.py
  ./.venv/bin/python experimentos/05_adapter_oficial/scripts/montar_variantes.py --gate
"""
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from config import ARTEFATOS, LIMITE_ZIP  # noqa: E402

EXPERIMENTO = Path(__file__).resolve().parents[1]
VARIANTES = EXPERIMENTO / "variantes"
GATE_VARIANTES = ARTEFATOS / "gate" / "variantes"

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


def tem_adapter(pasta: Path) -> bool:
    agent = next((p for p in pasta.glob("*.y*ml") if p.name in ("agent.yaml", "agent.yml")), None)
    if agent is None:
        return False
    return "adapter:" in agent.read_text()


def montar(nome: str, saida: Path) -> None:
    pasta = VARIANTES / nome
    if not pasta.is_dir():
        sys.exit(f"variante nao existe: {pasta}")
    problemas = validar_estrutura(pasta)
    if problemas:
        for p in problemas:
            print(f"PROBLEMA em {nome}: {p}")
        sys.exit(1)
    if not tem_adapter(pasta):
        print(f"AVISO em {nome}: agent.yaml sem 'adapter:' — a ideia deste experimento e USAR o LoRA oficial")
    if saida.exists():
        saida.unlink()
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(pasta.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(pasta))
    n = sum(1 for _ in zipfile.ZipFile(saida).namelist())
    tem_lora = any(i.filename.startswith("adapters/") for i in zipfile.ZipFile(saida).infolist())
    print(f"ok: {saida} ({n} arquivos, {saida.stat().st_size/1024:.0f} KB, adapters dentro: {tem_lora})")


def ligar_gate(nomes: list[str]) -> None:
    GATE_VARIANTES.mkdir(parents=True, exist_ok=True)
    for nome in nomes:
        alvo = GATE_VARIANTES / nome
        origem = VARIANTES / nome
        if alvo.is_symlink() or alvo.exists():
            alvo.unlink()
        alvo.symlink_to(origem, target_is_directory=True)
        print(f"gate: {alvo} -> {origem}")


if __name__ == "__main__":
    nomes = sorted(p.name for p in VARIANTES.iterdir() if p.is_dir())
    for nome in nomes:
        montar(nome, ARTEFATOS / f"submission_{nome}.zip")
    if "--gate" in sys.argv:
        ligar_gate(nomes)
