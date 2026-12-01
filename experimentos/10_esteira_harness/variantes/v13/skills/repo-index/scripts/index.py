#!/usr/bin/env python3
"""repo-index: indice FTS5 dos chunks .py do repositorio, stdlib apenas.

    python3 index.py build              # constroi .git/agent/index.db
    python3 index.py query "keywords"   # top-5 candidatos file:linhas :: simbolo

Sem FTS5 disponivel, cai para ranking BM25-lite em Python puro sobre a mesma
base. Nunca levanta excecao para o agente: qualquer problema imprime INDEX ERRO.
"""
from __future__ import annotations

import ast
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

MAX_TOKENS = 24
TOP_K = 5
MAX_POR_ARQUIVO = 2
PULAR_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", "build", "dist", ".tox", ".mypy_cache", ".pytest_cache"}
DB = Path(".git") / "agent" / "index.db"

FALLBACK_HINT = (
    "SEM INDICE. Se este arquivo veio do patch, o .git/agent foi recriado; "
    "rode: python3 .git/agent/index.py build"
)


def achar_raiz() -> Path:
    for cand in (Path.cwd(), *Path.cwd().parents):
        if (cand / ".git").exists():
            return cand
    return Path.cwd()


def tokens_de(texto: str) -> list[str]:
    brutos = re.split(r"[^0-9A-Za-z_]+", texto)
    tokens: list[str] = []
    for bruto in brutos:
        if not bruto:
            continue
        tokens.append(bruto)
        for parte in re.findall(r"[A-Z]+(?![a-z])|[A-Z][a-z]+|[a-z]+|[0-9]+", bruto):
            if len(parte) >= 3 and parte != bruto:
                tokens.append(parte)
    vistos: set[str] = set()
    unicos = []
    for t in tokens:
        if t.lower() not in vistos and len(t) >= 3:
            vistos.add(t.lower())
            unicos.append(t)
    return unicos[:MAX_TOKENS]


def chunks_de_arquivo(caminho: Path, raiz: Path) -> list[tuple[str, str, int, int, str]]:
    """[(arquivo, simbolo, linha_ini, linha_fim, texto)] por funcao/classe."""
    try:
        codigo = caminho.read_text(encoding="utf-8", errors="replace")
        arvore = ast.parse(codigo)
    except (SyntaxError, ValueError, UnicodeDecodeError, OSError):
        texto = caminho.read_text(encoding="utf-8", errors="replace")[:2000]
        rel = str(caminho.relative_to(raiz))
        return [(rel, "<modulo>", 1, max(1, len(texto.splitlines())), texto)]
    rel = str(caminho.relative_to(raiz))
    linhas = codigo.splitlines()
    pedacos: list[tuple[str, str, int, int, str]] = []
    pilha: list[tuple[ast.AST, str]] = [(arvore, "")]
    while pilha:
        no, prefixo = pilha.pop()
        for filho in ast.iter_child_nodes(no):
            if isinstance(filho, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                nome = f"{prefixo}{filho.name}"
                ini = getattr(filho, "lineno", 1)
                fim = getattr(filho, "end_lineno", ini)
                trecho = "\n".join(linhas[ini - 1:fim])[:4000]
                pedacos.append((rel, nome, ini, fim, trecho))
                pilha.append((filho, nome + "."))
    if not pedacos:
        pedacos.append((rel, "<modulo>", 1, len(linhas), codigo[:2000]))
    return pedacos


def build() -> None:
    raiz = achar_raiz()
    DB.parent.mkdir(parents=True, exist_ok=True)
    if DB.exists():
        DB.unlink()
    conn = sqlite3.connect(DB)
    conn.executescript(
        "CREATE TABLE chunks (id INTEGER PRIMARY KEY, file TEXT, symbol TEXT, start INT, end INT, text TEXT);"
        "CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);"
    )
    fts_ok = True
    try:
        conn.execute("CREATE VIRTUAL TABLE fts USING fts5(text, symbol, file);")
    except sqlite3.OperationalError:
        fts_ok = False
    conn.execute("INSERT INTO meta VALUES ('fts5', ?)", ("1" if fts_ok else "0",))

    total = 0
    arquivos = 0
    for caminho in sorted(raiz.rglob("*.py")):
        if any(parte in PULAR_DIRS for parte in caminho.parts):
            continue
        try:
            pedacos = chunks_de_arquivo(caminho, raiz)
        except OSError:
            continue
        arquivos += 1
        for file_, symbol, ini, fim, texto in pedacos:
            total += 1
            cur = conn.execute(
                "INSERT INTO chunks (file, symbol, start, end, text) VALUES (?,?,?,?,?)",
                (file_, symbol, ini, fim, texto),
            )
            if fts_ok:
                conn.execute(
                    "INSERT INTO fts (rowid, text, symbol, file) VALUES (?,?,?,?)",
                    (cur.lastrowid, texto, symbol, file_),
                )
    conn.execute("INSERT INTO meta VALUES ('chunks', ?)", (str(total),))
    conn.commit()
    conn.close()
    print(f"INDEX OK: {total} chunks de {arquivos} arquivos .py | fts5={'sim' if fts_ok else 'nao'} | {DB}")


def _rank_python(conn: sqlite3.Connection, tokens: list[str]) -> list[tuple[int, str, float]]:
    linhas = conn.execute("SELECT id, file, text, symbol FROM chunks").fetchall()
    idf: dict[str, float] = {}
    mini = []
    for cid, file, text, symbol in linhas:
        texto = (text or "").lower() + "\n" + (symbol or "").lower()
        contagens = {t: texto.count(t.lower()) for t in tokens}
        mini.append((cid, file, contagens))
    N = max(1, len(linhas))
    for t in tokens:
        df = sum(1 for _, _, c in mini if c.get(t, 0) > 0)
        idf[t] = ((N - df + 0.5) / (df + 0.5)) + 0.01 if df else 0.0
    ranqueados = []
    for cid, file, contagens in mini:
        nota = sum(idf[t] * (c / (c + 1.2)) for t, c in contagens.items() if c)
        if nota > 0:
            if not _e_teste(file):
                nota *= 1.6  # o agente nao edita testes: fonte sobe no ranking
            ranqueados.append((cid, file, nota))
    ranqueados.sort(key=lambda par: -par[2])
    return ranqueados[:40]


def _e_teste(caminho: str) -> bool:
    partes = caminho.replace("\\", "/").lower()
    return ("tests/" in partes or partes.startswith("test_") or "/test_" in partes
            or partes.endswith("_test.py") or "/testing/" in partes or "/conftest" in partes)


def query(keywords: str) -> None:
    if not DB.exists():
        print("INDEX ERRO: banco nao existe. " + FALLBACK_HINT)
        return
    tokens = tokens_de(keywords)
    if not tokens:
        print("INDEX ERRO: sem keywords utilizaveis; use simbolos/nomes do issue.")
        return
    conn = sqlite3.connect(DB)
    fts_ok = (conn.execute("SELECT v FROM meta WHERE k='fts5'").fetchone() or ("0",))[0] == "1"
    inicio = time.time()
    ranqueados: list[tuple[int, str, float]] = []
    if fts_ok:
        consulta = " OR ".join(f'"{t}"' for t in tokens)
        try:
            for row in conn.execute(
                "SELECT c.id, c.file, bm25(fts) FROM fts JOIN chunks c ON c.id = fts.rowid "
                "WHERE fts MATCH ? ORDER BY bm25(fts) LIMIT 60",
                (consulta,),
            ):
                nota = -row[2]
                if not _e_teste(row[1]):
                    nota *= 1.6  # o agente nao edita testes: fonte sobe no ranking
                ranqueados.append((row[0], row[1], nota))
            ranqueados.sort(key=lambda par: -par[2])
        except sqlite3.OperationalError:
            ranqueados = _rank_python(conn, tokens)
    else:
        ranqueados = _rank_python(conn, tokens)

    hits: list[str] = []
    por_arquivo: dict[str, int] = {}
    for cid, _file, _ in ranqueados:
        linha = conn.execute(
            "SELECT file, symbol, start, end, text FROM chunks WHERE id=?", (cid,)
        ).fetchone()
        if linha is None:
            continue
        file_, symbol, ini, fim, texto = linha
        if por_arquivo.get(file_, 0) >= MAX_POR_ARQUIVO:
            continue
        por_arquivo[file_] = por_arquivo.get(file_, 0) + 1
        primeira = ""
        for l in (texto or "").splitlines():
            if l.strip() and not l.strip().startswith(("@", "#", '"""', "'''")):
                primeira = l.strip()[:72]
                break
        hits.append(f"{file_}:{ini}-{fim} :: {symbol} :: {primeira}")
        if len(hits) >= TOP_K:
            break
    motor = "fts5" if fts_ok else "python-bm25"
    print(f"INDEX QUERY [{motor}] keywords={len(tokens)} ({(time.time()-inicio)*1000:.0f} ms)")
    if hits:
        for h in hits:
            print(h)
    else:
        print("sem resultados; use git grep -n -F e os graph tools")


def main() -> None:
    if len(sys.argv) >= 2 and sys.argv[1] == "build":
        build()
        return
    if len(sys.argv) >= 3 and sys.argv[1] == "query":
        try:
            query(" ".join(sys.argv[2:]))
        except Exception as e:  # noqa: BLE001 — nunca derrubar o agente
            print(f"INDEX ERRO: {e}")
        return
    print(FALLBACK_HINT)


if __name__ == "__main__":
    main()
