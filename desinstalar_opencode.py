#!/usr/bin/env python3
"""Desinstala o OpenCode por completo: encerra o app, remove pacote npm, binários, config, dados e cache.

Sem --apagar, só simula. Nunca toca o código-fonte em ~/Projetos/Repositorios.
Se o OpenCode estiver rodando, o script se destaca em segundo plano para não morrer
junto com o terminal e registra tudo em ~/.desinstalar_opencode.log.

Uso:
    python3 desinstalar_opencode.py                         # simula (seguro)
    python3 desinstalar_opencode.py --apagar                # derruba o app e apaga
    python3 desinstalar_opencode.py --apagar --cache        # + cache do npm
    python3 desinstalar_opencode.py --apagar --incluir-repo # + opencode.json do repo
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
PACOTE = "opencode-ai"
MARCADOR = "OPENCODE_DESINSTALAR_DETACHED"
LOG = HOME / ".desinstalar_opencode.log"

DIRETORIOS = [
    HOME / ".config/opencode",
    HOME / ".local/share/opencode",
    HOME / ".cache/opencode",
    HOME / ".opencode",
]

RC_FILES = [
    HOME / ".zshrc",
    HOME / ".zprofile",
    HOME / ".bashrc",
    HOME / ".bash_profile",
    HOME / ".profile",
    HOME / ".config/fish/config.fish",
]

PADROES_RC = [
    re.compile(r"^\s*#\s*opencode\s*$", re.I),
    re.compile(r"^\s*export\s+PATH=.*\.opencode/bin", re.I),
    re.compile(r"^\s*(set|setenv|fish_add_path)\s+PATH.*\.opencode/bin", re.I),
]


def tamanho_bytes(caminho: Path) -> int:
    if not caminho.exists():
        return 0
    return sum(f.stat().st_size for f in caminho.rglob("*") if f.is_file())


def formato(n: int) -> str:
    return f"{n / 1e9:.2f} GB" if n > 1e9 else f"{n / 1e6:.1f} MB"


def processos_opencode() -> list[tuple[int, str]]:
    r = subprocess.run(["pgrep", "-fl", "opencode"], capture_output=True, text=True)
    if r.returncode not in (0, 1):
        return []
    eu, pai = os.getpid(), os.getppid()
    resultados = []
    for linha in r.stdout.splitlines():
        partes = linha.strip().split(maxsplit=1)
        if len(partes) != 2 or not partes[0].isdigit():
            continue
        pid, cmd = int(partes[0]), partes[1]
        if pid in (eu, pai) or Path(__file__).name in cmd or "pgrep" in cmd:
            continue
        resultados.append((pid, cmd))
    return resultados


def destacar_se_necessario(apagar: bool) -> bool:
    if not apagar or os.environ.get(MARCADOR) or not processos_opencode():
        return False
    env = dict(os.environ)
    env[MARCADOR] = "1"
    with LOG.open("wb") as saida:
        subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]],
            stdin=subprocess.DEVNULL,
            stdout=saida,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
            env=env,
        )
    print("OpenCode ativo: continuo em segundo plano após encerrá-lo.")
    print(f"Log: {LOG}")
    return True


def derrubar_app(apagar: bool) -> None:
    processos = processos_opencode()
    if not processos:
        print("[ignorado] nenhum processo do OpenCode rodando")
        return
    if not apagar:
        for pid, cmd in processos:
            print(f"[simulado] kill -TERM {pid} — {cmd}")
        return
    for sinal in (signal.SIGTERM, signal.SIGKILL):
        for pid, _ in processos:
            try:
                os.kill(pid, sinal)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(1)
    print(f"[APAGADO] {len(processos)} processo(s) do OpenCode encerrado(s)")


def remover_pacote(apagar: bool) -> None:
    if not shutil.which("npm"):
        print("[ignorado] npm não encontrado no PATH")
        return
    verificacao = subprocess.run(
        ["npm", "ls", "-g", "--depth=0"], capture_output=True, text=True
    )
    if PACOTE not in verificacao.stdout:
        print(f"[ignorado] {PACOTE} não está instalado globalmente")
        return
    if apagar:
        r = subprocess.run(["npm", "uninstall", "-g", PACOTE], capture_output=True, text=True)
        if r.returncode != 0:
            print(f"[ERRO] npm uninstall falhou: {r.stderr.strip()}")
            return
        print(f"[APAGADO] pacote global {PACOTE}")
    else:
        print(f"[simulado] npm uninstall -g {PACOTE}")


def limpar_rc(apagar: bool) -> None:
    for rc in RC_FILES:
        if not rc.exists():
            continue
        try:
            linhas = rc.read_text(encoding="utf-8").splitlines(keepends=True)
        except (OSError, UnicodeDecodeError):
            print(f"[ignorado] não foi possível ler {rc}")
            continue
        mantidas = [l for l in linhas if not any(p.match(l.rstrip("\r\n")) for p in PADROES_RC)]
        removidas = len(linhas) - len(mantidas)
        if not removidas:
            continue
        if apagar:
            try:
                rc.write_text("".join(mantidas), encoding="utf-8")
                print(f"[APAGADO] {removidas} linha(s) de {rc}")
            except OSError as e:
                print(f"[ERRO] {rc}: {e}")
        else:
            print(f"[simulado] remover {removidas} linha(s) de {rc}")


def limpar_cache(apagar: bool) -> None:
    if not shutil.which("npm"):
        return
    if apagar:
        r = subprocess.run(["npm", "cache", "clean", "--force"], capture_output=True, text=True)
        print("[APAGADO] cache do npm" if r.returncode == 0 else f"[ERRO] {r.stderr.strip()}")
    else:
        print("[simulado] npm cache clean --force (apaga o cache de TODOS os pacotes)")


def limpar_repo(apagar: bool) -> None:
    raiz = Path(__file__).resolve().parent
    for nome in ("opencode.json", "opencode.jsonc"):
        alvo = raiz / nome
        if not alvo.exists():
            continue
        if apagar:
            alvo.unlink()
            print(f"[APAGADO] {alvo} (arquivo versionado — commite a remoção)")
        else:
            print(f"[simulado] apagar {alvo}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Desinstala o OpenCode completamente")
    parser.add_argument("--apagar", action="store_true", help="derruba o app e apaga de verdade")
    parser.add_argument("--cache", action="store_true", help="limpa também o cache do npm")
    parser.add_argument("--incluir-repo", action="store_true", help="apaga opencode.json/jsonc do repo")
    args = parser.parse_args()

    if destacar_se_necessario(args.apagar):
        return

    print("=" * 66)
    print("DESINSTALAR OPENCODE — app · pacote npm · config · dados · cache")
    print("=" * 66)
    print("Código-fonte em ~/Projetos/Repositorios NÃO é tocado.\n")

    print("--- aplicação ---")
    derrubar_app(args.apagar)
    print()

    total = 0
    remover_pacote(args.apagar)

    print("--- arquivos e diretórios ---")
    for caminho in DIRETORIOS:
        n = tamanho_bytes(caminho)
        total += n
        if not caminho.exists():
            print(f"[ignorado] {caminho} (não existe)")
        elif args.apagar:
            if caminho.is_dir():
                shutil.rmtree(caminho, ignore_errors=True)
            else:
                caminho.unlink(missing_ok=True)
            print(f"[APAGADO] {caminho} ({formato(n)})")
        else:
            print(f"[simulado] apagar {caminho} ({formato(n)})")
    print()

    print("--- shell rc ---")
    limpar_rc(args.apagar)
    print()

    if args.incluir_repo:
        print("--- repo ---")
        limpar_repo(args.apagar)
        print()

    if args.cache:
        print("--- cache do npm ---")
        limpar_cache(args.apagar)
        print()

    if args.apagar:
        print(f"PRONTO. {formato(total)} liberados.")
        print("Reinicie o terminal: exec zsh")
    else:
        print(f"SIMULAÇÃO — nada foi tocado. Total a liberar: {formato(total)}")
        print(f"Para apagar de verdade: python3 {Path(__file__).name} --apagar")


if __name__ == "__main__":
    main()
