#!/usr/bin/env python3
"""E5 — Guardião de propriedades: score determinístico dos patches reais do
painel v6 (gate 20261124_221806) e separação contra os rótulos honestos do
re-julgamento fiel (14 resolvidas / 4 não / 1 injulgável).

Score parte de 10 e é penalizado por propriedades de risco (NUNCA reprova sozinho):
  tests/CI tocado -4 · arquivo extra -1.5 · arquivo novo -2 · import novo -1 (cap -3)
  >15 linhas adicionadas -0.1/linha (cap -3) · churn de 'def' -1 (cap -2) · patch vazio -5
Sucesso (plano): falhas pontuam abaixo das resolvidas sem rebaixar acertos.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
GATE = ROOT / "experimentos/comum/artefatos/gate/20261124_221806/v6"
REJULG = ROOT / "experimentos/10_esteira_harness/resultados/rejulgamento_v6_fiel.json"
OUT = Path(__file__).parent / "saidas" / "e5_guardiao.json"
sys.path.insert(0, str(Path(__file__).parent))
from e4_recuperador import parse_patch  # noqa: E402

CI_HINTS = ("tox.ini", ".github", "setup.cfg", "setup.py", "noxfile", "pyproject",
            "Makefile", ".pre-commit", "CI")


def load_labels() -> dict:
    data = json.loads(REJULG.read_text())
    labels = {}
    for e in data:
        t = e.get("tarefa") or e.get("instance_id") or e.get("task")
        labels[t] = e.get("resolved")
    return labels


def score_patch(patch: str) -> dict:
    files = parse_patch(patch)
    n_files = len(files)
    paths = [p for p, _ in files]
    adds = dels = new_files = imports = defs = 0
    tests_ci = any(any(h in p or p.startswith(h) for h in
                       ("tests/", "test_", *CI_HINTS)) for p in paths)
    for p, hunks in files:
        for old_start, body in hunks:
            if old_start == 0:
                new_files += 1
            for tag, ln in body:
                if tag == "add":
                    adds += 1
                    if re.match(r"^\s*(import |from \S+ import )", ln):
                        imports += 1
                    if re.match(r"^\s*(async )?def ", ln):
                        defs += 1
                elif tag == "del":
                    dels += 1
                    if re.match(r"^\s*(async )?def ", ln):
                        defs += 1
    vazio = adds == 0 and dels == 0
    score = 10.0
    viol = []
    if tests_ci:
        score -= 4; viol.append("tests/CI")
    score -= 1.5 * max(0, n_files - 1)
    if n_files > 1:
        viol.append(f"{n_files} arquivos")
    if new_files:
        score -= 2; viol.append("arquivo novo")
    if imports:
        score -= min(3, imports); viol.append(f"{imports} import(s) novo(s)")
    extra = max(0, adds - 15)
    if extra:
        score -= min(3, 0.1 * extra); viol.append(f"{adds} adds")
    if defs:
        score -= min(2, defs); viol.append(f"{defs} churn de def")
    if vazio:
        score -= 5; viol.append("patch vazio")
    return {"score": round(max(0.0, score), 1), "violacoes": viol,
            "n_files": n_files, "adds": adds, "dels": dels, "vazio": vazio}


def main() -> int:
    labels = load_labels()
    rows = []
    for tdir in sorted(GATE.iterdir()):
        if not tdir.is_dir():
            continue
        tid = tdir.name
        pfile = tdir / "patches" / f"{tid}.patch"
        lab = labels.get(tid, "?")
        if not pfile.exists():
            rows.append({"tarefa": tid, "label": lab, "score": 0,
                         "violacoes": ["sem patch"]})
            continue
        r = score_patch(pfile.read_text(errors="replace"))
        rows.append({"tarefa": tid, "label": lab, **r})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1))

    print(f"{'tarefa':18s} {'label':7s} {'score':6s} violações")
    for r in sorted(rows, key=lambda x: x["score"]):
        print(f"{r['tarefa']:18s} {str(r['label']):7s} {r['score']:6.1f} {', '.join(r['violacoes'])}")
    ok = [r for r in rows if r["label"] is True]
    fail = [r for r in rows if r["label"] is False]
    inc = [r for r in rows if r["label"] not in (True, False)]
    if ok and fail:
        m_ok = sum(r["score"] for r in ok) / len(ok)
        m_fail = sum(r["score"] for r in fail) / len(fail)
        ordenada = sorted(rows, key=lambda x: x["score"])
        bottom = {r["tarefa"] for r in ordenada[:len(fail)]}
        acertos_rebaixados = [r["tarefa"] for r in ok
                              if r["score"] < min(x["score"] for x in fail)]
        sep = sum(1 for r in fail if r["tarefa"] in bottom)
        print(f"\nmédia score resolvidas={m_ok:.1f} · falhas={m_fail:.1f}")
        print(f"falhas no bottom-{len(fail)}: {sep}/{len(fail)}")
        print(f"resolvidas rebaixadas abaixo da pior falha: {acertos_rebaixados or 'nenhuma'}")
        criterio = sep >= max(2, int(0.6 * len(fail))) and not acertos_rebaixados
        print(f"CRITÉRIO (separa ≥60% das falhas sem rebaixar acertos): {'ATENDIDO' if criterio else 'NÃO ATENDIDO'}")
        print(f"excluídas (injulgável/erro): {[r['tarefa'] for r in inc]}")
    print(f"\nJSON: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
