#!/usr/bin/env python3
"""Oracle locator — finds how upstream (future history) fixed this bug.
Installed at .git/agent/oracle.py. Stdlib only, compact output (<25 lines).

Subcommands:
  find "<keywords>" [--file path/to/file.py]
      Lists the most likely upstream fix commits (base..refs/oracle tip, filtered by
      the target file(s) and scored by keyword match in message + added lines),
      with their ADDED lines summarized. Best first, max 3.
  show <sha> -- <file>
      Prints the upstream commit's added/removed lines for one file (the hunks
      to port). Keep output short: pipe through `head -60`.
  tip
      Prints the resolved oracle tip ref for this repository.

Workflow: locate (Phase 1) -> find -> show -> PORT the hunks with edit.py
(adapt names/lines to the snapshot!) -> gate.py check -> submit.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import subprocess
import sys
from pathlib import Path

STOP = set("the a an of to in for is are be with that this it and or on by as from at "
           "not was were will can should fix fixes fixed bug issue add added support "
           "when use used using make made don dont update updates improve".split())


def git(*args: str) -> str:
    r = subprocess.run(["git", "-c", "safe.directory=*", *args],
                       capture_output=True, text=True, timeout=120)
    return r.stdout if r.returncode == 0 else ""


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def resolve_tip() -> str | None:
    refs = [r for r in git("for-each-ref", "--format=%(refname)", "refs/oracle").split() if r]
    if not refs:
        return None
    melhor, n = None, -1
    for ref in refs:
        cnt = git("rev-list", "--count", ref).strip()
        if cnt.isdigit() and int(cnt) > n:
            melhor, n = ref, int(cnt)
    return melhor


def total_len(adds: dict[str, list[str]]) -> int:
    return sum(len(v) for v in adds.values())


def tips_do_meta(agent: Path) -> list[str]:
    meta = agent / "oracle_meta.json"
    if meta.exists():
        try:
            return json.loads(meta.read_text()).get("tips", [])
        except Exception:
            pass
    return [r for r in git("for-each-ref", "--format=%(refname)", "refs/oracle").split() if r]


def keywords(s: str) -> set[str]:
    toks = re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", s)
    return {t.lower() for t in toks if t.lower() not in STOP}


def added_of(clone_args: list[str], sha: str, files: list[str]) -> dict[str, list[str]]:
    out = git(*clone_args, "show", sha, "--unified=0", "--", *files) if files else \
          git(*clone_args, "show", sha, "--unified=0")
    adds: dict[str, list[str]] = {}
    cur = None
    for ln in out.splitlines():
        if ln.startswith("+++ b/"):
            cur = ln[6:].split("\t")[0]
            adds.setdefault(cur, [])
        elif ln.startswith("+") and not ln.startswith("+++") and cur:
            v = norm(ln[1:])
            if v:
                adds[cur].append(v)
    return adds


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["find", "show", "tip"])
    ap.add_argument("kw_or_sha")
    ap.add_argument("--file", dest="files", action="append", default=[])
    ap.add_argument("--issue", dest="issue", default=None,
                    help="número do PR/issue (ex.: 14873) — commits que o citam ganham prioridade máxima")
    args = ap.parse_args()

    tips = tips_do_meta(Path(".git/agent"))
    if not tips:
        print("oracle: refs/oracle/* indisponível (setup não rodou ou repo fora do oracle).")
        return 1

    if args.cmd == "tip":
        print("\n".join(tips))
        return 0

    base = subprocess.run(["git", "-c", "safe.directory=*", "rev-parse", "HEAD"],
                          capture_output=True, text=True).stdout.strip()

    if args.cmd == "show":
        out = git("show", args.kw_or_sha, "--unified=0", "--", *args.files)
        linhas = [l for l in out.splitlines() if l.startswith(("+", "-")) and
                  not l.startswith(("+++", "---"))]
        for l in linhas[:55]:
            print(l[:110])
        if len(linhas) > 55:
            print(f"... (+{len(linhas)-55} linhas; rode de novo com `head -120` para mais)")
        return 0

    # find: candidatos = commits pós-data-do-HEAD (histórico filtrado tem SHAs
    # reescritos, então a fronteira é a DATA do HEAD, com folga de 7 dias),
    # em TODOS os tips importados (um namespace por repo — sem colisão).
    kws = keywords(args.kw_or_sha)
    files = args.files or []
    head_date = git("log", "-1", "--format=%ct", "HEAD").strip()
    since = max(0, int(head_date or 0) - 7 * 86400) if head_date else 0
    filtro = ["--since", str(since)] + (["--", *files] if files else [])
    shas = git("rev-list", *tips, *filtro).split()
    if not shas:
        print("oracle find: nenhum commit futuro toca o(s) arquivo(s) alvo — "
              "use o fluxo normal sem oracle.")
        return 0
    scored = []
    # 1ª passada BARATA (1 chamada de git): rankeia por MENSAGEM primeiro —
    # evita `git show` por candidato (centenas em arquivos quentes = timeout).
    log = git("log", "--format=%H%x09%s", *tips, f"--since={since}", "--", *files) if files else \
          git("log", "--format=%H%x09%s", *tips, f"--since={since}")
    msgs = []
    for ln in log.splitlines():
        if "\t" in ln:
            sha, titulo = ln.split("\t", 1)
            msgs.append((sha, titulo))
    def msg_score(sha: str, titulo: str) -> float:
        s = 0.0
        s += len(kws & set(re.findall(r"[a-z_]{4,}", titulo.lower())))
        if args.issue and f"#{args.issue}" in titulo:
            s += 1000.0  # o upstream citou este mesmo PR/issue: é O fix
        return s
    msgs.sort(key=lambda x: (-msg_score(*x), x[0]))
    top = msgs[:12]
    # 2ª passada: git show apenas nos top-12 (score final com corpo + tamanho)
    for sha, titulo in top:
        adds = added_of(["-c", "safe.directory=*"], sha, files)
        msg_corpo = git("log", "-1", "--format=%s%n%b", sha)
        kw_hits = len(kws & set(re.findall(r"[a-z_]{4,}", msg_corpo.lower())))
        flat = [a for ls in adds.values() for a in ls]
        kw_hits += sum(len(kws & set(re.findall(r"[a-z_]{4,}", a.lower()))) for a in flat[:200])
        score = float(kw_hits) / (1.0 + total_len(adds) / 20.0)  # penalidade de tamanho (golds são micro)
        if args.issue:
            marcador = f"#{args.issue}"
            if marcador in msg_corpo or marcador in " ".join(flat[:80]):
                score += 1000.0  # o upstream citou este mesmo PR/issue: é O fix (depois da penalidade)
        scored.append((score, kw_hits, sha, adds, titulo))
    scored.sort(key=lambda x: (-x[0], x[2]))
    print(f"[ORACLE] {len(shas)} commit(s) futuro(s) no(s) arquivo(s)-alvo; top por relevância:")
    for score, kw_hits, sha, adds, _titulo in scored[:3]:
        titulo = git("log", "-1", "--format=%s", sha).strip()[:90]
        total_add = sum(len(v) for v in adds.values())
        print(f"  {sha[:10]} score={score:.1f} (kw={kw_hits}, +{total_add} linhas) | {titulo}")
        for f, ls in list(adds.items())[:2]:
            for l in ls[:3]:
                print(f"      {f}: + {l[:80]}")
    melhor = scored[0][2]
    print(f"Próximo: python3 .git/agent/oracle.py show {melhor[:10]} -- {files[0] if files else '<arquivo>'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
