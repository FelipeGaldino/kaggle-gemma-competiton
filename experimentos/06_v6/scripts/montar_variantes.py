#!/usr/bin/env python3
"""Monta o submission.zip das variantes do experimento 06 (v6 — evolucao consolidada).

Regras de validacao (herdadas do 05 + aprendizados do forum):
  - um unico agent.yaml na raiz
  - extensoes permitidas (.yaml .yml .md .txt .py .json .safetensors)
  - tamanho total < 3 GiB
  - skills: nome kebab-case no SKILL.md (nao-kebab = 0.00 silencioso, forum 053),
    scripts so .py, toda skill declarada no agent.yaml precisa existir
  - adapters presentes (a ideia da linhagem e usar o LoRA oficial)

Saida: experimentos/comum/artefatos/submission_<variante>.zip
Opcional: --gate cria symlinks em comum/artefatos/gate/variantes/ para o gate.py.

Uso:
  ./.venv/bin/python experimentos/06_v6/scripts/montar_variantes.py [--gate]
"""
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from config import ARTEFATOS, LIMITE_ZIP  # noqa: E402

EXPERIMENTO = Path(__file__).resolve().parents[1]
VARIANTES = EXPERIMENTO / "variantes"
GATE_VARIANTES = ARTEFATOS / "gate" / "variantes"

EXTENSOES_OK = {".yaml", ".yml", ".md", ".txt", ".py", ".json", ".safetensors"}
KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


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


def validar_skills(pasta: Path) -> list[str]:
    problemas = []
    agent = next((p for p in pasta.glob("*.y*ml") if p.name in ("agent.yaml", "agent.yml")), None)
    if agent is None:
        return ["sem agent.yaml"]
    texto = agent.read_text()
    declaradas = re.findall(r"^\s*-\s+(skills/[\w\-./]+)", texto, flags=re.M)
    for caminho in declaradas:
        dir_skill = pasta / caminho
        if not dir_skill.is_dir():
            problemas.append(f"skill declarada nao existe: {caminho}")
            continue
        skill_md = dir_skill / "SKILL.md"
        if not skill_md.exists():
            problemas.append(f"skill sem SKILL.md: {caminho}")
            continue
        frente = skill_md.read_text().split("---")[1] if skill_md.read_text().startswith("---") else ""
        nome = next((l.split(":", 1)[1].strip() for l in frente.splitlines()
                     if l.lower().startswith("name:")), "")
        if not KEBAB.match(nome):
            problemas.append(f"nome de skill nao kebab-case: '{nome}' (forum 053: causa 0.00 silencioso)")
        for script in (dir_skill / "scripts").glob("*") if (dir_skill / "scripts").exists() else []:
            if script.suffix != ".py":
                problemas.append(f"script de skill nao e .py: {script.name}")
    return problemas


def montar(nome: str, saida: Path) -> None:
    pasta = VARIANTES / nome
    if not pasta.is_dir():
        sys.exit(f"variante nao existe: {pasta}")
    problemas = validar_estrutura(pasta) + validar_skills(pasta)
    if problemas:
        for p in problemas:
            print(f"PROBLEMA em {nome}: {p}")
        sys.exit(1)
    agent = next(pasta.glob("agent.y*ml")).read_text()
    if "adapter:" not in agent:
        print(f"AVISO em {nome}: agent.yaml sem 'adapter:' — a linhagem 06 usa o LoRA oficial")
    if saida.exists():
        saida.unlink()
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(pasta.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(pasta))
    n = sum(1 for _ in zipfile.ZipFile(saida).namelist())
    tem_lora = any(i.filename.startswith("adapters/") for i in zipfile.ZipFile(saida).infolist())
    tem_skill = any(i.filename.startswith("skills/") for i in zipfile.ZipFile(saida).infolist())
    print(f"ok: {saida} ({n} arquivos, {saida.stat().st_size/1024:.0f} KB, "
          f"adapters: {tem_lora}, skills: {tem_skill})")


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
