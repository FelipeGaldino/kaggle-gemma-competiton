"""Modo livre (experimento 08): o pipeline Best-of-N + SEARCH/REPLACE para
QUALQUER pasta de codigo — sem snapshot, sem tarefas do Kaggle, sem juiz de
competicao. A verificacao usa um comando de teste que VOCE aponta (nivel 1),
ou fica "nao_verificado" (nivel 3) — o patch encaixa, e quem prova e voce.

Fluxo: listar .py da pasta -> selecionar pelos termos do problema -> N geracoes
SR via API -> converter para diff (numeros de linha por maquina) -> verificar
em copia temporaria (comando antes/depois) -> patch campeao.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import melhor_de_n as mdn
import prompts_sr as psr
import contexto as ctx

LIXO_PASTAS = {".git", ".venv", "venv", "__pycache__", "node_modules", ".pytest_cache", ".mypy_cache"}
TAM_MAX_ARQ = 40000
MAX_ARQ_CONTEXTO = 8
ORCAMENTO_PADRAO = 90000


def listar_py_pasta(pasta: Path) -> list[str]:
    """.py da pasta com caminhos relativos (separador /), sem pastas de lixo."""
    pasta = Path(pasta)
    arqs: list[str] = []
    for p in sorted(pasta.rglob("*.py")):
        rel = p.relative_to(pasta).as_posix()
        if any(part in LIXO_PASTAS for part in p.parts):
            continue
        arqs.append(rel)
    return arqs


def selecionar_por_conteudo(problema: str, pasta: Path, orcamento: int = ORCAMENTO_PADRAO) -> list[str]:
    """Top arquivos pelo corpo (termos especificos do problema; genericos
    presentes em >40% dos arquivos valem 0; teto 8; grandes fora)."""
    pasta = Path(pasta)
    tokens = {t for t in re.split(r"[^a-zA-Z0-9_.]+", problema.lower()) if len(t) >= 4}
    candidatos: list[tuple[str, int, str]] = []
    for rel in listar_py_pasta(pasta):
        p = pasta / rel
        try:
            corpo = p.read_text(errors="ignore")
        except OSError:
            continue
        if len(corpo) > TAM_MAX_ARQ:
            continue
        candidatos.append((rel, corpo.lower(), len(corpo)))
    if not candidatos:
        return []
    genericos = {
        tok for tok in tokens
        # max(1, ...): com poucos arquivos, ">40%" faria 1 arquivo (50%) virar
        # "generico" e zerar TODOS os pontos (bug que zerou o requests_7505)
        if sum(1 for _c, corpo, _s in candidatos if tok in corpo) > max(1, 0.4 * len(candidatos))
    }
    especificos = tokens - genericos
    pontuados = [(c, sum(1 for tok in especificos if tok in corpo), s) for c, corpo, s in candidatos]
    pontuados.sort(key=lambda x: (-x[1], x[2]))
    escolha, total = [], 0
    for c, _p, s in pontuados:
        if len(escolha) >= MAX_ARQ_CONTEXTO:
            break
        if total + s <= orcamento:
            escolha.append(c)
            total += s
    return escolha


def _env_para(pasta: Path) -> dict:
    """Ambiente para rodar o comando de teste: sem .pyc e com PATH priorizando
    o .venv do proprio projeto (o python do login pode NAO ter pytest —
    python3.14 do homebrew vs .venv do projeto)."""
    import os
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    partes: list[str] = []
    venv_bin = pasta / ".venv" / "bin"
    if venv_bin.exists():
        partes.append(str(venv_bin))
    env["PATH"] = ":".join(partes + [env.get("PATH", "")])
    return env


def _rodar(comando: str, cwd: Path, timeout: int = 180, env: dict | None = None) -> subprocess.CompletedProcess:
    import os
    # shell de LOGIN: o processo do MCP nao herda o PATH do usuario; -lc carrega
    # .zprofile/.bash_profile e faz python/pytest do usuario serem encontrados.
    shell = os.environ.get("SHELL") or "/bin/bash"
    if env is None:
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(  # sem .pyc: pyc velho do 1o run mascara o patch
        [shell, "-lc", comando], cwd=str(cwd), capture_output=True, text=True,
        timeout=timeout, env=env,
    )


def verificar_com_teste(pasta: Path, diff: str, comando: str, timeout: int = 180) -> dict:
    """Nivel 1 de verificacao: copia a pasta p/ temporario, roda o comando
    ANTES (bug reproduz?), aplica o diff, roda DEPOIS. resolved = falhava antes
    e passou depois. Sem diff aplicavel -> não aplica."""
    saida = {"baseline_falhou": None, "depois_passou": None, "resolved": False, "motivo": ""}
    if not diff.strip():
        saida["motivo"] = "diff_vazio"
        return saida
    tmp = Path(tempfile.mkdtemp(prefix="bestof_verif_"))
    try:
        shutil.copytree(
            pasta, tmp / "repo",
            ignore=shutil.ignore_patterns(*LIXO_PASTAS),
            dirs_exist_ok=True,
        )
        repo = tmp / "repo"
        env = _env_para(repo)

        antes = _rodar(comando, repo, timeout, env=env)
        saida["baseline_falhou"] = antes.returncode != 0
        saida["antes_fim"] = (antes.stdout + antes.stderr)[-300:]
        if not saida["baseline_falhou"]:
            saida["motivo"] = "sem_reproducao"   # comando ja passa: nada a corrigir
            return saida

        aplica = subprocess.run(
            ["git", "apply", "--recount", "-"], input=diff, text=True,
            cwd=str(repo), capture_output=True, timeout=60,
        )
        if aplica.returncode != 0:
            saida["motivo"] = f"patch nao aplicou: {aplica.stderr[:150]}"
            return saida

        depois = _rodar(comando, repo, timeout, env=env)
        saida["depois_passou"] = depois.returncode == 0
        saida["depois_fim"] = (depois.stdout + depois.stderr)[-300:]
        saida["resolved"] = saida["baseline_falhou"] and saida["depois_passou"]
        return saida
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def corrigir(
    problema: str,
    pasta: Path,
    teste_comando: str = "",
    n: int = 3,
    chave: str = "",
    modelo: str = None,
    base_url: str = None,
    temperatura: float = 0.8,
    gerar=None,
) -> dict:
    """Pipeline completo em qualquer pasta. Com teste_comando -> status
    'verificado' (resolved True/False); sem -> 'nao_verificado' (o patch
    encaixa, a prova e sua)."""
    pasta = Path(pasta).resolve()
    modelo = modelo or mdn.DEFAULT_MODELO
    base_url = base_url or mdn.DEFAULT_BASE_URL

    escolhidos = selecionar_por_conteudo(problema, pasta)
    if not escolhidos:
        return {"status": "erro", "motivo": "nenhum .py utilizavel na pasta", "resolved": None, "diff": ""}
    conteudos = {c: (pasta / c).read_text(errors="ignore") for c in escolhidos}
    contexto = ctx.montar_contexto(conteudos)
    mensagens = psr.montar_mensagens_sr(problema, contexto)

    def gerar_padrao(msgs):
        return mdn.chamar_modelo_com_uso(
            msgs, modelo=modelo, base_url=base_url, chave=chave, temperatura=temperatura
        )
    gerar = gerar or gerar_padrao

    usos: list[dict] = []

    def gerar_contado(msgs):
        texto, uso = gerar(msgs)
        usos.append(uso or {})
        return texto

    textos = [gerar_contado(mensagens) for _ in range(max(1, n))]
    patches = []
    vistos = set()
    for t in textos:
        d = psr.sr_para_diff(conteudos, t)
        if d and d not in vistos:
            patches.append(d)
            vistos.add(d)
    custo = round(sum(mdn.custo_usd(u) for u in usos), 6)
    base = {
        "pasta": str(pasta),
        "problema": problema[:200],
        "contexto_arquivos": escolhidos,
        "chamadas_api": len(usos),
        "tokens_in": sum(u.get("prompt_tokens") or 0 for u in usos),
        "tokens_out": sum(u.get("completion_tokens") or 0 for u in usos),
        "custo_usd": custo,
        "candidatos_diff": len(patches),
        "resolved": None,
        "diff": "",
    }

    if not patches:
        base.update({"status": "erro", "motivo": "nenhum bloco SEARCH/REPLACE aproveitavel"})
        return base

    if not teste_comando:
        base.update({"status": "nao_verificado", "diff": patches[0],
                     "motivo": "sem comando de teste: patch encaixa, a prova e sua"})
        return base

    for diff in patches:
        ver = verificar_com_teste(pasta, diff, teste_comando)
        if ver.get("resolved"):
            base.update({"status": "verificado", "resolved": True, "diff": diff,
                         "verificacao": ver})
            return base
    # nenhum resolveu: devolve o 1o com o motivo honesto da ultima tentativa
    base.update({"status": "verificado", "resolved": False, "diff": patches[0],
                 "verificacao": ver, "motivo": ver.get("motivo", "nenhum candidato resolveu")})
    return base


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Best-of-N SEARCH/REPLACE em qualquer pasta")
    parser.add_argument("--problema", required=True)
    parser.add_argument("--pasta", required=True)
    parser.add_argument("--teste", default="", help="comando que FALHA com o bug e passa com o fix")
    parser.add_argument("--n", type=int, default=3)
    parser.add_argument("--modelo", default=mdn.DEFAULT_MODELO)
    parser.add_argument("--base-url", default=mdn.DEFAULT_BASE_URL)
    args = parser.parse_args()

    mdn.carregar_env()
    resultado = corrigir(
        args.problema, Path(args.pasta), teste_comando=args.teste, n=args.n,
        chave=mdn.chave_api(), modelo=args.modelo, base_url=args.base_url,
    )
    print(json.dumps({k: v for k, v in resultado.items() if k != "diff"}, ensure_ascii=False, indent=2))
    if resultado.get("diff"):
        print("\n--- PATCH CAMPEAO ---")
        print(resultado["diff"])
