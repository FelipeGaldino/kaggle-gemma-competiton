#!/usr/bin/env python3
"""Worker: UMA tarefa rodando no harness OFICIAL, em processo isolado.

É este processo que a esteira dispara para cada tarefa. Dentro dele nada é
reimplementado: `compile_submission` compila o `agent.yaml` da variante,
`run_agent_sandbox` dirige o agente com as tools verdadeiras do swegemma
(run_command, read_file, edit_file, write_file, get_status, submit_patch,
run_skill_script) e `verify_task` faz a fase 2. O modelo é a GLM, servida
pelo proxy local da esteira.

Processo isolado por tarefa = um crash (ADK, LiteLLM, memória) nunca derruba
o painel inteiro, e nenhum estado global vaza de uma tarefa para a outra.

Saídas em `<saida>/`:
  eventos.jsonl      cópia evento-a-evento do trace (à prova de crash)
  harness/           artefatos oficiais: traces/, patches/, logs/,
                     test_outputs/, task_results.jsonl, summary.json
  resgate/           diff salvo se o loop morrer por erro de API
  resultado.json     veredito do harness + sondagem do ambiente + resgates
  erro_worker.txt    traceback, se o worker morrer

Uso (a esteira chama; manual também funciona):
  ./.venv/bin/python experimentos/10_esteira_harness/src/worker_tarefa.py \
      --tarefa requests_6592 --submissao <pasta da variante> --saida <pasta> \
      --api-base http://127.0.0.1:PORTA/v1
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

from sandbox_fiel import (  # noqa: E402  (também põe o harness no sys.path)
    HARNESS,
    RAIZ,
    AvaliadorEsteira,
    SandboxFiel,
)

TAREFAS = RAIZ / "data-tests" / "tasks.jsonl"
SNAPSHOTS = RAIZ / "data-tests" / "snapshots"
MODELO_DECLARADO = "gemma-4-31b-it-qat-w4a16-ct"   # alias que o agent.yaml pede


def carregar_tarefas(caminho: Path = TAREFAS) -> dict[str, dict]:
    saida: dict[str, dict] = {}
    if not caminho.exists():
        return saida
    for linha in caminho.read_text().splitlines():
        if linha.strip():
            d = json.loads(linha)
            saida[d["instance_id"]] = d
    return saida


def budget_da_variante(submissao: Path, padrao: dict | None = None) -> dict:
    """Orçamento por tarefa vem do PRÓPRIO eval_config.yaml da variante —
    o orçamento faz parte da submissão (mesma regra do gate.py)."""
    b = dict(padrao or {"timeout_seconds": 300, "max_tool_calls": 30,
                        "max_time_minutes": 7.0, "max_turns": 80})
    cfg = submissao / "eval_config.yaml"
    if cfg.exists():
        import yaml

        ev = (yaml.safe_load(cfg.read_text()) or {}).get("evaluation") or {}
        for chave in b:
            if chave in ev:
                b[chave] = ev[chave]
    return b


def max_tokens_da_variante(submissao: Path) -> int:
    """max_output_tokens da submissão (default do scorer: 16384)."""
    try:
        import yaml

        ag = yaml.safe_load((submissao / "agent.yaml").read_text()) or {}
        inc = ag.get("generate_content_config")
        if isinstance(inc, str) and inc.startswith("!include "):
            arquivo = submissao / inc[len("!include "):].strip()
            if arquivo.exists():
                gc = yaml.safe_load(arquivo.read_text()) or {}
                return int(gc.get("max_output_tokens") or 16384)
    except Exception:  # noqa: BLE001
        pass
    return 16384


def instalar_tee_do_trace(arquivo: Path) -> None:
    """Copia cada entrada do SessionTrace para `arquivo` na hora em que nasce.
    O trace oficial só vai ao disco no FIM da tarefa — se o processo morrer,
    ele se perde. Esta cópia não."""
    from adk_eval_core.tracing import SessionTrace

    original = SessionTrace._add

    def _add_com_tee(self, entry):
        original(self, entry)
        try:
            with arquivo.open("a") as arq:
                arq.write(json.dumps(entry.to_dict(), ensure_ascii=False, default=str) + "\n")
        except Exception:  # noqa: BLE001
            pass

    SessionTrace._add = _add_com_tee


def main() -> int:
    ap = argparse.ArgumentParser(description="Roda UMA tarefa no harness oficial")
    ap.add_argument("--tarefa", required=True)
    ap.add_argument("--submissao", required=True)
    ap.add_argument("--saida", required=True)
    ap.add_argument("--api-base", required=True, help="ex.: http://127.0.0.1:PORTA/v1")
    ap.add_argument("--modelo-servido", default="glm-5.3-flash")
    ap.add_argument("--pasta-sandbox", help="onde criar os sandboxes (a esteira passa para poder "
                    "limpar se o worker for morto)")
    ap.add_argument("--overlay", help="site-packages do ambiente de testes da tarefa (ver ambientes.py)")
    ap.add_argument("--sem-import-fiel", action="store_true",
                    help="reproduz o bug do sandbox local (diagnóstico, não usar no painel)")
    args = ap.parse_args()

    saida: Path = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    submissao = Path(args.submissao).resolve()
    t0 = time.time()

    registro = carregar_tarefas().get(args.tarefa)
    if registro is None:
        (saida / "erro_worker.txt").write_text(f"tarefa {args.tarefa} não está em {TAREFAS}")
        return 1
    if not (SNAPSHOTS / f"{args.tarefa}.tgz").exists():
        (saida / "erro_worker.txt").write_text(f"snapshot ausente: {SNAPSHOTS / (args.tarefa + '.tgz')}")
        return 1

    instalar_tee_do_trace(saida / "eventos.jsonl")

    from swegemma.config import EvalConfig
    from swegemma.models import setup_gemma_model_registry

    budget = budget_da_variante(submissao)

    # registro de modelos: o alias do agent.yaml aponta para o proxy da esteira
    models_yaml = saida / "models.yaml"
    models_yaml.write_text(
        "models:\n"
        f"  {MODELO_DECLARADO}:\n"
        f"    path: openai/{args.modelo_servido}\n"
        f"    api_base: {args.api_base}\n"
        "    api_key: via-proxy\n"
    )
    models = setup_gemma_model_registry(models_yaml_path=models_yaml)

    config = EvalConfig(
        tasks_path=TAREFAS,
        snapshots_dir=SNAPSHOTS,
        results_dir=saida / "harness",
        submission_dir=submissao,
        models=models,
        sandbox="subprocess",
        timeout_seconds=budget["timeout_seconds"],
        max_time_minutes=budget["max_time_minutes"],
        max_tool_calls=budget["max_tool_calls"],
        max_turns=budget["max_turns"],
        task_ids=[args.tarefa],
        display_mode="quiet",
    )

    if args.pasta_sandbox:
        pasta_sandbox = Path(args.pasta_sandbox)
        pasta_sandbox.mkdir(parents=True, exist_ok=True)
    else:
        pasta_sandbox = Path(tempfile.mkdtemp(prefix="esteira_sbx_"))
    gerenciador = SandboxFiel(
        timeout_seconds=budget["timeout_seconds"],
        base_dir=pasta_sandbox,
        resgate_dir=saida / "resgate",
        import_fiel=not args.sem_import_fiel,
        overlay=Path(args.overlay) if args.overlay else None,
    )
    avaliador = AvaliadorEsteira(config, gerenciador)

    codigo = 0
    try:
        resultado = asyncio.run(avaliador.run())
        tr = resultado.task_results[0] if resultado.task_results else None
        harness = None
        tokens = None
        if tr is not None:
            from swegemma.results import _serialize_task_result

            harness = _serialize_task_result(tr)   # mesmos campos do task_results.jsonl
            if tr.trace is not None:
                tokens = tr.trace.summarize()
        payload = {
            "tarefa": args.tarefa,
            "submissao": str(submissao),
            "modelo_servido": args.modelo_servido,
            "orcamento": budget,
            "import_fiel": not args.sem_import_fiel,
            "harness": harness,
            "ambiente": getattr(avaliador.contexto, "ambiente", {}) if avaliador.contexto else {},
            "resgates": gerenciador.resgates,
            "tokens": tokens,
            "segundos_worker": round(time.time() - t0, 1),
        }
        (saida / "resultado.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
    except BaseException:  # noqa: BLE001
        (saida / "erro_worker.txt").write_text(traceback.format_exc())
        codigo = 1
    finally:
        try:
            gerenciador.cleanup_all()
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(pasta_sandbox, ignore_errors=True)

    return codigo


if __name__ == "__main__":
    sys.exit(main())
