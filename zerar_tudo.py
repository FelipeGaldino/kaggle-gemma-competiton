#!/usr/bin/env python3
"""Zera TUDO: OpenCode, Claude Code, Codex, Órbita, Fefito e dados do weak-code.

SEM BACKUP — o que entra aqui some de verdade (opção sua).

  opencode  ~/.local/share/opencode + ~/.config/opencode + ~/.opencode
  claude    ~/.claude + ~/.claude.json
  codex     ~/.codex
  orbita    ~/.orbita (banco do produto Órbita)
  fefito    ~/.fefito + ~/.claude/CLAUDE.md
  weakcode  pastas .weak-code dentro dos seus repos

NUNCA toca:
  ~/Projetos/Repositorios/**  — TODO o seu código-fonte fica intacto.

REGRAS:
  1. FECHE o OpenCode, o Claude Code e o Codex antes de --apagar
     (o banco DESTA conversa está entre os apagados!).
  2. Sem --apagar, só simula.
  3. Os logins (deepseek, codex) serão perdidos — você refaz depois.

Uso:
    python3 zerar_tudo.py                 # simula (seguro)
    python3 zerar_tudo.py --apagar        # apaga TUDO (feche os apps antes!)
    python3 zerar_tudo.py --apagar --so opencode,codex   # só algumas famílias
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

HOME = Path.home()

FAMILIAS: dict[str, list[tuple[Path, str]]] = {
    "opencode": [
        (HOME / ".local/share/opencode", "conversas de todos os projetos, snapshots, logs"),
        (HOME / ".config/opencode", "config global, plugins swe-kit/text-work, 34 skills, MCPs"),
        (HOME / ".opencode", "instalação inteira: binário + dependências"),
    ],
    "claude": [
        (HOME / ".claude", "histórico de sessões, downloads, plugins, skills, CLAUDE.md"),
        (HOME / ".claude.json", "configuração do Claude Code"),
    ],
    "codex": [
        (HOME / ".codex", "pacotes, sessões, logs, cache, histórico de threads"),
    ],
    "orbita": [
        (HOME / ".orbita", "banco do produto Órbita: mapas e projetos mapeados"),
    ],
    "fefito": [
        (HOME / ".fefito", "memória (MEMORY.md), control.py, chaves web do produto Fefito"),
    ],
    "weakcode": [
        (HOME / "Projetos/Repositorios/dirk-engine/.weak-code", "auditorias do weak-code no dirk-engine"),
        (HOME / "Projetos/Repositorios/lab-dirk/.weak-code", "auditorias do weak-code no lab-dirk"),
    ],
}


def apps_rodando() -> list[str]:
    vivos = []
    for binario, nome in [
        (HOME / ".opencode/bin/opencode", "opencode"),
        ("/usr/local/bin/claude", "claude"),
        (HOME / ".claude/local/claude", "claude"),
        ("codex", "codex"),
    ]:
        r = subprocess.run(["pgrep", "-f", str(binario)], capture_output=True)
        if r.returncode == 0:
            vivos.append(nome)
    return vivos


def tamanho_bytes(caminho: Path) -> int:
    if not caminho.exists():
        return 0
    return sum(f.stat().st_size for f in caminho.rglob("*") if f.is_file())


def formato(n: int) -> str:
    return f"{n / 1e9:.2f} GB" if n > 1e9 else f"{n / 1e6:.1f} MB"


def main() -> None:
    parser = argparse.ArgumentParser(description="Zera TODOS os assistentes de IA")
    parser.add_argument("--apagar", action="store_true", help="apaga de verdade (feche os apps antes!)")
    parser.add_argument("--so", help="soma de famílias separadas por vírgula (ex.: opencode,codex)")
    args = parser.parse_args()

    fam = args.so.split(",") if args.so else list(FAMILIAS)
    desconhecidas = [f for f in fam if f not in FAMILIAS]
    if desconhecidas:
        print(f"famílias desconhecidas: {desconhecidas} — válidas: {list(FAMILIAS)}")
        sys.exit(1)

    print("=" * 66)
    print("ZERAR TUDO — OpenCode · Claude Code · Codex · Órbita · Fefito · weak-code")
    print("=" * 66)
    print("SEM BACKUP — o que apagar aqui some de verdade (sua opção).\n")
    print(f"Seu código-fonte em ~/Projetos/Repositorios NÃO é tocado.\n")

    if args.apagar:
        vivos = apps_rodando()
        if vivos:
            print(f"ABORTADO: ainda rodando: {', '.join(vivos)}.")
            print("Feche-os e rode de novo (o banco desta conversa seria apagado).")
            sys.exit(1)

    total = 0
    for familia in fam:
        print(f"--- {familia} ---")
        for caminho, descricao in FAMILIAS[familia]:
            n = tamanho_bytes(caminho)
            total += n
            if args.apagar:
                if caminho.exists():
                    if caminho.is_dir():
                        shutil.rmtree(caminho, ignore_errors=True)
                    else:
                        caminho.unlink(missing_ok=True)
                    print(f"[APAGADO] {caminho} ({formato(n)}) — {descricao}")
                else:
                    print(f"[ignorado] {caminho} (não existe)")
            else:
                print(f"[simulado] apagaria {caminho} ({formato(n)}) — {descricao}")
        print()

    if args.apagar:
        print(f"PRONTO. {formato(total)} liberados.")
        print("\nReinstalar o OpenCode do zero:")
        print("  curl -fsSL https://opencode.ai/install | bash")
        print("Depois: rode `opencode` no terminal — novinho, sem nada.")
        print("Os logins (deepseek, codex) foram perdidos — refaça quando usar.")
    else:
        print(f"SIMULAÇÃO — nada foi tocado. Total a liberar: {formato(total)}")
        print("Para apagar de verdade (feche o OpenCode/Claude/Codex antes):")
        print(f"  python3 {Path(__file__).name} --apagar")
        print("Só algumas famílias:  python3 zerar_tudo.py --apagar --so opencode,codex")


if __name__ == "__main__":
    main()
