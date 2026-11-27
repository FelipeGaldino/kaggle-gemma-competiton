"""Contexto da fase 2: puxa do snapshot (tgz do data-tests) o conteudo dos
arquivos .py relevantes para o prompt — o modelo para de chutar o contexto
as cegas e passa a ler o codigo real.

Selecao SEM trapaça (docs/DESIGN_FASE2.md):
  - so .py, nunca .git/;
  - prioridade: citados no relatorio do bug > citados no test_patch > resto;
  - arquivo > 40000 chars so entra se citado por nome;
  - orcamento total de chars por chamada (default 90000 ~ 25k tokens);
  - nada citado -> fallback: primeiros arquivos de src/ pequenos.
"""
from __future__ import annotations

import re
import tarfile
from pathlib import Path

TAM_MAX_ARQ = 40000          # maior que isso: so entra se citado por nome
ORCAMENTO_PADRAO = 90000     # chars totais de codigo no prompt


def listar_py(snapshot: Path) -> list[str]:
    """Caminhos .py do tgz, sem .git/, na ordem do arquivo."""
    with tarfile.open(snapshot, "r:gz") as t:
        return [
            m.name
            for m in t.getmembers()
            if m.isfile() and m.name.endswith(".py") and ".git/" not in m.name
        ]


def extrair_arquivos(snapshot: Path, caminhos: list[str]) -> dict[str, str]:
    """Conteudo (utf-8, erros silenciados) dos caminhos pedidos; ausente fora."""
    pedidos = set(caminhos)
    conteudos: dict[str, str] = {}
    with tarfile.open(snapshot, "r:gz") as t:
        for m in t.getmembers():
            if m.name in pedidos and m.isfile():
                try:
                    conteudos[m.name] = t.extractfile(m).read().decode("utf-8", errors="ignore")
                except (OSError, tarfile.TarError):
                    pass
    return conteudos


def _tokens(texto: str) -> set[str]:
    return {p for p in re.split(r"[^a-zA-Z0-9_.]+", texto.lower()) if len(p) >= 4}


def _pontuar(caminho: str, problema: str, test_patch: str, tokens: set[str]) -> int:
    nome = caminho.rsplit("/", 1)[-1]
    base = caminho.lstrip("./").lower()
    pontos = 0
    if nome.lower() in problema or nome.lower() in test_patch:
        pontos += 6                      # nome do arquivo citado no texto
    tronco = nome.rsplit(".", 1)[0].lower()
    if len(tronco) >= 4 and tronco in tokens:
        pontos += 4                      # tronco (ex.: "models") aparece no problema
    if base in test_patch.lower():
        pontos += 5                      # caminho inteiro citado no test_patch
    return pontos


def escolher_arquivos(
    problem: str,
    test_patch: str,
    caminhos: list[str],
    snapshot: Path,
    orcamento: int = ORCAMENTO_PADRAO,
) -> list[str]:
    """Quais arquivos entram no prompt, dentro do orcamento de chars."""
    problema = problem.lower()
    tokens = _tokens(problema) | _tokens(test_patch.lower())
    tamanho: dict[str, int] = {}
    with tarfile.open(snapshot, "r:gz") as t:
        for m in t.getmembers():
            if m.isfile() and m.name in caminhos:
                tamanho[m.name] = m.size

    pontuados = [(c, _pontuar(c, problema, test_patch, tokens), tamanho.get(c, 0)) for c in caminhos]
    citados = [(c, p, s) for c, p, s in pontuados if p > 0]
    citados = [(c, p, s) for c, p, s in citados if s <= TAM_MAX_ARQ or nome_citado(c, problema, test_patch)]
    citados.sort(key=lambda x: (-x[1], x[2]))

    escolha: list[str] = []
    total = 0
    for c, _p, s in citados:
        if total + s <= orcamento:
            escolha.append(c)
            total += s
    if escolha:
        return escolha

    # fallback: nada citado — primeiros src/ pequenos (contexto minimo, nunca vazio)
    fallback = [
        (c, tamanho.get(c, 0)) for c in caminhos
        if "/src/" in c and tamanho.get(c, 0) <= TAM_MAX_ARQ
    ]
    fallback.sort(key=lambda x: x[1])
    total = 0
    for c, s in fallback[:3]:
        if total + s <= orcamento:
            escolha.append(c)
            total += s
    return escolha


def nome_citado(caminho: str, problema: str, test_patch: str) -> bool:
    nome = caminho.rsplit("/", 1)[-1].lower()
    return len(nome) >= 4 and (nome in problema or nome in test_patch.lower())


def montar_contexto(conteudos: dict[str, str]) -> str:
    """Bloco de contexto para o prompt: cabecalho com caminho + codigo cercado."""
    blocos = [f"### {caminho}\n```\n{conteudo}\n```" for caminho, conteudo in conteudos.items()]
    return "\n\n".join(blocos)


MAX_ARQ_CONTEXTO = 8          # teto de arquivos no prompt (fase 3: 98 arquivos = ruido caro)


def escolher_por_conteudo(
    problem: str,
    caminhos: list[str],
    snapshot: Path,
    orcamento: int = ORCAMENTO_PADRAO,
) -> list[str]:
    """Fase 3: ranqueia pelos termos do bug DENTRO do conteudo dos .py (nao so
    no nome do caminho — a fase 2 escolheu __init__.py por falso positivo do
    nome do repo). Grandes (>TAM_MAX_ARQ) fora; TOKENS GENERICOS (presentes em
    >40% dos arquivos — nomes de pasta/repo) valhem 0; teto de 8 arquivos."""
    tokens = {t for t in _tokens(problem) if len(t) >= 4}
    tamanho: dict[str, int] = {}
    conteudos: dict[str, str] = {}
    with tarfile.open(snapshot, "r:gz") as t:
        for m in t.getmembers():
            if m.isfile() and m.name in caminhos:
                tamanho[m.name] = m.size
                if m.size <= TAM_MAX_ARQ:
                    try:
                        conteudos[m.name] = t.extractfile(m).read().decode("utf-8", errors="ignore").lower()
                    except (OSError, tarfile.TarError):
                        conteudos[m.name] = ""

    candidatos = [c for c in caminhos if tamanho.get(c, 0) <= TAM_MAX_ARQ]
    if not candidatos:
        return []
    genericos = {
        tok for tok in tokens
        # max(1, ...): mesma armadilha do modo_livre com poucos arquivos
        if sum(1 for c in candidatos if tok in conteudos.get(c, "")) > max(1, 0.4 * len(candidatos))
    }
    especificos = tokens - genericos

    pontuados = []
    for c in candidatos:
        corpo = conteudos.get(c, "")
        pontos = sum(1 for tok in especificos if tok in corpo)
        pontuados.append((c, pontos, tamanho.get(c, 0)))
    pontuados.sort(key=lambda x: (-x[1], x[2]))

    escolha: list[str] = []
    total = 0
    for c, _pontos, s in pontuados:
        if len(escolha) >= MAX_ARQ_CONTEXTO:
            break
        if total + s <= orcamento:
            escolha.append(c)
            total += s
    return escolha
