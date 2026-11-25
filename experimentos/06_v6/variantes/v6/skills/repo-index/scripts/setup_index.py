"""repo-index setup: instala o indexador em .git/agent/index.py e constroi o indice SQLite.

Rode uma vez, sem argumentos (via run_skill_script). Depois o agente consulta com:
    python3 .git/agent/index.py query "keyword1 keyword2"

O repositorio e /workspace no sandbox Docker, mas um diretorio temporario no sandbox
subprocess que o Kaggle usa; o ADK roda skill scripts apos chdir para uma copia
temporaria da skill. O repositorio e procurado em vez de assumir /workspace
(mesmo padrao do robust-edit).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path("scripts")  # ADK materializa os scripts/ da skill no diretorio corrente


def find_workspace() -> Path | None:
    """Primeiro repositorio git entre: /workspace, cwd original do ADK, cwd do processo pai, cwd."""
    candidates: list[Path] = [Path("/workspace")]
    frame = sys._getframe()
    while frame is not None:  # o wrapper de skill do ADK guarda o cwd original em _orig_cwd
        if "_orig_cwd" in frame.f_locals:
            candidates.append(Path(frame.f_locals["_orig_cwd"]))
            break
        frame = frame.f_back
    try:
        candidates.append(Path(os.readlink(f"/proc/{os.getppid()}/cwd")))
    except OSError:
        pass
    candidates.append(Path.cwd())
    for cand in candidates:
        try:
            if (cand / ".git").exists() and cand.is_dir():
                return cand
        except OSError:
            continue
    return None


def main() -> None:
    repo = find_workspace()
    if repo is None:
        print("SETUP INDEX: repositorio nao encontrado (sem .git); agente segue sem indice.")
        return
    alvo_dir = repo / ".git" / "agent"
    alvo_dir.mkdir(parents=True, exist_ok=True)
    origem = HERE / "index.py"
    if not origem.exists():  # fallback quando o script roda fora da materializacao da skill
        origem = Path(__file__).resolve().parent / "index.py"
    destino = alvo_dir / "index.py"
    shutil.copy(origem, destino)
    inicio = time.time()
    proc = subprocess.run(
        [sys.executable, str(destino), "build"],
        cwd=repo, capture_output=True, text=True, timeout=120,
    )
    decorrido = time.time() - inicio
    saida = (proc.stdout or proc.stderr or "").strip().splitlines()
    resumo = saida[-1] if saida else f"exit={proc.returncode}"
    print(f"SETUP INDEX ({decorrido:.1f}s): {resumo}")
    print("Consultas: python3 .git/agent/index.py query \"keywords\"")


if __name__ == "__main__":
    main()
