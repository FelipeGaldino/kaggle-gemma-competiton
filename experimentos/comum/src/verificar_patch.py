#!/usr/bin/env python3
"""Veredito confiavel de patch SWE, estilo SWE-Bench (baseline vs patch).

Problema que resolve: o harness oficial roda o arquivo de teste inteiro e exige
exit 0; no macOS ha falhas pre-existentes (ex.: localhost:-1) que reprovam o
arquivo mesmo com patch correto. Aqui o veredito compara ANTES vs DEPOIS:

    baseline  = workspace limpo + test_patch   (registra quais testes passam)
    depois    = baseline + patch do agente     (reexecuta os mesmos testes)

    fail_to_pass = testes que falhavam no baseline e passam depois  -> exigidos
    pass_to_pass = testes que ja passavam e continuam passando    -> exigidos
    resolved = todos os exigidos passando

Uso:
    from verificar_patch import verificar
    r = verificar(snapshot, test_patch, patch_do_agente, nomes_repo=...)
    # r["resolved"], r["fail_to_pass"], r["regressoes"], ...

CLI:
    ./.venv/bin/python experimentos/comum/src/verificar_patch.py <snapshot.tgz> \
        [--test-patch arquivo.diff | --task-id id] [--patch arquivo.diff]
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid
from pathlib import Path


def _achar_raiz() -> Path:
    p = Path(__file__).resolve()
    for pai in (p, *p.parents):
        if (pai / "config.py").exists():
            return pai
    raise RuntimeError("raiz do projeto (config.py) nao encontrada")


ROOT = _achar_raiz()
DADOS = ROOT / "experimentos" / "comum" / "dados"
TESTES = ROOT / "data-tests"          # snapshots + tasks.jsonl (dados publicos)

# venv de verificacao reaproveitado por repositorio (rapido nas rodadas seguintes)
VENVS = Path(tempfile.gettempdir()) / "swe_verificacao_venvs"

# a criacao do venv TEM que ser serializada: o juiz roda em 2 threads e duas
# criacoes concorrentes do MESMO venv (mesmo repo) disputam o clear/recria ->
# FileExistsError -> venv sem pip -> 'bin/pip not found' (smoke L4, 26/11)
_VENV_LOCK = threading.Lock()


# -------------------------------------------------------------------------- #
def aplicar_patch(repo: Path, patch: str) -> tuple[bool, str]:
    """Pipeline robusta — alinhada com o scorer oficial (swegemma
    container_setup.py usa git apply --recount na 1a estrategia)."""
    if not patch.strip():
        return False, "patch vazio"
    # 1a estrategia IGUAL ao scorer oficial: --recount recalcula a contagem de
    # linhas do hunk — o bug classico de LLM ('malformed patch') deixa de
    # matar patches com caminhos e contexto corretos
    r = subprocess.run(["git", "apply", "--recount", "-p1"], input=patch,
                       cwd=repo, capture_output=True, text=True)
    if r.returncode == 0:
        return True, "git apply --recount"
    for tentativa in (patch, patch + "\n"):
        r = subprocess.run(["git", "apply", "-p1"], input=tentativa, cwd=repo,
                           capture_output=True, text=True)
        if r.returncode == 0:
            return True, "git apply"
    r = subprocess.run(["patch", "-p1", "--batch", "--forward"], input=patch,
                       cwd=repo, capture_output=True, text=True)
    if r.returncode == 0:
        return True, "patch classico"
    return False, (r.stderr or r.stdout or "falhou")[:300]


def arquivos_do_patch(patch: str) -> list[str]:
    return sorted(set(re.findall(r"^\+\+\+ b/(.+)$", patch, re.MULTILINE)))


def nomes_de_teste(test_patch: str) -> list[str]:
    """Testes citados no test_patch (adicionados, modificados ou em cabecalho)."""
    nomes = set()
    for linha in test_patch.splitlines():
        m = re.match(r"^(?:[+\- ]|@@).*?def (test_\w+)", linha)
        if m:
            nomes.add(m.group(1))
    return sorted(nomes)


def _venv_para(repo: str) -> Path:
    """Venv por repositorio com system_site_packages (herda pytest-httpbin etc)."""
    chave = re.sub(r"[^a-zA-Z0-9_.-]+", "__", repo)[-80:] or "repo"
    venv_dir = VENVS / chave
    py = venv_dir / "bin" / "python"
    if py.exists():
        return venv_dir
    with _VENV_LOCK:  # 2 threads do juiz podem chegar juntos no MESMO venv
        py = venv_dir / "bin" / "python"  # re-checa: outra thread pode ter criado
        if py.exists():
            return venv_dir
        venv_dir.mkdir(parents=True, exist_ok=True)
        # replica a estrategia do harness: symlinks=True com fallback
        import venv as venv_mod

        for symlinks in (True, False):
            try:
                venv_mod.create(venv_dir, system_site_packages=True, with_pip=True,
                                clear=True, symlinks=symlinks)
                if py.exists():
                    break
            except Exception:
                # nunca engolir em silêncio: na VM o create falhava dentro do
                # processo de treino e a causa ficava invisível (26/11)
                import traceback

                print(f"[verificar_patch] venv.create falhou ({symlinks=}):\n"
                      f"{traceback.format_exc()}", file=sys.stderr, flush=True)
                continue
        if not py.exists():  # ultimo recurso: python3 do sistema
            subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True)
    return venv_dir


def _instalar_repo(venv: Path, workspace: Path, reinstalar: bool = False) -> tuple[bool, str]:
    """Instala o workspace como editavel. `reinstalar=True` força re-install.

    IMPORTANTE (viés corrigido em 22/11/2026): com venv reutilizado por repo, o
    `pip install -e` antigo aponta para uma COPIA ESTATICA do repo no site-packages.
    Sem reinstalar depois de aplicar o patch do agente, o pytest roda contra o
    codigo VELHO e fail_to_pass sai sempre vazio (falso negativo sistematico).
    """
    pip = str(venv / "bin" / "pip")
    if reinstalar:
        subprocess.run([pip, "uninstall", "-y", "-q", Path(workspace).name],
                       capture_output=True, text=True, timeout=120)
    r = subprocess.run([pip, "install", "--quiet", "pytest"], capture_output=True,
                       text=True, timeout=300)
    if r.returncode != 0:
        return False, r.stderr[-200:]
    flag = "--force-reinstall --no-deps" if reinstalar else ""
    r = subprocess.run([pip, "install", "--quiet", *flag.split(), "-e", str(workspace)],
                       capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        # fallback sem flags (alguns setups rejeitam --force-reinstall com -e)
        r = subprocess.run([pip, "install", "--quiet", "-e", str(workspace)],
                           capture_output=True, text=True, timeout=600)
    return r.returncode == 0, (r.stderr[-300:] if r.returncode else "")


def _rodar_pytest(venv: Path, workspace: Path, arquivos: list[str],
                  filtro: str | None) -> dict[str, str]:
    """Roda pytest e devolve {id_do_teste: passed|failed|skipped|error}."""
    py = str(venv / "bin" / "python")
    xml = workspace / f".junit_{uuid.uuid4().hex[:8]}.xml"
    cmd = [py, "-m", "pytest", *arquivos, "-q", "--no-header",
           "-p", "no:cacheprovider", f"--junitxml={xml.name}"]
    if filtro:
        cmd += ["-k", filtro]
    try:
        subprocess.run(cmd, cwd=workspace, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        # suite pendurada: nenhum teste passou — o scoring real (timeout_seconds)
        # tambem consideraria falha. NUNCA propagar: derrubaria o treino.
        return {}
    resultados: dict[str, str] = {}
    try:
        conteudo = xml.read_text()
        # cada testcase: <testcase .../> ou <testcase ...><filho/></testcase>
        for m in re.finditer(r'<testcase\b[^>]*?(?:/>|>(.*?)</testcase>)', conteudo, re.S):
            elemento = m.group(0)
            abertura = m.group(0).split('>', 1)[0]
            # parse de atributos (evita "name" casar dentro de "classname")
            attrs = dict(re.findall(r'([\w:-]+)="([^"]*)"', abertura))
            classname, nome = attrs.get("classname", ""), attrs.get("name", "")
            if not nome:
                continue
            status = "passed"
            if '<failure' in elemento:
                status = "failed"
            elif '<error' in elemento:
                status = "error"
            elif '<skipped' in elemento:
                status = "skipped"
            resultados[f"{classname}::{nome}"] = status
    finally:
        xml.unlink(missing_ok=True)
    return resultados


def _preparar_workspace(snapshot: Path, destino: Path) -> Path:
    destino.mkdir(parents=True, exist_ok=True)
    ws = destino / "workspace"
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir()
    with tarfile.open(snapshot) as t:
        t.extractall(ws, filter="data")
    return ws


# -------------------------------------------------------------------------- #
def verificar(snapshot: Path, test_patch: str, patch_agente: str = "",
              workspace_base: Path | None = None, manter: bool = False) -> dict:
    """Veredito completo. Devolve dict com resolved, fail_to_pass, regressoes..."""
    pasta = workspace_base or Path(tempfile.mkdtemp(prefix="verif_"))
    resultado: dict = {"resolved": False, "erro": None}

    # ---- baseline: workspace limpo + test_patch ----
    ws_base = _preparar_workspace(snapshot, pasta / "baseline")
    ok_tp, metodo = aplicar_patch(ws_base, test_patch)
    if not ok_tp:
        resultado["erro"] = f"test_patch nao aplicou no baseline ({metodo})"
        return resultado

    repo = ""
    try:
        repo = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ws_base,
                              capture_output=True, text=True).stdout.strip()
    except Exception:
        pass
    # id do repo: remote (ex.: github.com/psf/requests) ou nome do projeto
    repo_id = repo or "repo"
    if not repo:
        try:
            nome = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=ws_base,
                                  capture_output=True, text=True).stdout.strip()
            repo_id = Path(nome).name or "repo"
        except Exception:
            repo_id = "repo"

    venv = _venv_para(repo_id or "repo")
    ok, msg = _instalar_repo(venv, ws_base)
    if not ok:
        resultado["erro"] = f"instalacao do repo falhou: {msg}"
        return resultado

    arquivos = arquivos_do_patch(test_patch)
    r_base = _rodar_pytest(venv, ws_base, arquivos, None)
    resultado["baseline_total"] = len(r_base)

    # ---- depois: mesmo workspace + patch do agente ----
    if patch_agente.strip():
        ok_ag, metodo_ag = aplicar_patch(ws_base, patch_agente)
        if not ok_ag:
            resultado["erro"] = f"patch do agente nao aplicou ({metodo_ag})"
            return resultado
        resultado["patch_aplicado"] = True
        # RE-INSTALA o repo: o `-e` antigo aponta para copia estatica; sem isso o
        # pytest do "depois" roda contra o codigo antigo e o patch nunca e exercitado
        ok_re, msg_re = _instalar_repo(venv, ws_base, reinstalar=True)
        if not ok_re:
            resultado["erro"] = f"reinstalacao pos-patch falhou: {msg_re}"
            return resultado

    r_depois = _rodar_pytest(venv, ws_base, arquivos, None)
    resultado["depois_total"] = len(r_depois)

    f2p = sorted(t for t, s in r_depois.items()
                 if s == "passed" and r_base.get(t) != "passed")
    p2p_ok = sorted(t for t, s in r_depois.items()
                    if s == "passed" and r_base.get(t) == "passed")
    regressoes = sorted(t for t, s in r_depois.items()
                        if s != "passed" and r_base.get(t) == "passed")
    ainda_falhando = sorted(t for t, s in r_depois.items() if s != "passed")

    resultado.update({
        "fail_to_pass": f2p,
        "fail_to_pass_ok": len(f2p) > 0,
        "pass_to_pass_ok": len(p2p_ok),
        "regressoes": regressoes,
        "ainda_falhando": ainda_falhando,
        "resolved": bool(f2p) and not regressoes,
    })

    if not manter:
        shutil.rmtree(pasta, ignore_errors=True)
    else:
        resultado["pasta"] = str(pasta)
    return resultado


# -------------------------------------------------------------------------- #
def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Veredito SWE-Bench local")
    parser.add_argument("snapshot", help="caminho do .tgz (ou task_id se em dados/snapshots)")
    parser.add_argument("--task-id", help="busca test_patch/patch em dados/tasks.jsonl")
    parser.add_argument("--test-patch", help="arquivo com o test_patch")
    parser.add_argument("--patch", help="arquivo com o patch do agente")
    parser.add_argument("--manter", action="store_true", help="nao apagar o workspace")
    args = parser.parse_args()

    snap = Path(args.snapshot)
    candidata = TESTES / "snapshots" / f"{args.snapshot}.tgz"
    if candidata.exists():
        snap = candidata

    test_patch = ""
    patch_agente = ""
    task_id = args.task_id
    # se o argumento corresponde a um task_id conhecido, usa como task_id
    if not task_id:
        for linha in (TESTES / "tasks.jsonl").read_text().splitlines():
            if args.snapshot in linha:
                task_id = args.snapshot
                break
    if task_id:
        for linha in (TESTES / "tasks.jsonl").read_text().splitlines():
            d = json.loads(linha)
            if d["instance_id"] == task_id:
                test_patch = d.get("test_patch", "")
                break
    if args.test_patch:        test_patch = Path(args.test_patch).read_text()
    if args.patch:
        patch_agente = Path(args.patch).read_text()
    if not test_patch:
        raise SystemExit("informe --task-id ou --test-patch")

    r = verificar(snap, test_patch, patch_agente, manter=args.manter)
    print(json.dumps(r, indent=2, ensure_ascii=False))
    print("RESOLVIDA" if r["resolved"] else "NAO RESOLVIDA")


if __name__ == "__main__":
    main()
