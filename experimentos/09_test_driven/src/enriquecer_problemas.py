#!/usr/bin/env python3
"""Destila os problemas: busca no GitHub o issue COMPLETO por tras do enunciado.

O enunciado do dataset e o texto do PR — muitas vezes raso ou enganoso
(requests_6757 falava de CI, mas o gold mudava codigo-fonte). O issue
original (#6734, #6643...) traz o relato real de quem bateu no bug: sintoma,
versao, reproducao. Colunas novas no dataset de treino/analise.

Usa a REST publica do GitHub SEM autenticacao (60 chamadas/hora — 19 tarefas
x 2 chamadas = 38, cabe). Pausa 1,5 s entre chamadas; retomavel (pula o que
ja esta no JSONL). Internet so AQUI (local) — nada disso roda no Kaggle.

Uso:
    ./.venv/bin/python experimentos/09_test_driven/src/enriquecer_problemas.py
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
SAIDA = RAIZ / "experimentos" / "09_test_driven" / "dados" / "problemas_destilados.jsonl"
API = "https://api.github.com"


def buscar(url: str) -> dict | list | None:
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "kaggle-gemma-distilador/1.0",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except Exception as exc:  # 403 rate-limit, 404, rede...
        print(f"  ! {url}: {exc}", flush=True)
        return None


def main() -> None:
    SAIDA.parent.mkdir(parents=True, exist_ok=True)
    feitas = set()
    if SAIDA.exists():
        for linha in SAIDA.read_text().splitlines():
            try:
                feitas.add(json.loads(linha)["tarefa"])
            except (json.JSONDecodeError, KeyError):
                continue

    with (RAIZ / "data-tests" / "tasks.jsonl").open() as arq:
        tarefas = [json.loads(l) for l in arq if l.strip()]

    for t in tarefas:
        tid = t["instance_id"]
        if tid in feitas:
            continue
        repo = t.get("repo", "")
        m = re.search(r"#(\d{2,6})", t.get("problem_statement", ""))
        numero = m.group(1) if m else ""
        if not (repo and numero):
            # plano B: a 1a linha do enunciado costuma ser o titulo do PR —
            # busca no GitHub (search API: 10 req/min sem autenticacao)
            titulo = (t.get("problem_statement", "").strip().splitlines() or [""])[0][:80]
            if not titulo:
                print(f"[{tid}] sem issue e sem titulo — pulando", flush=True)
                continue
            consulta = urllib.parse.quote(f'repo:{repo} type:pr in:title "{titulo}"')
            resultado = buscar(f"{API}/search/issues?q={consulta}&per_page=1")
            time.sleep(6.5)
            itens = (resultado or {}).get("items", []) if isinstance(resultado, dict) else []
            if itens:
                numero = str(itens[0]["number"])
                print(f"[{tid}] achado pelo titulo: #{numero}", flush=True)
            else:
                print(f"[{tid}] sem issue referenciado e PR nao achado — pulando", flush=True)
                continue
        print(f"[{tid}] {repo}#{numero} ...", flush=True)
        issue = buscar(f"{API}/repos/{repo}/issues/{numero}")
        time.sleep(1.5)
        comentarios = []
        if isinstance(issue, dict) and issue.get("comments"):
            comentarios = buscar(f"{API}/repos/{repo}/issues/{numero}/comments")
            time.sleep(1.5)

        def texto(x: object) -> str:
            return (x or "") if isinstance(x, str) else ""

        registro = {
            "tarefa": tid,
            "repo": repo,
            "numero": int(numero),
            "issue_titulo": texto(issue.get("title")) if isinstance(issue, dict) else "",
            "issue_corpo": texto(issue.get("body"))[:4000] if isinstance(issue, dict) else "",
            "comentarios": [
                {"usuario": c.get("user", {}).get("login", ""),
                 "corpo": texto(c.get("body"))[:1500]}
                for c in (comentarios or [])[:8] if isinstance(c, dict)
            ],
            "enunciado_original": t.get("problem_statement", ""),
        }
        if isinstance(issue, dict):
            with SAIDA.open("a") as arq:
                arq.write(json.dumps(registro, ensure_ascii=False) + "\n")
            print(f"  ok: {registro['issue_titulo'][:70]} "
                  f"({len(registro['comentarios'])} comentarios)", flush=True)

    print(f"\nsaida: {SAIDA}")


if __name__ == "__main__":
    main()
