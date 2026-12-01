#!/usr/bin/env python3
"""triage: indexacao deterministica do problema + classificacao (sem LLM). stdlib only.

Uso:
  python3 scripts/triage.py --workspace /workspace --issue-file issue.txt
  python3 scripts/triage.py --workspace /workspace --issue "<texto da issue>"
  python3 scripts/triage.py --workspace /workspace --keywords foo,bar

Saida: texto compacto no stdout + escreve .git/agent/triage.json / triage.txt
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

SRC_DIRS = ("src/", "lib/", "app/")
TEST_DIRS = ("tests", "test", "testing")
CI_KEYS = (".github/", "workflow", ".circleci", "azure-pipelines", "tox.ini", "noxfile",
           "requirements", "pyproject.toml", "setup.cfg", "setup.py", "pip install", "pin", "urllib3-version", "ci")
DOCS_KEYS = ("docs_src", "examples/", "docs/", "example")
STOP = {
    "the", "and", "for", "with", "this", "that", "from", "when", "then", "into", "should", "would",
    "must", "have", "has", "had", "not", "are", "was", "were", "been", "will", "can", "could",
    "issue", "bug", "fix", "fixed", "fixes", "add", "added", "adds", "add", "use", "using", "used",
    "get", "set", "new", "old", "value", "values", "type", "types", "name", "names", "return",
    "returns", "returned", "case", "cases", "where", "what", "how", "why", "all", "any", "some",
    "more", "most", "other", "than", "like", "such", "each", "but", "out", "its", "our", "you",
    "your", "they", "them", "there", "here", "also", "see", "per", "via", "non", "due", "only",
    "definition", "string", "method", "function", "class", "error", "message", "tests", "test",
}


def find_workspace(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).resolve()
    cur = Path.cwd().resolve()
    for cand in (Path("/workspace"), cur):
        if (cand / ".git").exists() or any(cand.glob("*.py")):
            return cand
    return cur


def tracked_files(ws: Path) -> list[str]:
    try:
        out = subprocess.run(["git", "ls-files"], cwd=ws, capture_output=True, text=True, check=True).stdout
        files = [f for f in out.splitlines() if f.strip()]
        if files:
            return files
    except Exception:
        pass
    return [str(p.relative_to(ws)) for p in ws.rglob("*") if p.is_file() and ".git" not in p.parts]


def read(ws: Path, rel: str, cap: int = 400_000) -> str:
    try:
        data = (ws / rel).read_bytes()[:cap]
        return data.decode("utf-8", "replace")
    except Exception:
        return ""


def extract_identifiers(text: str) -> list[str]:
    toks = re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}(?:\.[A-Za-z_][A-Za-z0-9_]+)*", text)
    score: Counter[str] = Counter()
    for t in toks:
        base = t.split(".")[-1]
        if base.lower() in STOP or len(base) < 3:
            continue
        weight = 2 if (base[:1].isupper() or "_" in base or "." in t or base.isupper()) else 1
        score[base] += weight
        if "." in t:
            score[t] += weight + 1
    return [w for w, _ in score.most_common(40)]


def rank_candidates(ws: Path, files: list[str], ids: list[str], limit: int = 8) -> list[dict]:
    src = [f for f in files if f.endswith(".py") and not any(p in TEST_DIRS for p in Path(f).parts)]
    bodies = {rel: read(ws, rel) for rel in src}
    n = max(1, len(src))
    import math
    def idf(ident: str) -> float:
        df = sum(1 for b in bodies.values() if re.search(r"(?<![A-Za-z0-9_])" + re.escape(ident) + r"(?![A-Za-z0-9_])", b))
        return math.log((n + 1) / (df + 1)) + 1.0
    scored: list[tuple[float, str, list[str]]] = []
    for rel, body in bodies.items():
        if not body:
            continue
        stem = Path(rel).stem.lower()
        name_hits = [i for i in ids if len(i) >= 4 and (i.lower() in stem or stem in i.lower())]
        hits = [i for i in ids if re.search(r"(?<![A-Za-z0-9_])" + re.escape(i) + r"(?![A-Za-z0-9_])", body)]
        for i in name_hits:
            if i not in hits:
                hits.append(i)
        if not hits:
            continue
        score = sum(body.count(i) * idf(i) for i in hits)
        score *= 1.6 if any(rel.startswith(d) for d in SRC_DIRS) else 1.0
        name = Path(rel).stem.lower()
        score *= 1.8 if any(name in i.lower() or i.lower() in name for i in hits) else 1.0
        scored.append((score, rel, hits))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [{"file": rel, "hits": hits, "score": round(score, 2)} for score, rel, hits in scored[:limit]]


def coupled_sites(ws: Path, files: list[str], ids: list[str], candidates: list[str], limit: int = 12) -> list[dict]:
    common = STOP | {"code", "status", "name", "value", "type", "definition", "tests", "test", "string", "error", "errors", "method", "function", "class", "exception", "message", "return", "returns"}
    top = [i for i in ids[:15] if len(i) >= 4 and not i.isupper() and i.lower() not in common][:8]
    out = []
    for ident in top:
        pat = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(ident) + r"(?![A-Za-z0-9_])")
        src = [f for f in files
               if f.endswith(".py")
               and not any(p in TEST_DIRS for p in Path(f).parts)
               and pat.search(read(ws, f))]
        extra = [f for f in src if f not in candidates]
        if extra:
            out.append({"identifier": ident, "tambem_em": extra[:6]})
    return out[:limit]


def candidate_tests(ws: Path, files: list[str], ids: list[str], candidates: list[str], limit: int = 6) -> list[str]:
    tests = [f for f in files if f.endswith(".py") and any(p in TEST_DIRS for p in Path(f).parts)]
    hits: Counter[str] = Counter()
    for rel in tests:
        body = read(ws, rel)
        for i in ids[:12]:
            if re.search(r"(?<![A-Za-z0-9_])" + re.escape(i) + r"(?![A-Za-z0-9_])", body):
                hits[rel] += 1
    for cand in candidates:
        stem = Path(cand).stem
        for rel in tests:
            if stem.lower() in Path(rel).stem.lower():
                hits[rel] += 1
    return [t for t, _ in hits.most_common(limit)]


def classify(issue: str, files: list[str], candidates: list[dict], coupled: list[dict], issue_lower: str) -> tuple[str, list[str]]:
    flags = []
    low_repo = "\n".join(files).lower()
    if any(k in issue_lower for k in CI_KEYS):
        flags.append("menciona_ci_ou_config")
    if any(k in issue_lower for k in DOCS_KEYS):
        flags.append("menciona_docs_ou_exemplo")
    has_symbol_hit = bool(candidates)
    sparse = not has_symbol_hit
    if sparse:
        flags.append("issue_sem_identificador_no_repo")
    multi = len(candidates) >= 2
    if multi:
        flags.append("multiplos_candidatos")
    coupled = bool(coupled)
    if coupled:
        flags.append("simbolo_em_varios_arquivos")

    # precedencia: docs_example > ci_or_config > sparse > multi_site > ...
    docs_repo = any(d in low_repo for d in ("docs_src/", "examples/", "docs/"))
    if ("docs_src" in issue_lower or ("docs" in issue_lower and "example" in issue_lower)) and docs_repo:
        cls = "docs_example"
    elif any(k in issue_lower for k in (".github/", "workflow", ".circleci", "azure-pipelines", "tox.ini", "noxfile")) and not has_symbol_hit:
        cls = "ci_or_config"
    elif sparse:
        cls = "sparse_issue"
    elif coupled:
        cls = "multi_site"
    elif any(k in issue_lower for k in ("add ", "support ", "allow ", "introduce ", "new ")):
        cls = "feature"
    else:
        cls = "bug_fix"
    return cls, flags


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", default=None)
    ap.add_argument("--issue-file", default=None)
    ap.add_argument("--issue", default=None)
    ap.add_argument("--keywords", default=None, help="identificadores separados por virgula (extra)")
    ap.add_argument("--limit", type=int, default=8)
    args = ap.parse_args()

    ws = find_workspace(args.workspace)
    issue = ""
    if args.issue_file:
        p = Path(args.issue_file)
        issue = p.read_text(encoding="utf-8", errors="replace") if p.exists() else (ws / args.issue_file).read_text(encoding="utf-8", errors="replace") if (ws / args.issue_file).exists() else ""
    if args.issue:
        issue += "\n" + args.issue

    files = tracked_files(ws)
    ids = extract_identifiers(issue)
    if args.keywords:
        ids = list(dict.fromkeys(args.keywords.split(",") + ids))
    ids = [i for i in ids if i]

    candidates = rank_candidates(ws, files, ids, args.limit) if ids else []
    coupled = coupled_sites(ws, files, ids, [c["file"] for c in candidates]) if ids else []
    tests = candidate_tests(ws, files, ids, [c["file"] for c in candidates]) if ids else []
    cls, flags = classify(issue, files, candidates, coupled, issue.lower())
    docs_src = any("docs_src/" in f or f.startswith("examples/") or "/examples/" in f for f in [c["file"] for c in candidates])

    result = {
        "classe": cls,
        "flags": flags,
        "identificadores": ids[:25],
        "candidatos": candidates,
        "pontos_que_mudam_juntos": coupled,
        "testes_candidatos": tests,
        "docs_src": docs_src,
        "repo_py_files": len([f for f in files if f.endswith(".py")]),
    }

    git_agent = ws / ".git" / "agent"
    try:
        git_agent.mkdir(parents=True, exist_ok=True)
        (git_agent / "triage.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    except Exception:
        pass

    lines = [f"classe: {cls}", f"flags: {', '.join(flags) or 'nenhuma'}"]
    if ids:
        lines.append("identificadores: " + ", ".join(ids[:15]))
    if candidates:
        lines.append("candidatos (arquivo de codigo, hits):")
        for c in candidates:
            lines.append(f"  - {c['file']}  [{', '.join(c['hits'][:5])}]")
    if coupled:
        lines.append("pontos que mudam juntos:")
        for c in coupled[:8]:
            lines.append(f"  - {c['identifier']} tambem em: {', '.join(c['tambem_em'][:4])}")
    if tests:
        lines.append("testes candidatos: " + ", ".join(tests))
    if docs_src:
        lines.append("docs_src: candidato sob docs_src/examples")
    text = "\n".join(lines)
    try:
        (git_agent / "triage.txt").write_text(text + "\n", encoding="utf-8")
    except Exception:
        pass
    print(text)


if __name__ == "__main__":
    main()
