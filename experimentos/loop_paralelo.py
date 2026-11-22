#!/usr/bin/env python3
"""Loop simples: varios agentes OpenCode resolvem a MESMA tarefa em paralelo.

Para cada tarefa (com snapshot local):
  1. N agentes em paralelo, cada um no proprio workspace (snapshot limpo).
  2. Cada agente: opencode headless (Gemma 4 31B via proxy) -> git diff -> patch.
  3. Cada patch e verificado (baseline vs patch, src/verificar_patch.py).
  4. Fica o MELHOR patch: resolvido primeiro; se nenhum, o maior patch.

Saidas:
  artefatos/loop/<task>/                melhor resultado (session.jsonl, patch.diff, resultado.json)
  artefatos/loop_raw/<task>/agente_<i>/  tudo, por agente (workspace, sessao, patch, veredito)
  artefatos/loop/resumo.json            placar final

O session.jsonl do melhor agente vira dado de treino do LoRA (formato que o
src/opencode_para_sft.py ja consome).

Uso:
  ./.venv/bin/python experimentos/loop_paralelo.py                    # todas com snapshot
  ./.venv/bin/python experimentos/loop_paralelo.py requests_6592 httpx_3672
  ./.venv/bin/python experimentos/loop_paralelo.py --agentes 4 --minutos 12
  ./.venv/bin/python experimentos/loop_paralelo.py --refazer           # ignora tarefas ja resolvidas
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "experimentos"))

from opencode_teste import (  # noqa: E402
    MODELO_OPENCODE,
    PROMPT_PLANTILA,
    escrever_config_opencode,
    extrair_snapshot,
)
from verificar_patch import verificar as verificar_swe  # noqa: E402

SNAPSHOTS = ROOT / "dados" / "snapshots"
LOOP = ROOT / "artefatos" / "loop"
LOOP_RAW = ROOT / "artefatos" / "loop_raw"

VERIF_LOCK = threading.Lock()  # evita corrida na criacao do venv por repo

# binario do opencode: persistente no volume (sobrevive a restart do pod)
OP_BIN = "/root/.opencode/bin/opencode"
if not Path(OP_BIN).exists():
    OP_BIN = "/workspace/.opencode/bin/opencode"
if not Path(OP_BIN).exists():
    OP_BIN = "opencode"


# -------------------------------------------------------------------------- #
def carregar_tarefas(pedidas: list[str]) -> list[dict]:
    """Tarefas pedidas que tenham snapshot local."""
    com_snapshot = {p.stem for p in SNAPSHOTS.glob("*.tgz")}
    tarefas = []
    for linha in (ROOT / "dados" / "tasks.jsonl").read_text().splitlines():
        d = json.loads(linha)
        if d["instance_id"] in com_snapshot and (not pedidas or d["instance_id"] in pedidas):
            tarefas.append(d)
    return tarefas


def diff_sem_testes(workspace: Path) -> str:
    """git diff so de codigo-fonte (sem tests/, sem test_*.py, sem symlink espurio)."""
    subprocess.run(["git", "checkout", "--", "tests/certs"], cwd=workspace,
                   capture_output=True)  # restaura symlink mexido na extracao
    r = subprocess.run(
        ["git", "diff", "--", ".", ":(exclude)tests", ":(exclude)test",
         ":(exclude)**/test_*.py", ":(exclude)**/*_test.py"],
        cwd=workspace, capture_output=True, text=True)
    return r.stdout


# -------------------------------------------------------------------------- #
def rodar_agente(tarefa: dict, i: int, porta: int, minutos: float,
                 local: bool, base_url: str | None) -> dict:
    """Um agente OpenCode resolvendo a tarefa em um workspace proprio."""
    task_id = tarefa["instance_id"]
    pasta = LOOP_RAW / task_id / f"agente_{i}"
    if (pasta / "resultado.json").exists() and not FORCAR:
        d = json.loads((pasta / "resultado.json").read_text())
        print(f"    [a{i}] ja feito ({'✓' if d.get('pytest_ok') else '✗'}) — reusando")
        return d

    pasta.mkdir(parents=True, exist_ok=True)
    workspace = extrair_snapshot(task_id, pasta)
    escrever_config_opencode(workspace, porta, local=local, base_url=base_url)

    prompt = PROMPT_PLANTILA.format(
        problema=tarefa["problem_statement"].strip(),
        hints=(tarefa.get("hints_text") or "").strip() or "(no hints)",
    ).replace("'", "'\\''")

    sessao_arq = pasta / "session.jsonl"
OP_BIN = "/root/.opencode/bin/opencode"
if not Path(OP_BIN).exists():
    OP_BIN = "/workspace/.opencode/bin/opencode"
if not Path(OP_BIN).exists():
    OP_BIN = "opencode"

    # ... in rodar_agente:
    cmd = ["bash", "-c",
           f"{OP_BIN} run --format json --model {MODELO_OPENCODE} --auto "
           f"--title 'swe-{task_id}-a{i}' '{prompt}'"]
    inicio = time.time()
    stdout = ""
    erro = None
    try:
        r = subprocess.run(cmd, cwd=workspace, capture_output=True, text=True,
                           timeout=minutos * 60)
        stdout = r.stdout or ""
        sessao_arq.write_text(stdout)
        if r.returncode != 0:
            erro = (r.stderr or "")[-500:]
    except subprocess.TimeoutExpired as e:
        out = e.stdout
        if isinstance(out, bytes):
            out = out.decode(errors="replace")
        stdout = out or ""
        sessao_arq.write_text(stdout)
        erro = "TIMEOUT do opencode"
    duracao = time.time() - inicio

    patch = diff_sem_testes(workspace)
    (pasta / "patch.diff").write_text(patch)

    # veredito robusto (baseline vs patch)
    if patch.strip():
        with VERIF_LOCK:
            verif = verificar_swe(SNAPSHOTS / f"{task_id}.tgz",
                                  tarefa.get("test_patch", ""), patch)
    else:
        verif = {"resolved": False, "erro": "sem patch", "fail_to_pass": [], "regressoes": []}

    resultado = {
        "task": task_id,
        "agente": i,
        "repo": tarefa["repo"],
        "duracao_s": round(duracao, 1),
        "patch_bytes": len(patch.encode()),
        "pytest_ok": bool(verif.get("resolved")),
        "fail_to_pass": verif.get("fail_to_pass", []),
        "regressoes": verif.get("regressoes", []),
        "verificacao_erro": verif.get("erro"),
        "opencode_erro": erro,
    }
    (pasta / "resultado.json").write_text(
        json.dumps(resultado, indent=2, ensure_ascii=False))
    marca = "✓ PASSOU" if resultado["pytest_ok"] else "✗"
    print(f"    [a{i}] {marca} | patch={resultado['patch_bytes']}B | {duracao:.0f}s")
    return resultado


def escolher_melhor(resultados: list[dict]) -> dict:
    """Resolvido primeiro; se nenhum, o maior patch nao vazio."""
    return max(resultados, key=lambda r: (1 if r["pytest_ok"] else 0, r["patch_bytes"]))


def consolidar(task_id: str, resultados: list[dict]) -> dict:
    """Copia o melhor agente para artefatos/loop/<task>/ (formato do conversor SFT)."""
    melhor = escolher_melhor(resultados)
    destino = LOOP / task_id
    destino.mkdir(parents=True, exist_ok=True)
    origem = LOOP_RAW / task_id / f"agente_{melhor['agente']}"
    shutil.copy(origem / "session.jsonl", destino / "session.jsonl")
    shutil.copy(origem / "patch.diff", destino / "patch.diff")
    resumo = dict(melhor)
    resumo["n_agentes"] = len(resultados)
    resumo["por_tarefa"] = {task_id: resultados}
    (destino / "resultado.json").write_text(
        json.dumps(resumo, indent=2, ensure_ascii=False))
    return melhor


# -------------------------------------------------------------------------- #
def main() -> None:
    global MODELO_OPENCODE, FORCAR
    parser = argparse.ArgumentParser(description="Loop paralelo: N agentes OpenCode por tarefa")
    parser.add_argument("tarefas", nargs="*", help="task_ids (default: todas com snapshot)")
    parser.add_argument("--agentes", type=int, default=3, help="agentes em paralelo por tarefa")
    parser.add_argument("--minutos", type=float, default=15, help="tempo maximo por agente")
    parser.add_argument("--porta", type=int, default=8139, help="porta do proxy")
    parser.add_argument("--destino", choices=["studio", "openrouter"], default="studio")
    parser.add_argument("--modelo", default=None, help="provider/modelo para o opencode")
    parser.add_argument("--local", action="store_true", help="usa Ollama local")
    parser.add_argument("--base-url", default=None, help="endpoint OpenAI-compativel (vLLM)")
    parser.add_argument("--refazer", action="store_true", help="refaz tarefas ja resolvidas")
    args = parser.parse_args()
    FORCAR = args.refazer

    if args.modelo:
        MODELO_OPENCODE = args.modelo
    elif args.base_url:
        MODELO_OPENCODE = "local/gemma"

    tarefas = carregar_tarefas(args.tarefas)
    if not tarefas:
        raise SystemExit(
            "Nenhuma tarefa com snapshot local.\n"
            "Dica: rode ./experimentos/baixar_tudo.sh para baixar os snapshots que faltam.")

    # pula tarefas ja resolvidas (a menos que --refazer)
    pendentes = []
    for t in tarefas:
        ja = LOOP / t["instance_id"] / "resultado.json"
        if ja.exists() and not FORCAR:
            d = json.loads(ja.read_text())
            if d.get("pytest_ok"):
                print(f"pular {t['instance_id']} (ja resolvida)")
                continue
        pendentes.append(t)

    print(f"Tarefas: {len(pendentes)} | agentes por tarefa: {args.agentes} | "
          f"ate {args.minutos:.0f} min/agente")

    proxy = None
    if not args.local and not args.base_url:
        from avaliar_local import iniciar_proxy
        proxy = iniciar_proxy(args.porta, destino=args.destino)

    placar = []
    try:
        for t in pendentes:
            task_id = t["instance_id"]
            print(f"\n=== {task_id} ({t['repo']}) — {args.agentes} agentes em paralelo ===")
            inicio_task = time.time()
            with ThreadPoolExecutor(max_workers=args.agentes) as pool:
                futs = [pool.submit(rodar_agente, t, i, args.porta, args.minutos,
                                    args.local, args.base_url)
                        for i in range(args.agentes)]
                resultados = [f.result() for f in as_completed(futs)]
            melhor = consolidar(task_id, resultados)
            placar.append(melhor)
            print(f"    melhor: [a{melhor['agente']}] "
                  f"{'✓ RESOLVIDA' if melhor['pytest_ok'] else '✗'} "
                  f"({time.time() - inicio_task:.0f}s na tarefa)")
    finally:
        if proxy:
            proxy.terminate()
            print("Proxy encerrado.")

    # placar final
    ok = [r for r in placar if r["pytest_ok"]]
    print("\n" + "=" * 60)
    print(f"LOOP: {len(ok)}/{len(placar)} tarefas resolvidas")
    for r in placar:
        marca = "✓" if r["pytest_ok"] else "✗"
        print(f"  {marca} {r['task']}: agente {r['agente']}, {r['patch_bytes']}B, "
              f"{r['duracao_s']:.0f}s, f2p={len(r['fail_to_pass'])}")
    print("=" * 60)
    (LOOP / "resumo.json").write_text(json.dumps(placar, indent=2, ensure_ascii=False))
    print("Proximos passos:")
    print("  1. converter resolvidas em dados de treino: "
          "./.venv/bin/python src/opencode_para_sft.py artefatos/loop")
    print("  2. treinar o LoRA (Kaggle/RunPod) e montar: "
          "./.venv/bin/python src/montar_submissao.py")
    print("  3. enviar: kaggle competitions submit gemma-4-developer-agent "
          "-f artefatos/submission.zip -m 'loop opencode'")


if __name__ == "__main__":
    main()
