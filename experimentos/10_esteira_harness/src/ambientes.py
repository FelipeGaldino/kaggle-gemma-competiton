#!/usr/bin/env python3
"""Ambiente de testes POR TAREFA — um "overlay" de dependências versionadas.

O problema (medido na calibração de 28/11): o juiz local usa UM venv por repo e
instala o repo com `--no-deps`. Para o fastapi isso não basta: o snapshot de
outubro/2025 pede `starlette>=0.40,<0.49` e `dirty-equals==0.9.0`, e o venv
tem outra starlette (a `FastAPI()` nem chega a ser instanciada:
`Router.__init__() got an unexpected keyword argument 'on_startup'`) e nenhum
`dirty_equals`. Resultado: o patch OFICIAL reprova → a tarefa é injulgável →
todo "✗" em fastapi dos painéis anteriores era ambiente, não modelo.

A receita está no PRÓPRIO snapshot (`requirements-tests.txt`, extras do
`pyproject.toml`). Este módulo cria, uma vez por tarefa, um venv limpo com
essas dependências (rede só aqui, no setup — nunca durante o agente) e devolve
o `site-packages` dele como overlay:

  juiz      o subprocess do juiz roda com PYTHONPATH=<overlay>
  sandbox   um .pth no venv do sandbox põe <overlay> antes do .venv do projeto

O pacote do repo em si NÃO fica no overlay (o link editável é removido na
instalação): o código testado é sempre o do workspace.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from sandbox_fiel import RAIZ

AMBIENTES = RAIZ / "experimentos" / "10_esteira_harness" / "resultados" / "ambientes"
SNAPSHOTS = RAIZ / "data-tests" / "snapshots"

# arquivos de requisitos de teste, do mais específico ao mais genérico
CANDIDATOS_REQUISITOS = (
    "requirements-tests.txt", "requirements-testing.txt", "requirements-test.txt",
    "test-requirements.txt", "tests/requirements.txt", "requirements/dev.txt",
    "requirements/dev-dependencies.txt", "dev-requirements.txt",
)
EXTRAS_DE_TESTE = ("test", "tests", "testing", "all", "dev")
# módulo -> nome no PyPI, quando o nome de importação não é o nome do pacote
MODULO_PARA_PYPI = {
    "yaml": "pyyaml", "dotenv": "python-dotenv", "dateutil": "python-dateutil", "PIL": "pillow",
    "jwt": "pyjwt", "multipart": "python-multipart", "async_timeout": "async-timeout",
    "sklearn": "scikit-learn", "cv2": "opencv-python", "attr": "attrs", "docutils": "docutils",
    "pytest_asyncio": "pytest-asyncio", "pytest_timeout": "pytest-timeout", "pytest_cov": "pytest-cov",
    "pytest_httpbin": "pytest-httpbin", "pytest_xdist": "pytest-xdist", "dirty_equals": "dirty-equals",
    "setuptools": "setuptools", "sqlalchemy": "sqlalchemy", "xmlschema": "xmlschema",
}
# muda quando a RECEITA muda: invalida os overlays (e as falhas) já em cache
VERSAO = 5
SEM_DATA = {"pip", "setuptools", "wheel", "pkg-resources"}


def receita_da_tarefa(fonte: Path) -> dict[str, Any] | None:
    """O que instalar para os testes desta tarefa, lendo o próprio snapshot."""
    reqs = [n for n in CANDIDATOS_REQUISITOS if (fonte / n).is_file()]
    extras: list[str] = []
    pyproject = fonte / "pyproject.toml"
    if pyproject.is_file():
        try:
            import tomllib

            proj = tomllib.loads(pyproject.read_text(errors="replace")).get("project") or {}
            disponiveis = set((proj.get("optional-dependencies") or {}))
            extras = [e for e in EXTRAS_DE_TESTE if e in disponiveis]
        except Exception:  # noqa: BLE001
            extras = []
    if not reqs and not extras:
        # sem arquivo de requisitos e sem extra de testes (ex.: rich, projeto poetry
        # antigo): instala o projeto COM as dependências de runtime e descobre as
        # de teste pelos ImportErrors da coleta
        return {"requisitos": [], "extras": [], "args": ["-e", "."], "descobrir": True}
    # caminhos RELATIVOS: o pip roda com cwd=<fonte> para que um `-e .` dentro
    # do arquivo de requisitos aponte para o snapshot (e não para o cwd de quem chamou)
    args: list[str] = []
    for r in reqs:
        args += ["-r", r]
    if extras:
        args += ["-e", f".[{','.join(extras)}]"]
    return {"requisitos": reqs, "extras": extras, "args": args, "descobrir": False}


def _data_de_corte(tarefa: str) -> datetime | None:
    """A data em que a tarefa foi criada (tasks.jsonl) — nada publicado depois
    disso existia quando o bug foi corrigido."""
    for linha in (RAIZ / "data-tests" / "tasks.jsonl").read_text().splitlines():
        if linha.strip():
            d = json.loads(linha)
            if d.get("instance_id") == tarefa and d.get("created_at"):
                try:
                    return datetime.fromisoformat(d["created_at"].replace("Z", "+00:00"))
                except ValueError:
                    return None
    return None


def _versoes_ate(instalados: dict[str, str], corte: datetime) -> dict[str, str]:
    """Dos pacotes instalados, os que são MAIS NOVOS que a data de corte, com a
    última versão publicada até ela. Pacotes já antigos ficam como estão —
    assim a fixação nunca briga com um `==` do próprio repositório.
    É o equivalente caseiro do wheelhouse fixado do Kaggle."""
    import urllib.request

    from packaging.version import InvalidVersion, parse

    def _quando(arquivos: list[dict]) -> datetime | None:
        for a in arquivos:
            try:
                return datetime.fromisoformat(str(a.get("upload_time_iso_8601") or "").replace("Z", "+00:00"))
            except ValueError:
                continue
        return None

    saida: dict[str, str] = {}
    for nome, atual in instalados.items():
        try:
            req = urllib.request.Request(f"https://pypi.org/pypi/{nome}/json",
                                         headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=25) as resp:
                lancamentos = json.loads(resp.read()).get("releases") or {}
        except Exception:  # noqa: BLE001 — sem rede ou pacote fora do PyPI: fica a versão instalada
            continue
        data_atual = _quando(lancamentos.get(atual) or [])
        if data_atual is None or data_atual <= corte:
            continue
        melhores: list[tuple[Any, str]] = []
        for versao, arquivos in lancamentos.items():
            try:
                v = parse(versao)
            except InvalidVersion:
                continue
            quando = _quando(arquivos)
            if v.is_prerelease or not arquivos or quando is None or quando > corte:
                continue
            if any(a.get("yanked") for a in arquivos):
                continue
            melhores.append((v, versao))
        if melhores:
            saida[nome] = max(melhores)[1]
    return saida


def _fixar_por_data(venv: Path, receita: dict[str, Any], corte: datetime, arquivo_restricoes: Path, arq) -> dict[str, str]:
    """Rebaixa para as versões da época do snapshot só o que é mais novo que ele."""
    pip = str(venv / "bin" / "pip")
    congelado = subprocess.run([pip, "freeze", "--disable-pip-version-check"], capture_output=True, text=True)
    instalados = {}
    for l in congelado.stdout.splitlines():
        if "==" in l:
            nome, versao = l.split("==", 1)
            if nome.strip().lower() not in SEM_DATA and "@" not in versao:
                instalados[nome.strip()] = versao.strip()
    alvo = _versoes_ate(instalados, corte)
    if alvo:
        arquivo_restricoes.write_text("".join(f"{n}=={v}\n" for n, v in sorted(alvo.items(), key=lambda kv: kv[0].lower())))
        subprocess.run([pip, "install", "--quiet", "--disable-pip-version-check",
                        *[f"{n}=={v}" for n, v in alvo.items()]],
                       stdout=arq, stderr=subprocess.STDOUT, text=True, timeout=1500)
    return alvo


def _nome_pypi(modulo: str) -> str:
    return MODULO_PARA_PYPI.get(modulo, modulo.replace("_", "-").lower())


def _descobrir_deps_de_teste(venv: Path, fonte: Path, pacote: str, arquivos_teste: list[str], arq) -> list[str]:
    """Roda a coleta do pytest e instala o que faltar (`No module named 'x'`),
    até a coleta limpar ou completar 6 voltas. Só dependências FORA do repo."""
    py = str(venv / "bin" / "python")
    pip = str(venv / "bin" / "pip")
    alvo = arquivos_teste or ["tests"]
    instalados: list[str] = []
    for _ in range(6):
        r = subprocess.run([py, "-m", "pytest", *alvo, "--co", "-q", "-p", "no:cacheprovider", "--no-header"],
                           cwd=fonte, capture_output=True, text=True, timeout=600)
        modulos = {m.split(".")[0] for m in re.findall(r"No module named '([\w.]+)'", r.stdout + r.stderr)}
        modulos.discard(pacote)
        if not modulos:
            break
        # módulo da stdlib não é dependência (o teste é no python desta esteira,
        # não no venv do overlay: a disponibilidade relevante é a do overlay)
        nomes = [_nome_pypi(m) for m in sorted(modulos) if m not in sys.stdlib_module_names]
        if not nomes:
            break
        arq.write(f"\ncoleta sem import: {r.stdout[-600:]}\ninstalando por ImportError: {nomes}\n")
        subprocess.run([pip, "install", "--quiet", "--disable-pip-version-check", *nomes],
                       cwd=fonte, stdout=arq, stderr=subprocess.STDOUT, text=True, timeout=900)
        instalados += nomes
    return instalados


def _extrair_snapshot(tarefa: str, destino: Path) -> Path:
    with tarfile.open(SNAPSHOTS / f"{tarefa}.tgz") as t:
        t.extractall(destino, filter="data")
    return destino


def site_packages_do(venv: Path) -> Path | None:
    return next(venv.glob("lib/python*/site-packages"), None)


def overlay_da(tarefa: str, *, forcar: bool = False, log=None) -> Path | None:
    """Cria (uma vez) e devolve o site-packages do ambiente da tarefa; None se
    não há receita ou a instalação falhou. Nunca usa o .venv do projeto."""
    raiz = AMBIENTES / tarefa
    marcador = raiz / "overlay.json"
    if marcador.exists() and not forcar:
        try:
            dados = json.loads(marcador.read_text())
        except ValueError:
            dados = {}
        if dados.get("versao") == VERSAO:
            sp = Path(dados["site_packages"]) if dados.get("site_packages") else None
            return sp if sp and sp.is_dir() else None
    import shutil

    shutil.rmtree(raiz, ignore_errors=True)
    fonte_raiz = Path(tempfile.mkdtemp(prefix="esteira_fonte_"))
    raiz.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    try:
        fonte = _extrair_snapshot(tarefa, fonte_raiz / "ws")
        receita = receita_da_tarefa(fonte)
        if receita is None:
            marcador.write_text(json.dumps({"tarefa": tarefa, "versao": VERSAO, "ok": False,
                                            "motivo": "sem receita de testes no snapshot"}))
            if log:
                log(f"    overlay {tarefa}: sem receita de testes no snapshot")
            return None
        venv = raiz / "venv"
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True, capture_output=True, text=True)
        pip = str(venv / "bin" / "pip")
        pacote = tarefa.rsplit("_", 1)[0]
        descobertas: list[str] = []
        with (raiz / "instalacao.log").open("w") as arq:
            r = subprocess.run([pip, "install", "--quiet", "--disable-pip-version-check", *receita["args"], "pytest"],
                               cwd=fonte, stdout=arq, stderr=subprocess.STDOUT, text=True, timeout=1500)
            # tira o link editável do repo: no overlay ficam SÓ as dependências
            subprocess.run([pip, "uninstall", "-y", "-q", pacote], cwd=fonte,
                           stdout=arq, stderr=subprocess.STDOUT, text=True)
        if r.returncode == 0 and receita.get("descobrir"):
            with (raiz / "descoberta.log").open("w") as arq:
                try:
                    registro = next((json.loads(l) for l in (RAIZ / "data-tests" / "tasks.jsonl").read_text().splitlines()
                                     if l.strip() and json.loads(l).get("instance_id") == tarefa), {})
                    import re as _re

                    alvos = sorted(set(_re.findall(r"^\+\+\+ b/(tests?/\S+\.py)$", registro.get("test_patch", ""), _re.M)))
                    descobertas = _descobrir_deps_de_teste(venv, fonte, pacote, alvos, arq)
                except Exception as exc:  # noqa: BLE001
                    arq.write(f"\ndescoberta falhou: {type(exc).__name__}: {exc}\n")
                    descobertas = []
        # dependências da ÉPOCA do snapshot: "latest" quebra com aviso→erro
        # (fastapi 10/2025 + anyio de 2026: DeprecationWarning vira erro de coleta)
        fixadas: dict[str, str] = {}
        corte = _data_de_corte(tarefa)
        if r.returncode == 0 and corte is not None:
            with (raiz / "fixacao.log").open("w") as arq:
                try:
                    fixadas = _fixar_por_data(venv, receita, corte, raiz / "versoes_da_epoca.txt", arq)
                except Exception as exc:  # noqa: BLE001
                    arq.write(f"\nfixacao por data falhou: {type(exc).__name__}: {exc}\n")
        sp = site_packages_do(venv)
        if r.returncode != 0 or sp is None:
            marcador.write_text(json.dumps({"tarefa": tarefa, "versao": VERSAO, "ok": False, "motivo": "pip install falhou",
                                            "requisitos": receita["requisitos"], "extras": receita["extras"]}))
            if log:
                log(f"    overlay {tarefa}: pip install falhou (ver {raiz / 'instalacao.log'})")
            return None
        marcador.write_text(json.dumps({
            "tarefa": tarefa, "versao": VERSAO, "ok": True, "site_packages": str(sp), "venv": str(venv),
            "requisitos": receita["requisitos"], "extras": receita["extras"], "descobertas": descobertas,
            "data_de_corte": corte.isoformat() if corte else None,
            "fixadas": fixadas, "segundos": round(time.time() - t0, 1)}, indent=2, ensure_ascii=False))
        if log:
            log(f"    overlay {tarefa}: pronto em {time.time() - t0:.0f}s "
                f"({', '.join(receita['requisitos'] + ['[' + ','.join(receita['extras']) + ']'] * bool(receita['extras']))})")
        return sp
    except Exception as exc:  # noqa: BLE001
        marcador.write_text(json.dumps({"tarefa": tarefa, "versao": VERSAO, "ok": False,
                                        "motivo": f"{type(exc).__name__}: {exc}"[:300]}))
        if log:
            log(f"    overlay {tarefa}: {type(exc).__name__}: {exc}"[:200])
        return None
    finally:
        shutil.rmtree(fonte_raiz, ignore_errors=True)


def pythonpath_com(overlay: Path | None) -> None:
    """Põe o overlay na frente do PYTHONPATH do processo (vale para os pytest
    que o juiz spawnar). O código do repo continua vindo do workspace."""
    import os

    if overlay is None:
        return
    atual = os.environ.get("PYTHONPATH", "")
    os.environ["PYTHONPATH"] = str(overlay) + (os.pathsep + atual if atual else "")
