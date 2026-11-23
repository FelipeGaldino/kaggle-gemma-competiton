#!/usr/bin/env python3
"""Baixa os dados da competicao Gemma 4 Developer Agent do Kaggle.

Uso:
   python experimentos/comum/src/baixar_dados.py                 # baixa tudo, MENOS snapshots/
   python experimentos/comum/src/baixar_dados.py --so <filtro>   # baixa so arquivos que contem <filtro>
   python experimentos/comum/src/baixar_dados.py --tudo          # inclui snapshots/ (21.5 GB)
   python experimentos/comum/src/baixar_dados.py --um <nome>     # baixa um arquivo exato

Retoma de onde parou: arquivos ja baixados com tamanho certo sao pulados.
"""
import json
import subprocess
import sys
from pathlib import Path

def _achar_raiz() -> Path:
    p = Path(__file__).resolve()
    for pai in (p, *p.parents):
        if (pai / "config.py").exists():
            return pai
    raise RuntimeError("raiz do projeto (config.py) nao encontrada")


ROOT = _achar_raiz()
DADOS = ROOT / "experimentos" / "comum" / "dados"
LISTA = ROOT / "experimentos" / "comum" / "artefatos" / "lista_arquivos.json"
COMP = "gemma-4-developer-agent"
URL_BASE = f"https://www.kaggle.com/api/v1/competitions/data/download/{COMP}"


def token():
    out = subprocess.run(
        ["kaggle", "auth", "print-access-token"],
        capture_output=True, text=True,
    ).stdout.strip().splitlines()[-1]
    return out


def baixar(nome, tamanho, tk):
    destino = DADOS / nome
    destino.parent.mkdir(parents=True, exist_ok=True)
    if destino.exists() and destino.stat().st_size == tamanho:
        return "ok (ja tinha)"
    url = f"{URL_BASE}/{nome}"
    r = subprocess.run(
        ["curl", "-sL", "-H", f"Authorization: Bearer {tk}",
         "-o", str(destino) + ".part", url],
        capture_output=True, text=True,
    )
    parte = Path(str(destino) + ".part")
    if r.returncode != 0 or not parte.exists():
        return f"ERRO: {r.stderr[:100]}"
    # o Kaggle devolve JSON de erro quando falha
    cab = parte.read_bytes()[:200]
    if b"error" in cab and tamanho > 1000:
        return f"ERRO API: {cab[:120]}"
    parte.rename(destino)
    real = destino.stat().st_size
    return "ok" if real == tamanho else f"ok (tamanho difere: {real} vs {tamanho})"


def main():
    args = sys.argv[1:]
    incluir_snapshots = "--tudo" in args
    filtro = args[args.index("--so") + 1] if "--so" in args else None
    um = args[args.index("--um") + 1] if "--um" in args else None

    arquivos = json.loads(LISTA.read_text())
    tk = token()

    for f in arquivos:
        nome, tam = f["name"], f["totalBytes"]
        if um:
            if nome != um:
                continue
        else:
            if not incluir_snapshots and nome.startswith("snapshots/"):
                continue
            if filtro and filtro not in nome:
                continue
        status = baixar(nome, tam, tk)
        print(f"{status:28s} {nome}")
        if status.startswith("ERRO"):
            print("pare na primeira falha para nao desperdicar quota")
            sys.exit(1)


if __name__ == "__main__":
    main()
