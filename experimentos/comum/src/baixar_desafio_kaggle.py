#!/usr/bin/env python3
"""Baixa TUDO o que e publico do desafio no Kaggle para dados/desafio_kaggle/.

Baixa e salva localmente (retomavel: pula o que ja existe):
  paginas/    as paginas oficiais (overview, regras, dados, timeline, ...)
  discussao/  1 arquivo .md por topico do forum, com todas as mensagens
  INDICE.md   inventario com titulos, votos e contagens

Uso:
  ./.venv/bin/python experimentos/comum/src/baixar_desafio_kaggle.py

Autenticacao: access token OAuth de ~/.kaggle/credentials.json (o fluxo que o
CLI `kaggle auth login` cria). Respeita limite de requisisoes: espera crescente
no 429 e 1.5 s entre topicos.
"""
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from config import DADOS  # noqa: E402

COMP = "gemma-4-developer-agent"
BASE = DADOS / "desafio_kaggle"
HOST = "https://api.kaggle.com/v1"
PAUSA_TOPICO = 1.5
ESPERA_429 = 90  # segundos; o limite do Kaggle costuma resetar em ~1 min


def token_de_credenciais() -> str:
    caminho = Path("~/.kaggle/credentials.json").expanduser()
    return json.loads(caminho.read_text()).get("access_token", "")


def call(service: str, method: str, body: dict, token: str, tentativas=6):
    url = f"{HOST}/{service}/{method}"
    for i in range(tentativas):
        try:
            req = urllib.request.Request(
                url, data=json.dumps(body).encode(),
                headers={"Content-Type": "application/json",
                         "Authorization": "Bearer " + token})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            recuperavel = e.code in (400, 403, 429, 500, 502, 503)
            if recuperavel and i < tentativas - 1:
                espera = ESPERA_429 if e.code == 429 else 5 * (i + 1)
                print(f"    [{e.code}] esperando {espera}s...", flush=True)
                time.sleep(espera)
                continue
            raise


def slug(titulo: str, n: int = 60) -> str:
    t = unicodedata.normalize("NFKD", titulo or "").encode("ascii", "ignore").decode()
    t = re.sub(r"[^a-zA-Z0-9]+", "_", t).strip("_").lower()
    return t[:n] or "sem_titulo"


NOMES_PAGINAS = [
    ("descricao_dados", "evaluates AI software engineering agents"),
    ("overview_visao_geral", "internet-connected models"),
    ("overview_submissao_e_scoring", "zip archive"),
    ("regras_especificas", "CONSTITUTES YOUR ACCEPTANCE"),
    ("overview_chamada", "consumer hardware"),
    ("timeline", "Start Date"),
    ("regras_gerais_kaggle", "Foundational Rules"),
    ("premios_paper_track", "Total Prizes Available"),
    ("pagina_tecnica_modelos_e_ferramentas", "Model Selection and LoRA Adapters"),
    ("pagina_maquinas_l4x4", "L4x4"),
]


def baixar_paginas(token: str) -> list[tuple]:
    paginas = call("competitions.CompetitionApiService", "ListCompetitionPages",
                   {"competitionName": COMP}, token).get("pages", [])
    usados = set()
    indice = []
    for i, p in enumerate(paginas, 1):
        conteudo = p.get("content") or ""
        titulo = p.get("title") or p.get("pageTitle") or ""
        nome = next((n for n, marca in NOMES_PAGINAS
                     if marca in conteudo and n not in usados), "")
        usados.add(nome)
        nome = nome or f"pagina_{i}"
        arq = BASE / "paginas" / f"{i:02d}_{nome}.md"
        arq.write_text(f"# {titulo or nome}\n\n(fonte: pagina oficial {i} do desafio "
                       f"no Kaggle, baixada em {date.today()})\n\n---\n\n{conteudo}\n")
        indice.append((arq.name, titulo or nome, len(conteudo)))
    return indice


def listar_topicos(token: str) -> list[dict]:
    topicos, page = [], 1
    while True:
        d = call("competitions.CompetitionApiService", "ListCompetitionTopics",
                 {"competitionName": COMP, "page": page}, token)
        lote = d.get("topics", [])
        topicos.extend(lote)
        total = d.get("totalCount", 0)
        if not lote or len(topicos) >= total or page > 80:
            break
        page += 1
        time.sleep(1)
    (BASE / "discussao").mkdir(parents=True, exist_ok=True)
    (BASE / "discussao" / "_topicos.json").write_text(json.dumps(topicos, ensure_ascii=False))
    return topicos


def render_msg(m: dict, nivel: int = 0) -> str:
    if m.get("isDeleted"):
        return ""
    pref = "  " * nivel
    data = (m.get("postDate") or "")[:16].replace("T", " ")
    texto = m.get("rawMarkdown") or m.get("content") or ""
    partes = [f"{pref}### {m.get('authorName','?')} — {data} — 👍 {m.get('votes',0)}\n",
              pref + texto + "\n"]
    for r in m.get("replies") or []:
        partes.append(render_msg(r, nivel + 1))
    return "\n".join(partes)


def baixar_topicos(token: str, topicos: list[dict]) -> tuple[int, list]:
    ok, falhas = 0, []
    for n, t in enumerate(topicos, 1):
        tid, titulo = t["id"], t.get("title", "")
        arq = BASE / "discussao" / f"{n:03d}_{slug(titulo)}.md"
        if arq.exists() and arq.stat().st_size > 200:
            ok += 1
            continue
        try:
            msgs = call("competitions.CompetitionApiService", "ListTopicMessages",
                        {"competitionName": COMP, "topicId": tid, "pageSize": 50},
                        token).get("messages", [])
            corpo = "\n".join(render_msg(m) for m in msgs)
            url = t.get("topicUrl") or f"https://www.kaggle.com/competitions/{COMP}/discussion/{tid}"
            arq.write_text(
                f"# {titulo}\n\n- id: {tid}\n- autor: {t.get('authorName','?')}\n"
                f"- criado: {(t.get('postDate') or '')[:10]}\n"
                f"- ultima resposta: {(t.get('lastCommentPostDate') or '')[:10]}\n"
                f"- respostas: {t.get('commentCount',0)} — votos: {t.get('votes',0)}\n"
                f"- url: {url}\n- fixado: {'sim' if t.get('isSticky') else 'nao'}\n\n---\n\n{corpo}\n")
            ok += 1
        except Exception as e:  # segue para o proximo topico
            falhas.append((tid, titulo, str(e)[:80]))
            print(f"  FALHOU {tid} {titulo[:40]}: {str(e)[:60]}", flush=True)
        time.sleep(PAUSA_TOPICO)
        if n % 25 == 0:
            print(f"  ... {n}/{len(topicos)}", flush=True)
    return ok, falhas


def escrever_indice(indice_paginas, topicos, ok, falhas) -> None:
    linhas = [f"# Dados do desafio baixados do Kaggle ({date.today()})\n",
              f"Competicao: https://www.kaggle.com/competitions/{COMP}\n",
              "## Paginas oficiais\n"]
    for nome, titulo, tam in indice_paginas:
        linhas.append(f"- `{nome}` — {titulo} ({tam:,} chars)")
    linhas.append(f"\n## Discussao ({len(topicos)} topicos, {ok} com arquivo)\n")
    for n, t in enumerate(topicos, 1):
        marca = " [FIXADO]" if t.get("isSticky") else ""
        linhas.append(f"- {n:03d} — {t.get('title','?')}{marca} "
                      f"({t.get('commentCount',0)} respostas, {t.get('votes',0)} votos)")
    if falhas:
        linhas.append("\n## Falhas\n")
        for tid, titulo, erro in falhas:
            linhas.append(f"- {tid} {titulo}: {erro}")
    (BASE / "INDICE.md").write_text("\n".join(linhas) + "\n")


def main() -> None:
    token = token_de_credenciais()
    if not token:
        sys.exit("sem access_token em ~/.kaggle/credentials.json ( rode `kaggle auth login` )")
    (BASE / "paginas").mkdir(parents=True, exist_ok=True)
    (BASE / "discussao").mkdir(parents=True, exist_ok=True)

    print("1/3 paginas oficiais...", flush=True)
    indice_paginas = baixar_paginas(token)
    print(f"  {len(indice_paginas)} paginas", flush=True)

    print("2/3 lista de topicos do forum...", flush=True)
    topicos = listar_topicos(token)
    print(f"  {len(topicos)} topicos", flush=True)

    print("3/3 mensagens de cada topico (retomavel, pausa de "
          f"{PAUSA_TOPICO}s entre chamadas)...", flush=True)
    ok, falhas = baixar_topicos(token, topicos)

    escrever_indice(indice_paginas, topicos, ok, falhas)
    print(f"PRONTO: {ok}/{len(topicos)} topicos baixados, "
          f"{len(falhas)} falhas — veja {BASE/'INDICE.md'}", flush=True)


if __name__ == "__main__":
    main()
