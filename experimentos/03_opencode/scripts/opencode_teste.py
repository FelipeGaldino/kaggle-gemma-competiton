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
    ./.venv/bin/python experimentos/03_opencode/scripts/opencode_teste.py                  # todas com snapshot
    ./.venv/bin/python experimentos/03_opencode/scripts/opencode_teste.py requests_6592    # tarefas especificas
    ./.venv/bin/python experimentos/03_opencode/scripts/opencode_teste.py --minutos 15 --porta 8139
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tarfile
import time
from pathlib import Path

def _achar_raiz() -> Path:
    p = Path(__file__).resolve()
    for pai in (p, *p.parents):
        if (pai / "config.py").exists():
            return pai
    raise RuntimeError("raiz do projeto (config.py) nao encontrada")


ROOT = _achar_raiz()
COMUM = ROOT / "experimentos" / "comum"
sys.path.insert(0, str(COMUM / "src"))

from verificar_patch import verificar as verificar_swe  # noqa: E402

BASE = COMUM / "artefatos" / "opencode"
SNAPSHOTS = COMUM / "dados" / "snapshots"
PY = str(ROOT / ".venv" / "bin" / "python")

MODELO_OPENCODE = "studio/gemma31b"  # o proxy reescreve para google/gemma-4-31b-it

OP_BIN = str(ROOT / "experimentos" / "03_opencode" / "bin" / "opencode-swe")
if not Path(OP_BIN).exists():
    OP_BIN = "/root/.opencode/bin/opencode"
if not Path(OP_BIN).exists():
    OP_BIN = "/workspace/.opencode/bin/opencode"
if not Path(OP_BIN).exists():
    OP_BIN = "opencode"

PROMPT_PLANTILA = """You are an autonomous software engineer fixing a real GitHub issue in the Python repository located at the CURRENT DIRECTORY (your working directory). Work directly here; there is no human to answer questions.

## Problem statement
{problema}

## Hints
{hints}

## Workflow & Hard Rules
1. **Locate**: use `grep` / `glob` or `git grep -n -F` via `shell` to pinpoint the implementation file and symbol.
2. **Read**: read the target function/class and any relevant existing unit test (read-only) to confirm contracts and edge cases.
3. **Edit minimally**: apply a surgical fix to library implementation source files using `edit`.
   - NEVER modify, add, or delete test files (`tests/`, `test/`, `test_*.py`, `*_test.py`) or runner configs (`conftest.py`, `pytest.ini`, `tox.ini`).
   - Do not create scratch files in the repository; put reproductions in `/tmp/repro.py` via `shell`.
4. **Verify**: run `python3 -m py_compile <changed_files>` AND one targeted test (`timeout 90 python3 -m pytest <test_file> -k <keyword> -x -q`) when available.
5. **Diff check**: run `git diff --stat` and `git diff` to ensure every requirement in the issue is satisfied cleanly, then summarize root cause + fix in 3 lines.

## NEVER give up
- NEVER stop with "due to budget constraints I cannot implement" — a partial fix in the right file still scores.
- NEVER stop after analysis: only code in the final diff scores. If unsure, make the minimal edit you believe in and finish.
- Implement EVERY behavior the issue names (write a mental checklist and check `git diff` against it).
"""


def carregar_tarefas(pedidas: list[str]) -> list[dict]:
    """Carrega as tarefas pedidas que tenham snapshot local."""
    com_snapshot = {p.stem for p in SNAPSHOTS.glob("*.tgz")}
    tarefas = []
    for linha in (COMUM / "dados" / "tasks.jsonl").read_text().splitlines():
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
    zai_key = os.environ.get("SWE_RUN_ZAI_KEY")
    if zai_key:
        # GLM via API do Z.ai coding plan (provider declarado no config porque o
        # catalogo models.dev nao carrega nas homes isoladas dos runs)
        base = "https://api.z.ai/api/coding/paas/v4"
        provider = "zcoding"
        model_id = os.environ.get("SWE_RUN_ZAI_MODEL", "glm-5.3-flash")
        model_name = f"GLM ({model_id})"
        api_key = zai_key
    elif base_url:
        base = base_url
        provider = "local"
        # id do modelo no endpoint OpenAI-compativel (ex.: ollama) — configuravel
        # por env para testar modelos diferentes sem tocar no codigo
        model_id = os.environ.get("SWE_RUN_LOCAL_MODEL", "gemma")
        model_name = f"Local ({model_id})"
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


def diff_sem_testes(workspace: Path) -> str:
    """git diff apenas de codigo-fonte de implementacao (limpa symlinks/testes/configs)."""
    subprocess.run(["git", "checkout", "--", "tests/certs"], cwd=workspace,
                   capture_output=True)
    r = subprocess.run(
        ["git", "diff", "--", ".",
         ":(exclude)tests", ":(exclude)test", ":(exclude)testing",
         ":(exclude)**/test_*.py", ":(exclude)**/*_test.py",
         ":(exclude)opencode.json", ":(exclude)**/conftest.py"],
        cwd=workspace, capture_output=True, text=True)
    return r.stdout


def checar_sintaxe_patch(workspace: Path, patch: str) -> str | None:
    """Roda py_compile nos arquivos .py alterados; devolve None se ok ou o erro."""
    py_files = [
        f for f in arquivos_do_patch(patch)
        if f.endswith(".py") and (workspace / f).exists()
    ]
    if not py_files:
        return None
    r = subprocess.run([sys.executable, "-m", "py_compile", *py_files],
                       cwd=workspace, capture_output=True, text=True, timeout=30)
    if r.returncode == 0:
        return None
    return (r.stderr or r.stdout or "SyntaxError")[-800:].strip()


def executar_com_loop(workspace: Path, pasta: Path, prompt_inicial: str,
                      titulo: str, minutos: float, modelo: str,
                      max_rodadas: int = 3) -> dict:
    """Executa o OpenCode em loop fechado de verificacao/reparo (sem usar test_patch).

    Continua a MESMA sessao (--continue no OPENCODE_SWE_HOME isolado da pasta) se:
      1. terminar sem alterar arquivos de implementacao (patch vazio), ou
      2. deixar erro de sintaxe/indentacao em algum .py alterado (py_compile).
    """
    sessao_arq = pasta / "session.jsonl"
    sessao_arq.write_text("")
    op_home = pasta / ".opencode_home"
    op_home.mkdir(parents=True, exist_ok=True)
    # auth para providers do models.dev (o catalogo so expoe modelos com chave
    # configurada; env var solta nao basta): ZAI_API_KEY -> zai-coding-plan/zai
    zai = os.environ.get("ZAI_API_KEY")
    if zai:
        pasta_auth = op_home / "data" / "opencode"
        pasta_auth.mkdir(parents=True, exist_ok=True)
        (pasta_auth / "auth.json").write_text(json.dumps({
            "zai-coding-plan": {"type": "api", "key": zai},
            "zai": {"type": "api", "key": zai},
        }))
    env = os.environ.copy()
    env["OPENCODE_SWE_HOME"] = str(op_home)
    env["OPENCODE_SWE_GUARD"] = "1"

    inicio = time.time()
    prazo = inicio + minutos * 60
    prompt_atual = prompt_inicial
    erro_final = None
    saida_final = ""
    rodadas = 0
    patch = ""

    for rodada in range(1, max_rodadas + 1):
        restante = prazo - time.time()
        if restante < 25:
            break
        rodadas = rodada
        cmd = [OP_BIN, "run", "--format", "json", "--model", modelo, "--auto"]
        if rodada == 1:
            cmd += ["--title", titulo, prompt_atual]
        else:
            cmd += ["--continue", prompt_atual]

        try:
            r = subprocess.run(cmd, cwd=workspace, env=env,
                               capture_output=True, text=True, timeout=restante)
            chunk = r.stdout or ""
            with sessao_arq.open("a") as f:
                f.write(chunk)
                if chunk and not chunk.endswith("\n"):
                    f.write("\n")
            saida_final = chunk[-2000:]
            if r.returncode != 0:
                erro_final = (r.stderr or "")[-500:] or f"returncode={r.returncode}"
        except subprocess.TimeoutExpired as e:
            out = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
            with sessao_arq.open("a") as f:
                f.write(out)
                if out and not out.endswith("\n"):
                    f.write("\n")
            saida_final = out[-1000:]
            erro_final = "TIMEOUT do opencode"
            break

        patch = diff_sem_testes(workspace)
        if not patch.strip():
            prompt_atual = (
                "No library implementation source files have been modified yet (`git diff` on "
                "source files is empty). Do NOT stop at exploration: apply your minimal fix to "
                "the implementation source file now using `edit`, run `python3 -m py_compile` "
                "on the changed file, and summarize the fix."
            )
            continue

        erro_sintaxe = checar_sintaxe_patch(workspace, patch)
        if erro_sintaxe:
            prompt_atual = (
                "Your edit introduced a Python syntax or indentation error:\n"
                f"```\n{erro_sintaxe}\n```\n"
                "Fix the syntax/indentation in that file now using `edit`, verify with "
                "`python3 -m py_compile`, and summarize."
            )
            continue

        # patch nao vazio e sem erro de sintaxe -> pronto
        erro_final = None
        break

    patch = diff_sem_testes(workspace)
    return {
        "patch": patch,
        "duracao_s": round(time.time() - inicio, 1),
        "rodadas": rodadas,
        "erro": erro_final,
        "saida_final": saida_final,
    }


def rodar_tarefa(tarefa: dict, porta: int, minutos: float, local: bool = False,
                 base_url: str | None = None, max_rodadas: int = 3) -> dict:
    """Fluxo completo para uma tarefa: extrair, rodar opencode com loop, diff, verificar."""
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

    print(f"    rodando opencode-swe com loop (ate {minutos:.0f} min, max {max_rodadas} rodadas)...")
    exec_res = executar_com_loop(
        workspace=workspace,
        pasta=pasta,
        prompt_inicial=prompt,
        titulo=f"swe-{task_id}",
        minutos=minutos,
        modelo=MODELO_OPENCODE,
        max_rodadas=max_rodadas,
    )
    patch = exec_res["patch"]
    duracao = exec_res["duracao_s"]
    (pasta / "patch.diff").write_text(patch)

    rdiff_bruto = subprocess.run(["git", "diff"], cwd=workspace, capture_output=True, text=True)
    tocou_testes = bool(re.search(r"^diff --git a/(tests?/|.*test_)", rdiff_bruto.stdout, re.MULTILINE))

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
        "duracao_s": duracao,
        "rodadas": exec_res["rodadas"],
        "patch_bytes": len(patch.encode()),
        "tocou_testes": tocou_testes,
        "opencode_erro": exec_res["erro"],
        "opencode_saida_final": exec_res["saida_final"][-400:],
        "testes": nomes_testes,
        "pytest_ok": verif.get("resolved"),
        "fail_to_pass": verif.get("fail_to_pass", []),
        "regressoes": verif.get("regressoes", []),
        "verificacao_erro": verif.get("erro"),
    }
    (pasta / "resultado.json").write_text(json.dumps(resultado, indent=2, ensure_ascii=False))
    status = ("✓ PASSOU" if verif.get("resolved") else
              "✗ falhou nos testes" if patch.strip() else "✗ sem patch")
    print(f"    {status} | rodadas={resultado['rodadas']} | patch={resultado['patch_bytes']}B | "
          f"{duracao:.0f}s | f2p={len(resultado['fail_to_pass'])} regressoes={len(resultado['regressoes'])}")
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
    parser.add_argument("--rodadas", type=int, default=3,
                        help="max rodadas do loop de verificacao/reparo por tarefa")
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
        sys.path.insert(0, str(COMUM / "avaliacao"))
        from avaliar_local import iniciar_proxy  # reutiliza o mesmo proxy
        proxy = iniciar_proxy(args.porta, destino=args.destino)
    resultados = []
    try:
        for t in tarefas:
            try:
                resultados.append(rodar_tarefa(t, args.porta, args.minutos,
                                               local=args.local, base_url=args.base_url,
                                               max_rodadas=args.rodadas))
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
