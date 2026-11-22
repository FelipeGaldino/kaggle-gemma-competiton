#!/usr/bin/env python3
"""Experimento: OpenCode como HARNESS alternativo para resolver as tarefas SWE.

Compara com a submissao ADK: extrai o snapshot da tarefa, roda o OpenCode
headless (com o Gemma 4 31B real via proxy do AI Studio) dentro do workspace,
coleta o git diff como patch e verifica com os testes do test_patch oficial.

Saidas por tarefa em artefatos/opencode/<task>/:
    workspace/   repo extraido (com as edicoes do agente)
    patch.diff   patch do agente (git diff)
    resultado.json  patch, testes novos, pass/fail, tempo

Uso:
    ./.venv/bin/python experimentos/opencode_teste.py                  # todas com snapshot
    ./.venv/bin/python experimentos/opencode_teste.py requests_6592    # tarefas especificas
    ./.venv/bin/python experimentos/opencode_teste.py --minutos 15 --porta 8139
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from verificar_patch import verificar as verificar_swe  # noqa: E402

BASE = ROOT / "artefatos" / "opencode"
SNAPSHOTS = ROOT / "dados" / "snapshots"
PY = str(ROOT / ".venv" / "bin" / "python")

MODELO_OPENCODE = "studio/gemma31b"  # o proxy reescreve para google/gemma-4-31b-it

OP_BIN = "/root/.opencode/bin/opencode"
if not Path(OP_BIN).exists():
    OP_BIN = "/workspace/.opencode/bin/opencode"
if not Path(OP_BIN).exists():
    OP_BIN = "opencode"

PROMPT_PLANTILA = """You are an autonomous software engineer fixing a real GitHub issue in the Python repository located at the CURRENT DIRECTORY (your working directory). Work directly here.

## Problem statement
{problema}

## Hints
{hints}

## Rules
- Fix the issue by editing implementation source files. NEVER modify test files (tests/ or test_*.py).
- Keep the change minimal and focused, matching the repository's style.
- Do not create scratch files in the repo; use /tmp if you need to test something.
- When done, briefly summarize the root cause and the fix (2-3 lines).
"""


def carregar_tarefas(pedidas: list[str]) -> list[dict]:
    """Carrega as tarefas pedidas que tenham snapshot local."""
    com_snapshot = {p.stem for p in SNAPSHOTS.glob("*.tgz")}
    tarefas = []
    for linha in (ROOT / "dados" / "tasks.jsonl").read_text().splitlines():
        d = json.loads(linha)
        if d["instance_id"] in com_snapshot and (not pedidas or d["instance_id"] in pedidas):
            tarefas.append(d)
    return tarefas


def extrair_snapshot(task_id: str, pasta: Path) -> Path:
    """Extrai o snapshot tgz para pasta/workspace."""
    workspace = pasta / "workspace"
    if workspace.exists():
        subprocess.run(["rm", "-rf", str(workspace)], check=True)
    workspace.mkdir(parents=True)
    with tarfile.open(SNAPSHOTS / f"{task_id}.tgz") as tar:
        # seguridad: extrai membros sem caminho absoluto
        tar.extractall(workspace, filter="data")
    return workspace


def escrever_config_opencode(workspace: Path, porta: int, local: bool = False,
                            base_url: str | None = None) -> None:
    """Config do OpenCode dentro do workspace: provider custom + permissoes allow."""
    if base_url:
        base = base_url
        provider = "local"
        model_id = "gemma"
        model_name = "Gemma (vLLM local)"
        api_key = "none"
    elif local:
        base = "http://localhost:11434/v1"
        provider = "studio"
        model_id = "gemma-local"
        model_name = "Gemma 4 local (Ollama)"
        api_key = "ollama"
    else:
        base = f"http://127.0.0.1:{porta}/v1"
        provider = "studio"
        model_id = "gemma31b"
        model_name = "Gemma 4 31B (via proxy)"
        api_key = "via-proxy"
    cfg = {
        "$schema": "https://opencode.ai/config.json",
        "provider": {
            provider: {
                "npm": "@ai-sdk/openai-compatible",
                "name": model_name,
                "options": {
                    "baseURL": base,
                    "apiKey": api_key,
                },
                "models": {
                    model_id: {
                        "name": model_name,
                        "limit": {"context": 131072, "output": 8192},
                    },
                    # adapter LoRA servido pelo vLLM (--lora-modules main_lora=...)
                    "main_lora": {
                        "name": "Gemma + LoRA",
                        "limit": {"context": 131072, "output": 8192},
                    },
                },
            }
        },
        "permission": {
            "edit": "allow",
            "bash": "allow",
            "webfetch": "allow",
        },
    }
    (workspace / "opencode.json").write_text(json.dumps(cfg, indent=2))


def extrair_nomes_testes(test_patch: str) -> list[str]:
    """Nomes de funcoes test_* adicionadas OU MODIFICADAS pelo test_patch."""
    nomes = set()
    for linha in test_patch.splitlines():
        m = re.match(r"^(?:[+\- ]|@@).*?def (test_\w+)", linha)
        if m:
            nomes.add(m.group(1))
    return sorted(nomes)


def arquivos_do_patch(patch: str) -> list[str]:
    """Arquivos tocados por um diff unificado."""
    return sorted(set(re.findall(r"^\+\+\+ b/(.+)$", patch, re.MULTILINE)))


def criar_venv(repo: str, workspace: Path, pasta_task: Path) -> Path | None:
    """Cria venv por tarefa com o repo instalado + pytest."""
    venv = pasta_task / "venv"
    if venv.exists():
        return venv
    print(f"    criando venv para {repo}...")
    r = subprocess.run([sys.executable, "-m", "venv", str(venv)], capture_output=True, text=True)
    if r.returncode != 0:
        print(f"    falha ao criar venv: {r.stderr[:200]}")
        return None
    pip = str(venv / "bin" / "pip")
    for cmd in ([pip, "install", "--quiet", "--upgrade", "pip"], [pip, "install", "--quiet", "pytest"]):
        subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    r = subprocess.run([pip, "install", "--quiet", "-e", str(workspace)],
                       capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        print(f"    falha ao instalar repo: {r.stderr[-300:]}")
        return None
    return venv


def aplicar_patch(repo: Path, patch: str) -> tuple[bool, str]:
    """Aplica um diff com a pipeline robusta do harness (newline final + fallbacks)."""
    if not patch.strip():
        return False, "patch vazio"
    r = subprocess.run(["git", "apply", "-p1"], input=patch, cwd=repo,
                       capture_output=True, text=True)
    if r.returncode == 0:
        return True, "git apply"
    # datasets as vezes truncam o newline final
    r = subprocess.run(["git", "apply", "-p1"], input=patch + "\n", cwd=repo,
                       capture_output=True, text=True)
    if r.returncode == 0:
        return True, "git apply + newline"
    r = subprocess.run(["patch", "-p1", "--batch", "--forward"], input=patch, cwd=repo,
                       capture_output=True, text=True)
    if r.returncode == 0:
        return True, "patch classico"
    return False, (r.stderr or r.stdout or "falhou")[:300]


def verificar(workspace: Path, test_patch: str, nomes_testes: list[str]) -> dict:
    """Aplica o test_patch e roda os testes novos; devolve resultado."""
    res: dict = {"testes": nomes_testes, "aplicou_test_patch": False, "pytest_ok": None, "pytest_saida": ""}
    if not nomes_testes:
        return res
    ok, metodo = aplicar_patch(workspace, test_patch)
    if not ok:
        res["pytest_saida"] = f"test_patch nao aplicou ({metodo})"
        return res
    res["aplicou_test_patch"] = True
    print(f"    test_patch aplicado via {metodo}")
    # acha o venv da tarefa (criado antes em pasta_task/venv)
    venv_py = workspace.parent / "venv" / "bin" / "python"
    if not venv_py.exists():
        res["pytest_saida"] = "venv nao encontrado"
        return res
    arquivos = arquivos_do_patch(test_patch)
    cmd = [str(venv_py), "-m", "pytest", *arquivos, "-k", " or ".join(nomes_testes), "-q", "--no-header"]
    r = subprocess.run(cmd, cwd=workspace, capture_output=True, text=True, timeout=600)
    res["pytest_ok"] = r.returncode == 0
    res["pytest_saida"] = (r.stdout + r.stderr)[-1500:]
    return res


def rodar_tarefa(tarefa: dict, porta: int, minutos: float, local: bool = False,
                 base_url: str | None = None) -> dict:
    """Fluxo completo para uma tarefa: extrair, rodar opencode, diff, verificar."""
    task_id = tarefa["instance_id"]
    pasta = BASE / task_id
    pasta.mkdir(parents=True, exist_ok=True)
    print(f"\n=== {task_id} ({tarefa['repo']}) ===")

    workspace = extrair_snapshot(task_id, pasta)
    escrever_config_opencode(workspace, porta, local=local, base_url=base_url)

    prompt = PROMPT_PLANTILA.format(
        problema=tarefa["problem_statement"].strip(),
        hints=(tarefa.get("hints_text") or "").strip() or "(no hints)",
    )

    inicio = time.time()
    prompt = prompt.replace("'", "'\\''")
    sessao_arq = pasta / "session.jsonl"
    cmd = ["bash", "-c",
           f"{OP_BIN} run --format json --model {MODELO_OPENCODE} --auto --title 'swe-{task_id}' '{prompt}'"]
    print(f"    rodando opencode (ate {minutos:.0f} min)...")
    stdout_completo = ""
    try:
        r = subprocess.run(cmd, cwd=workspace, capture_output=True, text=True,
                           timeout=minutos * 60)
        stdout_completo = r.stdout or ""
        sessao_arq.write_text(stdout_completo)
        saida = r.stdout[-2000:]
        erro = r.stderr[-500:] if r.returncode != 0 else ""
    except subprocess.TimeoutExpired as e:
        out = e.stdout
        if isinstance(out, bytes):
            out = out.decode(errors="replace")
        stdout_completo = out or ""
        sessao_arq.write_text(stdout_completo)
        saida = stdout_completo[-1000:]
        erro = "TIMEOUT do opencode"
    duracao = time.time() - inicio

    # patch = git diff (testes nunca devem aparecer; se aparecer, marca)
    rdiff = subprocess.run(["git", "diff"], cwd=workspace, capture_output=True, text=True)
    patch = rdiff.stdout
    (pasta / "patch.diff").write_text(patch)
    tocou_testes = bool(re.search(r"^diff --git a/(tests?/|.*test_)", patch, re.MULTILINE))

    # verificacao robusta (baseline vs patch, estilo SWE-Bench)
    nomes_testes = extrair_nomes_testes(tarefa.get("test_patch", ""))
    if patch.strip():
        print("    verificando patch (baseline + patch)...")
        verif = verificar_swe(SNAPSHOTS / f"{task_id}.tgz", tarefa.get("test_patch", ""), patch)
    else:
        verif = {"resolved": False, "erro": "sem patch", "fail_to_pass": [], "regressoes": []}

    resultado = {
        "task": task_id,
        "repo": tarefa["repo"],
        "duracao_s": round(duracao, 1),
        "patch_bytes": len(patch.encode()),
        "tocou_testes": tocou_testes,
        "opencode_erro": erro or None,
        "opencode_saida_final": saida[-400:],
        "testes": nomes_testes,
        "pytest_ok": verif.get("resolved"),
        "fail_to_pass": verif.get("fail_to_pass", []),
        "regressoes": verif.get("regressoes", []),
        "verificacao_erro": verif.get("erro"),
    }
    (pasta / "resultado.json").write_text(json.dumps(resultado, indent=2, ensure_ascii=False))
    status = ("✓ PASSOU" if verif.get("resolved") else
              "✗ falhou nos testes" if patch.strip() else "✗ sem patch")
    print(f"    {status} | patch={resultado['patch_bytes']}B | {duracao:.0f}s | "
          f"f2p={len(resultado['fail_to_pass'])} regressoes={len(resultado['regressoes'])}")
    return resultado


def main() -> None:
    global MODELO_OPENCODE
    parser = argparse.ArgumentParser(description="OpenCode como harness para as tarefas SWE")
    parser.add_argument("tarefas", nargs="*", help="task_ids (com snapshot local)")
    parser.add_argument("--minutos", type=float, default=15, help="tempo maximo do opencode por tarefa")
    parser.add_argument("--porta", type=int, default=8139, help="porta do proxy local")
    parser.add_argument("--destino", choices=["studio", "openrouter"], default="openrouter")
    parser.add_argument("--modelo", default=None, help="provider/modelo para o opencode")
    parser.add_argument("--local", action="store_true",
                        help="usa Ollama local (localhost:11434) em vez do proxy do AI Studio")
    parser.add_argument("--base-url", default=None,
                        help="endpoint OpenAI-compativel (ex.: vLLM http://127.0.0.1:8000/v1)")
    args = parser.parse_args()
    if args.modelo:
        MODELO_OPENCODE = args.modelo
    elif args.base_url:
        MODELO_OPENCODE = "local/gemma"

    tarefas = carregar_tarefas(args.tarefas)
    if not tarefas:
        raise SystemExit("Nenhuma tarefa com snapshot encontrada.")
    print(f"Tarefas para o OpenCode: {[t['instance_id'] for t in tarefas]}")

    proxy = None
    if not args.local and not args.base_url:
        sys.path.insert(0, str(ROOT / "experimentos"))
        from avaliar_local import iniciar_proxy  # reutiliza o mesmo proxy
        proxy = iniciar_proxy(args.porta, destino=args.destino)
    resultados = []
    try:
        for t in tarefas:
            try:
                resultados.append(rodar_tarefa(t, args.porta, args.minutos,
                                               local=args.local, base_url=args.base_url))
            except Exception as e:  # noqa: BLE001
                print(f"    ERRO inesperado: {e}")
    finally:
        if proxy:
            proxy.terminate()
        print("Proxy encerrado." if proxy else "Modo local: sem proxy.")

    # resumo
    ok = [r for r in resultados if r.get("pytest_ok")]
    print("\n" + "=" * 60)
    print(f"OPENCODE: {len(ok)}/{len(resultados)} tarefas resolvidas")
    for r in resultados:
        marca = "✓" if r.get("pytest_ok") else "✗"
        print(f"  {marca} {r['task']}: patch={r['patch_bytes']}B, {r['duracao_s']}s")
    print("=" * 60)
    (BASE / "resumo.json").write_text(json.dumps(resultados, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
