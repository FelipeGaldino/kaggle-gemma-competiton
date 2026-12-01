#!/usr/bin/env python3
"""Agente test-driven isolado — a solucao SEM o harness ADK do Kaggle.

Diferenca para tudo que fizemos antes (01/05/06/07): aqui o agente VERIFICA
cada edicao antes de entregar, usando o que o sandbox real tambem oferece:

    LER <caminho>      -> le arquivo com numeros de linha
    RODAR <comando>    -> roda shell no workspace (venv do repo no PATH)
    EDITAR             -> blocos SEARCH/REPLACE estilo aider
    PRONTO             -> fecha; `git diff HEAD` vira o patch

O ciclo e: ler -> entender -> EDITAR -> RODAR (repro/pytest) -> ler o ERRO
real -> corrigir -> so entregar depois de verificar. E a prova de conceito
do gargalo G9 (logica errada no arquivo certo, 7/10 das falhas do painel).

Reaproveita SEM copiar: cliente GLM de 08_bestof_api (melhor_de_n) e juiz +
workspace de comum/src (verificar_patch). Veredicto final = juiz completo
(baseline vs patch com test_patch oculto) — igual ao scorer oficial.

Uso:
    ./.venv/bin/python experimentos/09_test_driven/src/agente_test_driven.py \
        --tarefa requests_6592 [--max-voltas 8] [--temperatura 0.2]
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path


def _achar_raiz() -> Path:
    p = Path(__file__).resolve()
    for pai in (p, *p.parents):
        if (pai / "config.py").exists():
            return pai
    raise RuntimeError("raiz do projeto (config.py) nao encontrada")


RAIZ = _achar_raiz()
sys.path.insert(0, str(RAIZ / "experimentos" / "08_bestof_api" / "src"))
sys.path.insert(0, str(RAIZ / "experimentos" / "comum" / "src"))

from melhor_de_n import (  # noqa: E402
    DEFAULT_BASE_URL,
    DEFAULT_MODELO,
    ErroAPI,
    carregar_env,
    chamar_modelo_com_uso,
    chave_api,
    custo_usd,
)
from verificar_patch import (  # noqa: E402
    _instalar_repo,
    _preparar_workspace,
    _venv_para,
    verificar,
)

TESTES = RAIZ / "data-tests"
EXECUCAO_RAIZ = RAIZ / "experimentos" / "09_test_driven" / "execucoes"

CAP_LINHAS_LER = 400
CAP_STDOUT = 4000
TIMEOUT_COMANDO = 120

SYSTEM_PROMPT = """You are an autonomous software engineer fixing a real GitHub \
issue in a Python repository checked out at {workspace} (git repo, uncommitted \
changes become the final patch).

You interact ONLY through these commands. Respond with EXACTLY ONE command per \
turn, nothing else:

LER <relative-path> [first-line last-line]
  -> file content with line numbers (max {cap_ler} lines).
RODAR <shell-command>
  -> runs bash in the repo root (timeout {timeout}s, output capped). A venv with \
the repo installed is first in PATH, so `python` and `python -m pytest` work.
EDITAR (then a new line, then one or more blocks:)
<<<<<<< SEARCH
(exact lines copied from the file — respect indentation)
=======
(replacement lines)
>>>>>>> REPLACE
  -> applies each block. A block that does not match exactly FAILS and is \
reported back; other blocks still apply.
PRONTO
  -> finish and submit your patch.

WORKFLOW (test-driven: verify before submitting):
1. Locate the code: RODAR grep -rn "<symbol>" --include="*.py" -l | head -20
2. LER the relevant file(s).
3. EDITAR a minimal change.
4. RODAR a repro or the related tests, e.g.:
     RODAR python -m pytest tests/ -k <keyword> -q
   or a direct check: RODAR python -c "..."
5. READ the output. If it fails, fix and re-verify. Submit (PRONTO) only after \
verification passes or you are out of turns. NEVER submit an unverified guess \
when a turn remains.
Rules: never invent code you have not read; keep edits minimal; never modify \
existing tests."""


# ---------------------------------------------------------------- protocolo #
def mapa_do_repo(ws: Path, limite_linhas: int = 60) -> str:
    """Mapa de simbolos — padrao repomap do aider, versao stdlib ast.
    O modelo ve classes/funcoes com linha ANTES de decidir onde mexer
    (ataca o erro de escopo: requests_6757 foi para o CI, 6757/6644).
    Funciona offline, sem dependencia — pode ate subir na submissao."""
    import ast

    linhas: list[str] = []

    def simbolos_do_arvore(arvore: ast.AST) -> list[str]:
        saida = []
        for no in arvore.body if isinstance(arvore, ast.Module) else []:
            if isinstance(no, ast.ClassDef):
                metodos = [n.name for n in no.body
                           if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                corpo = f"class {no.name}: {', '.join(metodos[:8])}"
                saida.append(f"  {corpo}:{no.lineno}")
            elif isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = ", ".join(a.arg for a in no.args.args[:6])
                saida.append(f"  def {no.name}({args}):{no.lineno}")
        return saida

    for caminho in sorted(ws.rglob("*.py")):
        if len(linhas) >= limite_linhas:
            break
        rel = caminho.relative_to(ws)
        partes = [p for p in rel.parts if not p.startswith(".")]
        if len(partes) != len(rel.parts) or rel.parts[0].startswith("."):
            continue
        try:
            arvore = ast.parse(caminho.read_text(errors="replace"))
        except (SyntaxError, OSError, ValueError):
            continue
        simb = simbolos_do_arvore(arvore)
        if simb:
            linhas.append(f"{rel}")
            linhas.extend(simb[:14])
    return "\n".join(linhas[:limite_linhas])


def arvore_do_repo(ws: Path, limite: int = 80) -> str:
    entradas: list[str] = []
    for caminho in sorted(ws.rglob("*.py")):
        rel = caminho.relative_to(ws)
        if any(p.startswith(".") for p in rel.parts):
            continue
        entradas.append(str(rel))
        if len(entradas) >= limite:
            break
    return "\n".join(entradas)


def ler_arquivo(ws: Path, alvo: str, inicio: int = 0, fim: int | None = None) -> str:
    caminho = (ws / alvo).resolve()
    if not str(caminho).startswith(str(ws.resolve())) or not caminho.is_file():
        return f"ERRO: arquivo nao encontrado ou fora do workspace: {alvo}"
    linhas = caminho.read_text(errors="replace").splitlines()
    a = max(int(inicio) - 1, 0) if inicio else 0
    b = min(int(fim), len(linhas)) if fim else min(a + CAP_LINHAS_LER, len(linhas))
    cortado = linhas[a:b]
    corpo = "\n".join(f"{i+1:4d}| {l}" for i, l in enumerate(cortado, start=a))
    if b < len(linhas):
        corpo += f"\n... ({len(linhas) - b} linhas restantes; peca um intervalo: LER {alvo} {b+1} {b+150})"
    return corpo


def _acao_da_resposta(texto: str) -> tuple[str, str]:
    """Acha a 1a linha que comeca com um comando do protocolo (o modelo as
    vezes enfeita com markdown antes). Devolve (acao, corpo desde essa linha)."""
    for linha in texto.splitlines():
        m = re.match(r"^\s*(LER|RODAR|EDITAR|PRONTO)\b(.*)$", linha)
        if m:
            return m.group(1), texto[texto.index(linha):]
    return "", texto


def rodar_comando(ws: Path, venv: Path, comando: str) -> str:
    env = dict(os.environ)
    env["PATH"] = f"{venv / 'bin'}:{env.get('PATH', '')}"
    try:
        r = subprocess.run(["bash", "-c", comando], cwd=ws, capture_output=True,
                           text=True, timeout=TIMEOUT_COMANDO, env=env)
    except subprocess.TimeoutExpired:
        return f"TIMEOUT ({TIMEOUT_COMANDO}s): comando interrompido."
    saida = (r.stdout + ("\n" + r.stderr if r.stderr.strip() else "")).strip()
    if len(saida) > CAP_STDOUT:
        saida = saida[-CAP_STDOUT:]  # mantem o FIM: onde pytest resume falhas
    return f"exit={r.returncode}\n{saida if saida else '(sem saida)'}"


_BLOCOS = re.compile(
    r"<<<<<<< SEARCH\n(.*?)\n?=======\n(.*?)\n?>>>>>>> REPLACE", re.S)


def extrair_blocos(texto: str) -> list[tuple[str, str]]:
    return [(m.group(1), m.group(2)) for m in _BLOCOS.finditer(texto)]


def aplicar_editar(ws: Path, texto: str) -> tuple[str, list[str]]:
    blocos = extrair_blocos(texto)
    if not blocos:
        return ("ERRO: nenhum bloco SEARCH/REPLACE reconhecido. Formato:\n"
                "EDITAR\n<<<<<<< SEARCH\n...\\n=======\\n...\\n>>>>>>> REPLACE"), []
    relatorio = []
    editados: list[str] = []
    arquivos = {}
    for m in re.finditer(r"(?:^|\n)([\w./-]+\.\w+)\n(<<<<<<< SEARCH)", texto):
        arquivos[m.end(2)] = m.group(1)  # caminho citado logo antes do 1o bloco
    alvo_padrao = arquivos.get(min(arquivos)) if arquivos else ""
    for i, (busca, troca) in enumerate(blocos, 1):
        alvo = alvo_padrao if i == 1 and alvo_padrao else _arquivo_do_bloco(ws, busca)
        if not alvo:
            relatorio.append(f"bloco {i}: ERRO — nao encontrei o arquivo do SEARCH (cite o caminho antes do bloco)")
            continue
        caminho = ws / alvo
        if not caminho.is_file():
            relatorio.append(f"bloco {i}: ERRO — {alvo} nao existe")
            continue
        conteudo = caminho.read_text(errors="replace")
        novo, ok = _substituir(conteudo, busca, troca)
        if ok:
            caminho.write_text(novo)
            if alvo not in editados:
                editados.append(alvo)
            relatorio.append(f"bloco {i}: OK em {alvo}")
        else:
            relatorio.append(
                f"bloco {i}: FALHOU em {alvo} — SEARCH nao casou. Copie as linhas "
                f"EXATAS do arquivo (mesma indentacao); use LER para conferir.")
    return "\n".join(relatorio), editados


def _arquivo_do_bloco(ws: Path, busca: str) -> str:
    """Acha o arquivo que contem as primeiras linhas do SEARCH.
    Varre TODOS os arquivos de codigo/texto — nao só *.py (o modelo pode
    editar workflow YAML, toml, cfg; requests_6757, 28/11)."""
    pista = [l.strip() for l in busca.splitlines() if l.strip()][:1]
    if not pista:
        return ""
    EXTENSOES = {".py", ".yml", ".yaml", ".toml", ".cfg", ".ini", ".cfg",
                 ".json", ".js", ".ts", ".sh", ".rst", ".md", ".txt",
                 ".cfg", ".pyx", ".pxd", ".c", ".h", ".cfg"}
    for caminho in ws.rglob("*"):
        if (not caminho.is_file()
                or any(p.startswith(".") for p in caminho.parts)
                or caminho.suffix.lower() not in EXTENSOES):
            continue
        try:
            if pista[0] in caminho.read_text(errors="replace"):
                return str(caminho.relative_to(ws))
        except OSError:
            continue
    return ""


def _substituir(conteudo: str, busca: str, troca: str) -> tuple[str, bool]:
    busca_n = busca.replace("\r\n", "\n").rstrip("\n")
    troca_n = troca.replace("\r\n", "\n")
    if busca_n in conteudo:
        return conteudo.replace(busca_n, troca_n, 1), True
    # fallback flexivel: casamento ignora indentacao inicial/espacos no fim;
    # a troca e RE-INDENTADA pela diferenca (estilo casamento do aider)
    linhas_busca = [re.sub(r"^[ \t]+", "", l).rstrip() for l in busca_n.splitlines()]
    linhas_conteudo = conteudo.splitlines()
    n = len(linhas_busca)
    for i in range(len(linhas_conteudo) - n + 1):
        janela = [re.sub(r"^[ \t]+", "", l).rstrip() for l in linhas_conteudo[i:i + n]]
        if janela != linhas_busca:
            continue
        ws_arquivo = linhas_conteudo[i][:len(linhas_conteudo[i]) - len(linhas_conteudo[i].lstrip())]
        ws_busca = busca_n.splitlines()[0][:len(busca_n.splitlines()[0]) - len(busca_n.splitlines()[0].lstrip())]
        troca_reindent = [
            ws_arquivo + " " * max(0, len(l) - len(l.lstrip()) - len(ws_busca)) + l.lstrip()
            for l in troca_n.splitlines()
        ]
        saida = linhas_conteudo[:i] + troca_reindent + linhas_conteudo[i + n:]
        return "\n".join(saida) + ("\n" if conteudo.endswith("\n") else ""), True
    return conteudo, False


# ------------------------------------------------------------------- agente #
def patch_do_workspace(ws: Path, arquivos: list[str] | None = None) -> str:
    """Captura `git diff HEAD` (igual submit_patch). Com `arquivos`, filtra
    para os arquivos que o agente editou — essencial porque a extracao do
    snapshot no macOS altera symlinks de teste (ex.: tests/certs/*/ca) e o
    diff cheio sai CONTAMINADO: git apply recusa patch com symlink e o
    scorer descartaria o patch INTEIRO, mesmo com o fix correto dentro.
    Arquivos sob tests/ sao descartados: os testes ocultos do scorer
    (test_patch) os sobrescrevem, e editar testes conflita na aplicacao
    (requests_7309, 28/11: '4 out of 4 hunks ignored'). Sem edicao de
    producao, o patch honesto e VAZIO — nunca o diff cheio contaminado."""
    subprocess.run(["git", "add", "-N", "."], cwd=ws, capture_output=True)
    if arquivos is not None:
        arquivos = [a for a in arquivos if not a.split("/")[-1].startswith("test_")
                    and not a.startswith("tests/")]
        if not arquivos:
            return ""
        r = subprocess.run(["git", "diff", "HEAD", "--"] + arquivos, cwd=ws,
                           capture_output=True, text=True)
        return r.stdout
    r = subprocess.run(["git", "diff", "HEAD"], cwd=ws, capture_output=True, text=True)
    return r.stdout


def rodar_tarefa(
    tarefa_id: str,
    *,
    max_voltas: int = 12,
    temperatura: float = 0.2,
    max_tokens: int = 4096,
    modelo: str = DEFAULT_MODELO,
    base_url: str = DEFAULT_BASE_URL,
    max_voltas_sem_ganho: int = 4,
) -> dict:
    carregar_env()
    chave = chave_api()

    registro = None
    for linha in (TESTES / "tasks.jsonl").read_text().splitlines():
        d = json.loads(linha)
        if d["instance_id"] == tarefa_id:
            registro = d
            break
    if registro is None:
        raise SystemExit(f"tarefa {tarefa_id} nao esta em data-tests/tasks.jsonl")
    snapshot = TESTES / "snapshots" / f"{tarefa_id}.tgz"
    if not snapshot.exists():
        raise SystemExit(f"snapshot ausente: {snapshot}")

    estampa = datetime.now().strftime("%Y%m%d_%H%M%S")
    pasta = EXECUCAO_RAIZ / f"{estampa}_{tarefa_id}"
    pasta.mkdir(parents=True, exist_ok=True)
    log_voltas = pasta / "log_voltas.jsonl"

    def registrar(evento: dict) -> None:
        with log_voltas.open("a") as arq:
            arq.write(json.dumps(evento, ensure_ascii=False) + "\n")

    ws = _preparar_workspace(snapshot, pasta / "sandbox")
    venv = _venv_para(registro.get("repo", "repo"))
    ok_inst, msg_inst = _instalar_repo(venv, ws)
    if not ok_inst:
        raise SystemExit(f"instalacao do repo falhou: {msg_inst}")

    mensagens = [
        {"role": "system", "content": SYSTEM_PROMPT.format(
            workspace=ws, cap_ler=CAP_LINHAS_LER, timeout=TIMEOUT_COMANDO)},
        {"role": "user", "content": (
            f"Repository: {registro.get('repo', '?')}\n\n"
            f"Symbol map (classes/functions with line numbers — the bug is "
            f"usually fixed where the value is produced):\n{mapa_do_repo(ws)}\n\n"
            f"Issue:\n{registro.get('problem_statement', '')}")}
    ]
    registrar({"evento": "inicio", "tarefa": tarefa_id, "workspace": str(ws),
               "max_voltas": max_voltas})

    patch, motivo_fim, voltas = "", "", 0
    voltas_sem_ganho = 0
    ultimo_patch_tamanho = 0
    editados: list[str] = []
    ultima_edicao = 0
    verificou_depois = False
    consumo = {"chamadas": 0, "tokens_entrada": 0, "tokens_saida": 0,
               "custo_usd": 0.0, "por_volta": []}
    for volta in range(1, max_voltas + 1):
        voltas = volta
        try:
            resposta, uso = chamar_modelo_com_uso(
                mensagens, modelo=modelo, base_url=base_url, chave=chave,
                temperatura=temperatura, max_tokens=max_tokens)
        except ErroAPI as exc:
            registrar({"evento": "erro_api", "volta": volta, "detalhe": str(exc)})
            motivo_fim = f"erro de API na volta {volta}: {exc}"
            break
        tin = uso.get("prompt_tokens") or 0
        tout = uso.get("completion_tokens") or 0
        custo_volta = custo_usd(uso)
        consumo["chamadas"] += 1
        consumo["tokens_entrada"] += tin
        consumo["tokens_saida"] += tout
        consumo["custo_usd"] += custo_volta
        consumo["por_volta"].append(
            {"volta": volta, "tokens_entrada": tin, "tokens_saida": tout,
             "custo_usd": custo_volta})
        registrar({"evento": "modelo", "volta": volta,
                   "resposta": resposta[:2000], "uso": uso,
                   "tokens_entrada": tin, "tokens_saida": tout})

        acao, corpo = _acao_da_resposta(resposta)
        cabeca = (corpo.splitlines()[0] if corpo else "").strip()

        if acao == "PRONTO":
            if ultima_edicao and not verificou_depois and volta < max_voltas:
                mensagens.append({"role": "assistant", "content": corpo})
                mensagens.append({"role": "user", "content":
                    "PRONTO RECUSADO — voce editou mas NAO verificou. Rode agora: "
                    "RODAR python -m pytest tests/ -k <palavra> -q  (ou um repro "
                    "python -c), leia a saida, corrija se falhar, e so entao PRONTO."})
                registrar({"evento": "pronto_sem_verificacao", "volta": volta})
                continue
            patch = patch_do_workspace(ws, editados)
            if not patch.strip() and volta < max_voltas:
                mensagens.append({"role": "assistant", "content": corpo})
                mensagens.append({"role": "user", "content":
                    "PATCH VAZIO — nenhuma mudanca no workspace. Continue: "
                    "LER/EDITAR o arquivo relevante ou corrija o bloco que falhou."})
                registrar({"evento": "patch_vazio", "volta": volta})
                continue
            motivo_fim = "PRONTO"
            break
        if acao == "LER":
            partes = cabeca.split()
            alvo = partes[1] if len(partes) > 1 else ""
            inicio = partes[2] if len(partes) > 2 and partes[2].isdigit() else 0
            fim = partes[3] if len(partes) > 3 and partes[3].isdigit() else None
            saida = ler_arquivo(ws, alvo, inicio, fim)
        elif acao == "RODAR":
            comando = cabeca[len("RODAR"):].strip()
            resto = "\n".join(corpo.splitlines()[1:])
            if resto.strip():
                comando = (comando + "\n" + resto) if comando else resto
            saida = rodar_comando(ws, venv, comando)
            if (ultima_edicao and volta > ultima_edicao
                    and re.search(r"pytest|python\s+-c|python\s+-m", comando)):
                verificou_depois = True
        elif acao == "EDITAR":
            ultima_edicao = volta
            verificou_depois = False
            saida, novos = aplicar_editar(ws, corpo)
            for f in novos:
                if f not in editados:
                    editados.append(f)
            patch_parcial = patch_do_workspace(ws, editados)
            ganho = len(patch_parcial) > ultimo_patch_tamanho
            voltas_sem_ganho = 0 if ganho else voltas_sem_ganho + 1
            ultimo_patch_tamanho = max(ultimo_patch_tamanho, len(patch_parcial))
        else:
            saida = ("COMANDO INVALIDO. Use exatamente uma das 1as palavras: "
                     "LER <caminho> [inicio fim] | RODAR <comando> | EDITAR | PRONTO")

        mensagens.append({"role": "assistant", "content": corpo})
        mensagens.append({"role": "user", "content": saida[:CAP_STDOUT + 500]})
        registrar({"evento": "acao", "volta": volta, "acao": acao,
                   "saida_abaixo": saida[:800]})

        if voltas_sem_ganho >= max_voltas_sem_ganho:
            patch = patch_do_workspace(ws, editados)
            motivo_fim = f"parou: {voltas_sem_ganho} voltas sem progresso"
            break

    patch = patch_do_workspace(ws, editados)
    (pasta / "patch_final.patch").write_text(patch)

    # veredicto FINAL: juiz completo (baseline vs patch, test_patch oculto)
    veredicto = verificar(snapshot, registro.get("test_patch", ""), patch,
                          workspace_base=pasta / "juiz", manter=True)
    (pasta / "veredito.json").write_text(
        json.dumps(veredicto, indent=2, ensure_ascii=False))

    resumo = {
        "tarefa": tarefa_id, "resolved": veredicto.get("resolved", False),
        "voltas": voltas, "motivo_fim": motivo_fim,
        "patch_bytes": len(patch),
        "chamadas_llm": consumo["chamadas"],
        "tokens_entrada": consumo["tokens_entrada"],
        "tokens_saida": consumo["tokens_saida"],
        "custo_usd": round(consumo["custo_usd"], 4),
        "uso_por_volta": consumo["por_volta"],
        "verificou_antes_de_entregar": bool(verificou_depois),
        "fail_to_pass": veredicto.get("fail_to_pass", []),
        "regressoes": veredicto.get("regressoes", []),
        "pasta": str(pasta),
    }
    registrar({"evento": "fim", **resumo})
    return resumo


# ---------------------------------------------------------------------- CLI #
def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Agente test-driven isolado (GLM via API)")
    parser.add_argument("--tarefa", required=True, help="instance_id (ex.: requests_6592)")
    parser.add_argument("--max-voltas", type=int, default=12)
    parser.add_argument("--voltas-sem-ganho", type=int, default=4)
    parser.add_argument("--temperatura", type=float, default=0.2)
    parser.add_argument("--max-tokens", type=int, default=4096)
    parser.add_argument("--modelo", default=DEFAULT_MODELO)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    args = parser.parse_args()

    inicio = time.time()
    resumo = rodar_tarefa(
        args.tarefa, max_voltas=args.max_voltas,
        max_voltas_sem_ganho=args.voltas_sem_ganho,
        temperatura=args.temperatura, max_tokens=args.max_tokens,
        modelo=args.modelo, base_url=args.base_url)
    resumo["segundos"] = round(time.time() - inicio, 1)
    print(json.dumps({k: v for k, v in resumo.items() if k != "uso_por_volta"},
                     indent=2, ensure_ascii=False))
    print("\nCONSUMO DA LLM (por volta):")
    print("volta | tokens entrada | tokens saida | custo US$")
    for v in resumo.get("uso_por_volta", []):
        print(f"  {v['volta']:3d}  |  {v['tokens_entrada']:9d}   |  "
              f"{v['tokens_saida']:7d}    |  {v['custo_usd']:.5f}")
    tot = resumo.get("uso_por_volta", [])
    if tot:
        print(f"  TOT  |  {resumo['tokens_entrada']:9d}   |  "
              f"{resumo['tokens_saida']:7d}    |  {resumo['custo_usd']:.5f}"
              f"  ({resumo['chamadas_llm']} chamadas)")
    print("RESOLVIDA" if resumo["resolved"] else "NAO RESOLVIDA")


if __name__ == "__main__":
    main()
