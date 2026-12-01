#!/usr/bin/env python3
"""Sandbox e avaliador FIÉIS — o harness oficial, com duas correções de ambiente.

O `swegemma` é usado como está (compile_submission, run_agent_sandbox,
verify_task: nenhum linha do harness é alterada). O que muda está nas bordas:

1. IMPORT FIEL (`SandboxFiel`). No Kaggle o container A faz
   `pip install -e /workspace`; no `--sandbox subprocess` esse passo é UM NO-OP
   (`install_editable_package` retorna cedo). Resultado medido em 28/11: nos
   repos com layout `src/` (psf/requests, encode/httpx) o `import requests`
   caía na cópia ESTÁTICA do `.venv` do projeto (2.34.2), não no workspace.
   O agente "verificava" o patch contra um código que ele nunca editou e a
   fase 2 do harness julgava o pacote do PyPI. Correção: um `.pth` no venv do
   sandbox põe `<workspace>/src` na frente do `sys.path` — mesmo efeito do
   install editável, sem build e sem rede.

2. RESGATE (`armar_resgate`). Se o loop do agente morre por erro de API, o
   harness pula o diff de fallback e apaga o sandbox no `finally` — todo o
   trabalho some (requests_7505, 28/11 15:05: 21 chamadas perdidas). O
   `SandboxFiel.stop` salva o `git diff` ANTES de apagar.

3. SONDAGEM DE AMBIENTE (`ContextoEsteira`). Logo antes do agente começar,
   registra de onde o pacote é importado e se os testes do repo rodam — assim
   uma falha de AMBIENTE nunca é contada como falha do MODELO.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


def _achar_raiz() -> Path:
    p = Path(__file__).resolve()
    for pai in (p, *p.parents):
        if (pai / "config.py").exists():
            return pai
    raise RuntimeError("raiz do projeto (config.py) nao encontrada")


RAIZ = _achar_raiz()
HARNESS = RAIZ / "experimentos" / "comum" / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))

from swegemma.context import SwegemmaContext  # noqa: E402
from swegemma.evaluate import Evaluator  # noqa: E402
from swegemma.harness.agent_runner import run_agent_sandbox  # noqa: E402
from swegemma.sandbox import SubprocessManager  # noqa: E402

NOME_PTH = "_esteira_import_fiel.pth"


def pacote_do_repo(repo: str) -> str:
    """`psf/requests` -> `requests` (nome importavel do repo)."""
    return repo.rsplit("/", 1)[-1]


def escrever_shim_import(venv: Path, workspace: Path) -> Path | None:
    """Escreve o .pth que põe `<workspace>/src` na frente do sys.path.

    Cada linha de um .pth que começa com `import` é executada no startup de
    TODO python daquele venv — por isso a linha checa se `src` existe (na
    hora do `start()` o snapshot ainda não foi extraído)."""
    sp = next(venv.glob("lib/python*/site-packages"), None)
    if sp is None:
        return None
    pth = sp / NOME_PTH
    pth.write_text(
        "import os, sys; "
        f"_s = os.path.join({str(workspace)!r}, 'src'); "
        "os.path.isdir(_s) and sys.path.insert(1, _s)\n"
    )
    return pth


NOME_PTH_OVERLAY = "_esteira_overlay.pth"


def escrever_shim_overlay(venv: Path, overlay: Path) -> Path | None:
    """Põe o overlay de dependências da tarefa DEPOIS do site-packages do
    sandbox e ANTES do `.venv` do projeto — é processado antes do
    `_host_env.pth` (ordem alfabética dos .pth), então as versões certas
    (starlette do snapshot, dirty_equals…) ganham das erradas."""
    sp = next(venv.glob("lib/python*/site-packages"), None)
    if sp is None:
        return None
    pth = sp / NOME_PTH_OVERLAY
    pth.write_text(f"import sys; sys.path.append({str(overlay)!r})\n")
    return pth


class SandboxFiel(SubprocessManager):
    """SubprocessManager do harness + import fiel + resgate do diff."""

    def __init__(self, *args: Any, resgate_dir: Path | None = None,
                 import_fiel: bool = True, overlay: Path | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.resgate_dir = resgate_dir
        self.import_fiel = import_fiel
        self.overlay = overlay
        self._resgate_tarefa: str | None = None
        self.resgates: list[dict[str, Any]] = []

    # ------------------------------------------------------------ import --
    def start(self) -> str:
        sid = super().start()
        ws = self.sandboxes[sid]["workspace"]
        venv = self.sandboxes[sid]["venv"]
        if self.import_fiel:
            escrever_shim_import(venv, ws)
        if self.overlay is not None:
            escrever_shim_overlay(venv, self.overlay)
        return sid

    # ----------------------------------------------------------- resgate --
    def armar_resgate(self, tarefa: str) -> None:
        """A proxima sandbox a ser encerrada tem o diff salvo antes de morrer."""
        self._resgate_tarefa = tarefa

    def desarmar_resgate(self) -> None:
        self._resgate_tarefa = None

    def _resgatar(self, sandbox_id: str) -> dict[str, Any] | None:
        tarefa = self._resgate_tarefa
        if not tarefa or self.resgate_dir is None or sandbox_id not in self.sandboxes:
            return None
        ws = self.sandboxes[sandbox_id]["workspace"]
        saida: dict[str, Any] = {"tarefa": tarefa, "bytes": 0, "arquivos": []}
        try:
            subprocess.run(["git", "-C", str(ws), "add", "-N", "."],
                           capture_output=True, text=True, timeout=60)
            # mesmo comando do submit_patch do harness
            r = subprocess.run(
                ["git", "-C", str(ws), "diff", "--binary", "_swegemma_baseline"],
                capture_output=True, text=True, timeout=120)
            diff = r.stdout if r.returncode == 0 and r.stdout.strip() else ""
            if not diff:
                r = subprocess.run(["git", "-C", str(ws), "diff", "--binary", "HEAD"],
                                   capture_output=True, text=True, timeout=120)
                diff = r.stdout if r.returncode == 0 else ""
            saida["bytes"] = len(diff)
            saida["arquivos"] = sorted(set(re.findall(r"^\+\+\+ b/(.+)$", diff, re.M)))
            if diff.strip():
                pasta = self.resgate_dir / tarefa
                pasta.mkdir(parents=True, exist_ok=True)
                (pasta / "resgate.patch").write_text(diff)
                saida["patch"] = str(pasta / "resgate.patch")
        except Exception as exc:  # noqa: BLE001 — o resgate nunca pode derrubar o harness
            saida["erro"] = f"{type(exc).__name__}: {exc}"[:300]
        (self.resgate_dir / tarefa).mkdir(parents=True, exist_ok=True)
        (self.resgate_dir / tarefa / "resgate.json").write_text(
            json.dumps(saida, indent=2, ensure_ascii=False))
        self.resgates.append(saida)
        return saida

    def stop(self, sandbox_id: str) -> None:
        try:
            self._resgatar(sandbox_id)
        finally:
            super().stop(sandbox_id)


# ------------------------------------------------------------- sondagem ---
def _resumo_pytest(saida: str) -> dict[str, Any]:
    """Lê a linha final do pytest e sinais de import/coleta."""
    txt = saida
    baixo = txt.lower()
    # `EXIT=` vem do PIPESTATUS: 124 = o `timeout` matou o pytest
    m_exit = re.search(r"EXIT=(\d+)", txt)
    if m_exit and m_exit.group(1) == "124":
        return {"estado": "timeout", "falhas_ids": []}
    falhas_ids = sorted(set(re.findall(r"^(?:FAILED|ERROR) (\S+)", txt, re.M)))
    if "modulenotfounderror" in baixo or "importerror while importing" in baixo \
            or "importerror while loading" in baixo or "no module named" in baixo:
        mod = re.search(r"No module named '([^']+)'", txt)
        return {"estado": "import_error", "modulo": mod.group(1) if mod else "",
                "falhas_ids": falhas_ids, "bruto": txt[-400:]}
    if "error during collection" in baixo or "errors during collection" in baixo:
        return {"estado": "erro_coleta", "falhas_ids": falhas_ids, "bruto": txt[-400:]}
    if "no tests ran" in baixo or "no tests collected" in baixo:
        return {"estado": "sem_testes", "falhas_ids": [], "bruto": txt[-300:]}
    m_col = re.search(r"(\d+) tests? collected", txt)
    if m_col:
        return {"estado": "colecionou", "coletados": int(m_col.group(1)), "falhas_ids": falhas_ids}
    m = re.search(r"(\d+) passed", txt)
    if m:
        falhas = re.search(r"(\d+) failed", txt)
        erros = re.search(r"(\d+) errors?\b", txt)
        return {"estado": "ok", "passou": int(m.group(1)),
                "falhou": int(falhas.group(1)) if falhas else 0,
                "erros": int(erros.group(1)) if erros else 0,
                "falhas_ids": falhas_ids}
    if "failed" in baixo or "error" in baixo:
        return {"estado": "falhou_no_baseline", "falhas_ids": falhas_ids, "bruto": txt[-400:]}
    return {"estado": "indeterminado", "falhas_ids": falhas_ids, "bruto": txt[-400:]}


def _overlay_do_contexto(ctx: SwegemmaContext) -> Path | None:
    return getattr(getattr(ctx, "docker", None), "overlay", None)


def sondar_ambiente(ctx: SwegemmaContext, arquivos_teste: list[str],
                    tempo_teste: int = 90) -> dict[str, Any]:
    """De onde o pacote importa + se os testes do repo rodam no sandbox.

    Roda ANTES do cronômetro do agente (fora do orçamento dele)."""
    pacote = pacote_do_repo(ctx.repo or "")
    son: dict[str, Any] = {"pacote": pacote, "testes": {}, "erros_sonda": []}

    def _exec(cmd: str, timeout: int = 60) -> Any:
        try:
            return ctx.exec(cmd, timeout=timeout)
        except Exception as exc:  # noqa: BLE001
            son["erros_sonda"].append(f"{type(exc).__name__}: {exc}"[:200])
            return None

    son["overlay"] = str(ctx_overlay) if (ctx_overlay := _overlay_do_contexto(ctx)) else None
    if ctx_overlay:
        rr = _exec("cd /workspace && python3 -c 'import sys; "
                   "i = next((k for k, p in enumerate(sys.path) if \"ambientes\" in p), -1); "
                   "j = next((k for k, p in enumerate(sys.path) if \"/.venv/\" in p and \"swegemma_sandbox\" not in p), -1); "
                   "print(\"OK\" if i != -1 and (j == -1 or i < j) else \"RUIM\", i, j)'")
        son["overlay_na_frente"] = bool(rr is not None and "OK" in (rr.stdout or ""))
    r = _exec(f"cd /workspace && python3 -c 'import {pacote}; print({pacote}.__file__)'")
    caminho = (r.stdout or "").strip().splitlines()[-1] if r is not None and (r.stdout or "").strip() else ""
    ws = Path(ctx.docker.work_dir).resolve() if hasattr(ctx.docker, "work_dir") else None
    if caminho and ws is not None:
        son["import_arquivo"] = caminho
        son["import_fiel"] = Path(caminho).resolve().is_relative_to(ws)
    else:
        son["import_fiel"] = False
        son["erros_sonda"].append((r.stderr or "sem saida")[-200:] if r is not None else "sem resposta")

    # testes: os arquivos-alvo do test_patch que JÁ existem no snapshot; se o
    # test_patch só cria arquivos novos, sonda a coleta do diretório de testes
    existentes: list[str] = []
    for a in arquivos_teste:
        rr = _exec(f"cd /workspace && test -f '{a}' && echo ok")
        if rr is not None and "ok" in (rr.stdout or ""):
            existentes.append(a)
    if existentes:
        lista = " ".join(f"'{a}'" for a in existentes)
        cmd = (f"cd /workspace && timeout {tempo_teste} python3 -m pytest {lista} -q -x "
               "-p no:cacheprovider --no-header 2>&1 | tail -30; echo \"EXIT=$PIPESTATUS\"")
        alvo_desc = "arquivos_existentes"
    else:
        dirs = sorted({a.split("/")[0] for a in arquivos_teste if "/" in a}) or ["tests"]
        cmd = (f"cd /workspace && timeout {tempo_teste} python3 -m pytest {' '.join(dirs)} "
               "-q --co -p no:cacheprovider --no-header 2>&1 | tail -30; echo \"EXIT=$PIPESTATUS\"")
        alvo_desc = "coleta_do_diretorio"
    t0 = time.time()
    rr = _exec(cmd, timeout=tempo_teste + 30)
    saida = ((rr.stdout or "") + (rr.stderr or "")) if rr is not None else ""
    son["testes"] = {"alvo": alvo_desc, "arquivos": existentes or arquivos_teste,
                     "segundos": round(time.time() - t0, 1), **_resumo_pytest(saida)}
    return son


class ContextoEsteira(SwegemmaContext):
    """Contexto do harness que sonda o ambiente antes de liberar as tools."""

    def __init__(self, *args: Any, arquivos_teste: list[str] | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.arquivos_teste = arquivos_teste or []
        self.ambiente: dict[str, Any] = {}

    def create_tools(self) -> dict[str, Any]:
        try:
            self.ambiente = sondar_ambiente(self, self.arquivos_teste)
        except Exception as exc:  # noqa: BLE001 — sonda nunca derruba a tarefa
            self.ambiente = {"erros_sonda": [f"{type(exc).__name__}: {exc}"[:300]]}
        return super().create_tools()


class AvaliadorEsteira(Evaluator):
    """Evaluator oficial com sandbox fiel, resgate armado e contexto sondado."""

    def __init__(self, config: Any, gerenciador: SandboxFiel) -> None:
        super().__init__(config)
        self.sandbox = gerenciador   # substitui o manager padrao (nao cria nada
        self.docker = gerenciador    # ate o 1o start, entao o original e inofensivo)
        self.gerenciador = gerenciador
        self.contexto: ContextoEsteira | None = None

    async def evaluate_task(self, task: Any, task_index: int = 1, total_tasks: int = 1,
                            slot_id: int | None = None, dashboard: Any = None,
                            context: Any = None, **kwargs: Any) -> Any:
        ctx = ContextoEsteira(
            docker_manager=self.docker,
            problem_statement=task.problem_statement,
            hints_text=getattr(task, "hints_text", "") or "",
            task=task,
            repo=task.repo,
            budget=self.config.budget,
            harness=self.config.harness,
            arquivos_teste=list(getattr(task, "test_files", []) or []),
        )
        self.contexto = ctx
        return await super().evaluate_task(task, task_index, total_tasks,
                                           slot_id=slot_id, dashboard=dashboard,
                                           context=ctx, **kwargs)

    async def _run_agent_sandbox(self, task: Any, snapshot_path: Path, task_index: int,
                                 total_tasks: int, slot_id: int | None = None,
                                 dashboard: Any = None, context: Any = None,
                                 base_snapshot_path: Path | None = None,
                                 patch_path: Path | None = None) -> Any:
        self.gerenciador.armar_resgate(task.instance_id)
        try:
            return await run_agent_sandbox(
                self.docker, self.config, task, snapshot_path,
                base_snapshot_path=base_snapshot_path, patch_path=patch_path,
                task_index=task_index, total_tasks=total_tasks,
                slot_id=slot_id, dashboard=dashboard, context=context,
            )
        finally:
            self.gerenciador.desarmar_resgate()
