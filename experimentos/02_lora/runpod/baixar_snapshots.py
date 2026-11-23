#!/usr/bin/env python3
"""Baixa no pod apenas os snapshots listados em runpod/snapshots_lista.txt."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DADOS = ROOT / "experimentos" / "comum" / "dados"
SNAPS = DADOS / "snapshots"
LISTA = Path(__file__).resolve().parent / "snapshots_lista.txt"
COMP = "gemma-4-developer-agent"

# lista oficial de tamanhos (baixada pelo competidor)
TAMANHOS = {}
lista_json = ROOT / "experimentos" / "comum" / "artefatos" / "lista_arquivos.json"
if lista_json.exists():
    for f in json.loads(lista_json.read_text()):
        TAMANHOS[f["name"]] = f["totalBytes"]


def token() -> str:
    # 1) access token salvo (formato novo da API do Kaggle)
    arq = Path.home() / ".kaggle" / "access_token"
    if arq.exists():
        tk = arq.read_text().strip()
        if tk:
            return tk
    # 2) CLI
    out = subprocess.run(["kaggle", "auth", "print-access-token"],
                         capture_output=True, text=True).stdout.strip()
    if out:
        return out.splitlines()[-1]
    # 3) fallback (chave antiga)
    return os.environ.get("KAGGLE_KEY", "")


def baixar(nome: str, tk: str) -> None:
    destino = DADOS / nome
    destino.parent.mkdir(parents=True, exist_ok=True)
    if destino.exists() and destino.stat().st_size > 0:
        if not TAMANHOS or destino.stat().st_size == TAMANHOS.get(nome, -1):
            print("ok (ja tinha)", nome)
            return
    url = f"https://www.kaggle.com/api/v1/competitions/data/download/{COMP}/{nome}"
    tmp = Path(str(destino) + ".part")
    r = subprocess.run(["curl", "-sL", "-H", f"Authorization: Bearer {tk}",
                        "-o", str(tmp), url])
    if r.returncode != 0 or not tmp.exists():
        sys.exit(f"falha ao baixar {nome}")
    cab = tmp.read_bytes()[:200]
    if b"error" in cab and TAMANHOS.get(nome, 0) > 1000:
        sys.exit(f"erro da API em {nome}: {cab[:120]}")
    tmp.rename(destino)
    print("ok", nome, destino.stat().st_size)


def main() -> None:
    ids = [l.strip() for l in LISTA.read_text().splitlines() if l.strip()]
    tk = token()
    if not tk:
        sys.exit("sem KAGGLE_KEY/token")
    for tid in ids:
        baixar(f"snapshots/{tid}.tgz", tk)
    # tasks.jsonl (pequeno) se ainda nao existir
    if not (DADOS / "tasks.jsonl").exists():
        baixar("tasks.jsonl", tk)
    print(f"snapshots prontos: {len(list(SNAPS.glob('*.tgz')))}")


if __name__ == "__main__":
    main()
