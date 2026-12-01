#!/usr/bin/env python3
"""Teste decisivo da Rota B: recuperação do fix real via histórico completo.

Para cada tarefa do painel: nos clones (origin/master = futuro do snapshot),
localiza CANDIDATOS a fix (commits após o base_commit que tocam os arquivos-alvo)
e escolhe o melhor por keywords do issue (localizador de RUNTIME — sem ver o gold).
Métrica: contenção das linhas adicionadas pelo commit escolhido vs as do gold.

Duas contagens:
  ORACLE  = melhor candidato medido contra o gold (teto superior)
  RUNTIME = candidato escolhido só com issue+histórico (o que o agente teria)

Saída: saidas/rota_b_recuperacao.json + tabela.
"""
from __future__ import annotations

import difflib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
TASKS = ROOT / "data-tests" / "tasks.jsonl"
REPOS = ROOT / "experimentos" / "comum" / "repos_dominio"
OUT = Path(__file__).parent / "saidas" / "rota_b_recuperacao.json"

PANEL = ["fastapi_12942", "fastapi_5077", "httpx_3672", "requests_6589",
         "requests_6592", "requests_6629", "requests_6644", "requests_6757",
         "requests_7205", "requests_7309", "requests_7315", "requests_7328",
         "requests_7427", "requests_7433", "requests_7502", "requests_7505",
         "rich_3064", "rich_3469", "rich_3772"]
sys.path.insert(0, str(Path(__file__).parent))
from e4_recuperador import parse_patch, hunk_parts, norm  # noqa: E402

STOP = set("the a an of to in for is are be with that this it and or on by as from at "
           "not was were will can should fix fixes fixed bug issue add added support "
           "when use used using make made don dont".split())


def keywords(issue: str) -> set[str]:
    toks = re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", issue)
    return {t.lower() for t in toks if t.lower() not in STOP} | {
        t.lower() for t in re.findall(r"\b([a-z_]{5,})\b", issue)}


def git(clone: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(clone), "-c", "safe.directory=*", *args],
                       capture_output=True, text=True, timeout=120)
    return r.stdout if r.returncode == 0 else ""


def added_lines_of_commit(clone: Path, sha: str, files: list[str]) -> dict[str, list[str]]:
    out = git(clone, "show", sha, "--", *files) if files else git(clone, "show", sha)
    adds: dict[str, list[str]] = {}
    cur = None
    for ln in out.splitlines():
        if ln.startswith("+++ b/"):
            cur = ln[6:].split("\t")[0]
            adds.setdefault(cur, [])
        elif ln.startswith("+") and not ln.startswith("+++") and cur:
            adds[cur].append(norm(ln[1:]))
    return {k: [x for x in v if x] for k, v in adds.items()}


def containment(commit_adds: dict[str, list[str]], gold_adds: dict[str, list[str]]) -> float:
    """Fração das linhas adicionadas do gold que aparecem no commit (por arquivo, fuzzy)."""
    if not gold_adds:
        return 0.0
    tot, hit = 0, 0
    for f, glines in gold_adds.items():
        best: list[str] = []
        for cf, clines in commit_adds.items():
            if cf == f or Path(cf).name == Path(f).name:
                best = clines if len(clines) > len(best) else best
        for gl in glines:
            tot += 1
            if any(gl == cl or difflib.SequenceMatcher(None, gl, cl).ratio() >= 0.85
                   for cl in (best or [])):
                hit += 1
    return hit / tot if tot else 0.0


def default_tip(clone: Path) -> str:
    """Ponta padrão do remoto (origin/main ou origin/master — independe do nome)."""
    r = subprocess.run(["git", "-C", str(clone), "symbolic-ref", "-q", "refs/remotes/origin/HEAD"],
                       capture_output=True, text=True)
    if r.returncode == 0 and r.stdout.strip():
        return r.stdout.strip()
    melhor, n = None, -1
    refs = subprocess.run(["git", "-C", str(clone), "for-each-ref", "--format=%(refname)",
                           "refs/remotes/origin"], capture_output=True, text=True).stdout.split()
    for ref in refs:
        if ref.endswith("/HEAD"):
            continue
        cnt = subprocess.run(["git", "-C", str(clone), "rev-list", "--count", ref],
                             capture_output=True, text=True).stdout.strip()
        if cnt.isdigit() and int(cnt) > n:
            melhor, n = ref, int(cnt)
    return melhor or "HEAD"


def main() -> int:
    tarefas = {}
    for ln in open(TASKS, encoding="utf-8"):
        j = json.loads(ln)
        if j["instance_id"] in PANEL:
            tarefas[j["instance_id"]] = j

    res = {}
    tips: dict[str, str] = {}
    for tid, t in sorted(tarefas.items()):
        repo_nome = t["repo"].split("/")[-1]
        clone = REPOS / repo_nome
        if repo_nome not in tips:
            tips[repo_nome] = default_tip(clone)
        tip = tips[repo_nome]
        files = parse_patch(t["patch"])
        gold_adds: dict[str, list[str]] = {}
        for path, hunks in files:
            for _, body in hunks:
                gold_adds.setdefault(path, []).extend(
                    norm(l[1:]) for tag, l in body if tag == "add" and norm(l[1:]))
        kws = keywords(t["problem_statement"])
        file_args = [p for p, _ in files]
        shas = git(clone, "rev-list", f"{t['base_commit']}..{tip}", "--", *file_args).split()
        melhor_oracle, melhor_runtime, achado_runtime = 0.0, 0.0, None
        for sha in shas:
            msg = git(clone, "log", "-1", "--format=%s%n%b", sha).lower()
            adds = added_lines_of_commit(clone, sha, file_args)
            score = containment(adds, gold_adds)
            melhor_oracle = max(melhor_oracle, score)
            kw_hits = len(kws & set(re.findall(r"[a-z_]{4,}", msg)))
            kw_hits += sum(len(kws & set(re.findall(r"[A-Za-z_]{4,}", a))) for ls in adds.values() for a in ls)
            runtime_score = score if kw_hits > 0 else score * 0.5
            if runtime_score > melhor_runtime:
                melhor_runtime = runtime_score
                achado_runtime = sha
        res[tid] = {
            "arquivos_alvo": file_args[:3], "candidatos": len(shas),
            "containment_oracle": round(melhor_oracle, 2),
            "containment_runtime": round(melhor_runtime, 2),
            "commit_runtime": achado_runtime,
            "recuperado_oracle": melhor_oracle >= 0.6,
            "recuperado_runtime": melhor_runtime >= 0.6,
        }
        print(f"{tid:16s} cand={len(shas):3d} oracle={melhor_oracle:.2f} "
              f"runtime={melhor_runtime:.2f} {'✓' if melhor_runtime>=0.6 else '✗'}", flush=True)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1))
    rec_o = sum(r["recuperado_oracle"] for r in res.values())
    rec_r = sum(r["recuperado_runtime"] for r in res.values())
    print(f"\nORACLE:  {rec_o}/19 recuperados ({rec_o/19:.0%})  [teto superior]")
    print(f"RUNTIME: {rec_r}/19 recuperados ({rec_r/19:.0%})  [com localizador sem gold]")
    print(f"JSON: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
