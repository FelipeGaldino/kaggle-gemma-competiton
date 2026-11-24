#!/usr/bin/env python3
"""Avaliacao local da submissao com o Gemma 4 31B REAL via Google AI Studio.

Roda o harness oficial (swegemma) nas tarefas com snapshot disponivel em
dados/snapshots/, apontando o modelo declarado na submissao
(gemma-4-31b-it-qat-w4a16-ct) para o endpoint gratuito do AI Studio
(gemma-4-31b-it). Sandbox subprocess: nao precisa de Docker.

Gera: artefatos/avaliacao/<task_id>/{summary.json, traces/, logs/}
      artefatos/avaliacao/relatorio_local.md

Uso:
    ./.venv/bin/python experimentos/comum/avaliacao/avaliar_local.py                  # todas com snapshot
    ./.venv/bin/python experimentos/comum/avaliacao/avaliar_local.py requests_6592    # tarefas especificas
    ./.venv/bin/python experimentos/comum/avaliacao/avaliar_local.py --chamadas 15    # budget menor
"""

from __future__ import annotations

import json
import os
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
COMUM = ROOT / "experimentos" / "comum"
sys.path.insert(0, str(COMUM / "src"))

TESTES = ROOT / "data-tests"
SNAPSHOTS = TESTES / "snapshots"
RESULTADOS = COMUM / "artefatos" / "avaliacao"
PY = str(ROOT / ".venv" / "bin" / "python")

# budget padrao por tarefa (moderado: free tier tem limite de taxa)
BUDGET = {
    "timeout_seconds": 240,
    "max_time_minutes": 5,
    "max_tool_calls": 20,
    "max_turns": 30,
}


def gerar_models_yaml(proxy_porta: int, modelo: str = "gemma-4-31b-it") -> Path:
    """Escreve o registro de modelos apontando para o proxy local do AI Studio."""
    destino = COMUM / "artefatos" / "models_studio.yaml"
    destino.write_text(
        "models:\n"
        "  gemma-4-31b-it-qat-w4a16-ct:\n"
        f"    path: openai/{modelo}\n"
        f"    api_base: http://127.0.0.1:{proxy_porta}/v1\n"
        "    api_key: via-proxy\n"
    )
    return destino


def gerar_models_yaml_remoto(api_base: str, modelo: str = "main_lora") -> Path:
    """Registro de modelos apontando para um vLLM remoto (ex.: RunPod)."""
    destino = COMUM / "artefatos" / "models_remoto.yaml"
    destino.write_text(
        "models:\n"
        "  gemma-4-31b-it-qat-w4a16-ct:\n"
        f"    path: openai/{modelo}\n"
        f"    api_base: {api_base}\n"
        "    api_key: none\n"
    )
    return destino


def iniciar_proxy(porta: int, destino: str = "studio") -> subprocess.Popen:
    """Sobe o proxy OpenAI -> AI Studio/OpenRouter (remove campos nao suportados)."""
    import socket
    import time

    proc = subprocess.Popen(
        [PY, str(ROOT / "experimentos" / "03_opencode" / "scripts" / "proxy_studio.py"), "--porta", str(porta), "--destino", destino],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    for _ in range(30):
        try:
            with socket.create_connection(("127.0.0.1", porta), timeout=1):
                print(f"Proxy ({destino}) ativo em http://127.0.0.1:{porta}/v1")
                return proc
        except OSError:
            time.sleep(0.5)
    proc.terminate()
    raise SystemExit(f"Proxy nao abriu a porta {porta}; rode experimentos/03_opencode/scripts/proxy_studio.py para ver o erro.")


def tarefas_com_snapshot(pedidas: list[str]) -> list[str]:
    """Intersecao entre as pedidas e as que tem snapshot .tgz local."""
    com_snapshot = {p.stem for p in SNAPSHOTS.glob("*.tgz")}
    if pedidas:
        faltando = [t for t in pedidas if t not in com_snapshot]
        if faltando:
            print(f"AVISO: sem snapshot local para {faltando}; pulando.")
        return [t for t in pedidas if t in com_snapshot]
    return sorted(com_snapshot)


def rodar_tarefa(task_id: str, models_yaml: Path,
                 submissao: Path | None = None,
                 resultados_dir: Path | None = None,
                 budget: dict | None = None) -> Path:
    """Roda o swegemma numa tarefa; devolve a pasta de resultados."""
    pasta = (resultados_dir or RESULTADOS) / task_id
    pasta.mkdir(parents=True, exist_ok=True)
    b = {**BUDGET, **(budget or {})}
    cmd = [
        PY, "-m", "swegemma.cli", "eval",
        "--tasks", str(ROOT / "data-tests" / "tasks.jsonl"),
        "--snapshots-dir", str(SNAPSHOTS),
        "--submission-dir", str(submissao or (ROOT / "experimentos" / "01_submissao_adk" / "submission")),
        "--results-dir", str(pasta),
        "--task-id", task_id,
        "--sandbox", "subprocess",
        "--models-yaml", str(models_yaml),
        "--timeout-seconds", str(b["timeout_seconds"]),
        "--max-time-minutes", str(b["max_time_minutes"]),
        "--max-tool-calls", str(b["max_tool_calls"]),
        "--max-turns", str(b["max_turns"]),
    ]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(COMUM / "harness")
    print(f"\n=== Rodando {task_id} (pode levar ate {b['max_time_minutes']} min) ===")
    with open(pasta / "execucao.log", "w") as log:
        proc = subprocess.run(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=3600)
    ok = proc.returncode == 0
    print(f"  {'OK' if ok else 'ERRO'} (codigo {proc.returncode}); log: {pasta/'execucao.log'}")
    return pasta


def resumo_tarefa(task_id: str, resultados_dir: Path | None = None) -> dict:
    """Le o resultado de uma tarefa ja executada + veredito robusto do patch."""
    pasta = (resultados_dir or RESULTADOS) / task_id
    res: dict = {"task": task_id, "resolved": None, "erro_execucao": None}
    arq = pasta / "task_results.jsonl"
    if arq.exists():
        linhas = [json.loads(l) for l in arq.read_text().splitlines() if l.strip()]
        if linhas:
            d = linhas[-1]
            res["resolved"] = d.get("resolved")
            res["erro_execucao"] = d.get("error")
            res["patch_bytes"] = d.get("agent_patch_size")

    # veredito robusto: baseline vs patch (nao depende do exit code do arquivo)
    patch_arq = pasta / "patches" / f"{task_id}.patch"
    if patch_arq.exists() and patch_arq.read_text().strip():
        try:
            sys.path.insert(0, str(COMUM / "src"))
            from verificar_patch import verificar as verificar_swe
            test_patch = ""
            for linha in (TESTES / "tasks.jsonl").read_text().splitlines():
                d = json.loads(linha)
                if d["instance_id"] == task_id:
                    test_patch = d.get("test_patch", "")
                    break
            v = verificar_swe(SNAPSHOTS / f"{task_id}.tgz",
                              test_patch, patch_arq.read_text())
            res["resolved_robusto"] = v.get("resolved")
            res["fail_to_pass"] = v.get("fail_to_pass", [])
            res["regressoes"] = v.get("regressoes", [])
            res["erro_verificacao"] = v.get("erro")
        except Exception as e:  # noqa: BLE001
            res["erro_verificacao"] = str(e)[:200]
    return res


def taxonomia(pasta: Path) -> str:
    """Roda analisar_traces.py se houver traces; devolve o resumo em texto."""
    if not (pasta / "traces").is_dir():
        return ""
    try:
        proc = subprocess.run(
            [PY, str(COMUM / "src" / "analisar_traces.py"), str(pasta)],
            capture_output=True, text=True, timeout=120,
        )
        return proc.stdout.strip()
    except Exception as e:  # noqa: BLE001
        return f"(falha ao analisar traces: {e})"


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Avaliacao local com Gemma 4 real (AI Studio)")
    parser.add_argument("tarefas", nargs="*", help="task_ids (precisam de snapshot em dados/snapshots)")
    parser.add_argument("--chamadas", type=int, default=BUDGET["max_tool_calls"])
    parser.add_argument("--minutos", type=float, default=BUDGET["max_time_minutes"])
    parser.add_argument("--porta", type=int, default=8138, help="porta do proxy local")
    parser.add_argument("--destino", choices=["studio", "openrouter"], default="openrouter",
                        help="backend do proxy (openrouter nao tem cota do gemma)")
    parser.add_argument("--api-base", default=None,
                        help="endpoint OpenAI remoto (ex.: https://...proxy.runpod.net/v1); pula o proxy")
    parser.add_argument("--modelo-remoto", default="main_lora",
                        help="nome do modelo/adapter no endpoint remoto")
    args = parser.parse_args()
    BUDGET["max_tool_calls"] = args.chamadas
    BUDGET["max_time_minutes"] = args.minutos
    lista = tarefas_com_snapshot(args.tarefas)
    if not lista:
        raise SystemExit("Nenhuma tarefa com snapshot disponivel em dados/snapshots.")
    print(f"Tarefas a avaliar: {lista}")
    print(f"Budget: {BUDGET['max_tool_calls']} chamadas / {BUDGET['max_time_minutes']} min por tarefa")

    proxy = None
    if args.api_base:
        models_yaml = gerar_models_yaml_remoto(args.api_base, args.modelo_remoto)
        print(f"Usando endpoint remoto: {args.api_base} (modelo {args.modelo_remoto})")
    else:
        proxy = iniciar_proxy(args.porta, destino=args.destino)
        models_yaml = gerar_models_yaml(args.porta)
    try:
        for task_id in lista:
            try:
                rodar_tarefa(task_id, models_yaml)
            except subprocess.TimeoutExpired:
                print(f"  TIMEOUT no processo da tarefa {task_id}")
    finally:
        if proxy:
            proxy.terminate()
            print("Proxy encerrado.")

    # ----------------------- relatorio consolidado -----------------------
    resumos = [resumo_tarefa(t) for t in lista]
    resolvidas = sum(1 for r in resumos if r.get("resolved_robusto"))
    linhas = [
        "# Avaliacao local (Gemma 4 31B real via OpenRouter)",
        "",
        "| tarefa | robusto (f2p) | harness exit 0 | regressoes |",
        "|---|---|---|---|",
    ]
    for r in resumos:
        linhas.append(
            f"| {r['task']} | {'SIM' if r.get('resolved_robusto') else 'NAO'} "
            f"({len(r.get('fail_to_pass') or [])}) | {r['resolved']} "
            f"| {len(r.get('regressoes') or [])} |"
        )
    linhas += ["", f"**Resolvidas (veredito robusto): {resolvidas}/{len(resumos)}**", ""]

    print("\n" + "=" * 60)
    resolvidas_robustas = sum(1 for r in resumos if r.get("resolved_robusto"))
    print(f"RESULTADO (veredito robusto): {resolvidas_robustas}/{len(resumos)} tarefas resolvidas")
    for r in resumos:
        marca = "✓" if r.get("resolved_robusto") else "✗"
        extra = ""
        if r.get("fail_to_pass"):
            extra = f" (f2p={len(r['fail_to_pass'])}, regressoes={len(r.get('regressoes', []))})"
        elif r.get("erro_verificacao"):
            extra = f" (verificacao: {r['erro_verificacao']})"
        print(f"  {marca} {r['task']}: patch={r.get('patch_bytes','?')}{extra}")
    print("=" * 60)

    # taxonomia de falhas por tarefa
    for t in lista:
        txt = taxonomia(RESULTADOS / t)
        if txt:
            linhas += [f"## {t}", "```", txt, "```", ""]
            print(f"\n--- Taxonomia {t} ---")
            print(txt[-800:])

    relatorio = RESULTADOS / "relatorio_local.md"
    relatorio.write_text("\n".join(linhas))
    print(f"\nRelatorio salvo em {relatorio}")


if __name__ == "__main__":
    main()
