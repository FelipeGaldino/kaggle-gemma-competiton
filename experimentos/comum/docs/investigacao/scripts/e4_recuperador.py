#!/usr/bin/env python3
"""E4 — Recuperador por versão futura (sem LLM).

Para cada tarefa do painel: extrai o snapshot, aplica o gold patch em memória
(corpo completo do hunk: ctx/del/add), localiza o(s) arquivo(s)-alvo na versão
INSTALADA do pacote (site-packages do venv — versões futuras: requests 2.34.2,
rich 15.0.0, fastapi 0.141.1, httpx 0.28.1) e mede, por hunk, a similaridade de
janelas:  r_inst = sim(instalada, gold)   r_snap = sim(snapshot, gold)
Recuperável se r_inst >= 0.85 e r_inst - r_snap >= 0.10.

Âncora da localização na instalada = linhas ADICIONADAS pelo gold (a impressão
digital do fix — linhas removidas não existem no código corrigido).

Saída: saidas/e4_recuperador.json + tabela no stdout.
"""
from __future__ import annotations

import difflib
import json
import re
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
TASKS = ROOT / "data-tests" / "tasks.jsonl"
SNAPS = ROOT / "data-tests" / "snapshots"
SITE = sorted(ROOT.glob(".venv/lib/python*/site-packages"))
OUT = Path(__file__).parent / "saidas" / "e4_recuperador.json"

PANEL = ["fastapi_12942", "fastapi_5077", "httpx_3672", "requests_6589",
         "requests_6592", "requests_6629", "requests_6644", "requests_6757",
         "requests_7205", "requests_7309", "requests_7315", "requests_7328",
         "requests_7427", "requests_7433", "requests_7502", "requests_7505",
         "rich_3064", "rich_3469", "rich_3772"]
LABELS = {"httpx_3672": False, "requests_6757": False, "rich_3064": False,
          "rich_3469": False, "rich_3772": None}


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def load_tasks() -> dict:
    d = {}
    for line in open(TASKS, encoding="utf-8"):
        t = json.loads(line)
        if t["instance_id"] in PANEL:
            d[t["instance_id"]] = t
    return d


def parse_patch(patch: str):
    """-> [(path, [hunk])], hunk = (old_start, body), body = [(tag, linha)]."""
    files: list[tuple[str, list]] = []
    cur = None
    body: list[tuple[str, str]] = []
    old_start = 0
    in_hunk = False

    def flush():
        nonlocal body, in_hunk
        if in_hunk and cur is not None and body:
            cur[1].append((old_start, body))
        body, in_hunk = [], False

    for ln in patch.splitlines():
        if ln.startswith("--- a/") or ln.startswith("--- /dev/null"):
            flush()
            path = re.sub(r"^--- (?:a/)?", "", ln).split("\t")[0]
            cur = (path, [])
            files.append(cur)
            continue
        if ln.startswith(("+++", "diff ", "index ", "new file", "deleted file")):
            continue
        m = re.match(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", ln)
        if m:
            flush()
            old_start, in_hunk = int(m.group(1)), True
            body = []
            continue
        if in_hunk:
            if ln.startswith("-"):
                body.append(("del", ln[1:]))
            elif ln.startswith("+"):
                body.append(("add", ln[1:]))
            else:
                body.append(("ctx", ln[1:] if ln.startswith(" ") else ln))
    flush()
    return [(p, h) for p, h in files if h]


def hunk_parts(hunk):
    _, body = hunk
    pre = [l for tag, l in body[:8] if tag == "ctx"]
    removed = [l for tag, l in body if tag == "del"]
    added = [l for tag, l in body if tag == "add"]
    return pre, removed, added


def apply_hunks(lines: list[str], hunks) -> list[str]:
    out = list(lines)
    off = 0
    for old_start, body in hunks:
        expect = [l for tag, l in body if tag in ("ctx", "del")]
        repl = [l for tag, l in body if tag in ("ctx", "add")]
        pos = old_start - 1 + off
        seg = [norm(x) for x in out[pos:pos + len(expect)]]
        if seg != [norm(x) for x in expect]:
            found = None
            for i in range(max(0, pos - 80), min(len(out) - len(expect) + 1, pos + 80)):
                if [norm(x) for x in out[i:i + len(expect)]] == [norm(x) for x in expect]:
                    found = i
                    break
            if found is None:
                raise ValueError("hunk não localizado para aplicar")
            pos = found
        out[pos:pos + len(expect)] = repl
        off += len(repl) - len(expect)
    return out


def window(lines: list[str], pos: int, before=6, after=14) -> list[str]:
    a = max(0, pos - before)
    return [norm(x) for x in lines[a:pos + after] if x.strip()]


def locate(lines: list[str], pre, removed, added) -> tuple[int | None, str]:
    """Âncora prioritária = linhas ADICIONADAS (impressão digital do fix).
    Retorna (posição, via) com via em {'added','ctx'} ou (None,'')."""
    def find(seq):
        seq = [norm(x) for x in seq if norm(x)][:3]
        if not seq:
            return None
        n = len(seq)
        for i in range(len(lines) - n + 1):
            if [norm(x) for x in lines[i:i + n]] == seq:
                return i
        for i, l in enumerate(lines):
            if norm(l) == seq[0]:
                return i
        return None
    if added:
        pos = find(added)
        if pos is not None:
            return pos, "added"
    pos = find(pre[-4:] if pre else [])
    return (pos, "ctx") if pos is not None else (None, "")


def fix_present_pkg(pkg_dir: Path, added: list[str]) -> str | None:
    """Procura as linhas adicionadas do gold VERBATIM em qualquer .py do pacote
    instalado (sobrevive a renomeação/movimentação de módulo)."""
    seq = [norm(x) for x in added if norm(x)][:3]
    if not seq:
        return None
    forte = len(seq) >= 2 or min(len(s) for s in seq) >= 18  # rejeita linha genérica curta
    if not forte:
        return None
    n = len(seq)
    for f in sorted(pkg_dir.rglob("*.py")):
        try:
            lines = f.read_text(errors="replace").splitlines()
        except OSError:
            continue
        for i in range(len(lines) - n + 1):
            if [norm(x) for x in lines[i:i + n]] == seq:
                return str(f.relative_to(pkg_dir))
    return None


def installed_path(snap_rel: str) -> Path | None:
    parts = Path(snap_rel).parts
    cands: list[tuple[str, ...]] = [parts]
    if parts[0] == "src":
        cands.append(parts[1:])
    cands.append(parts[1:])
    for sp in SITE:
        for c in cands:
            p = sp / Path(*c)
            if p.exists():
                return p
    return None


def pkg_version(inst_f: Path) -> str:
    pkg = inst_f.relative_to(SITE[0]).parts[0]
    hits = list(SITE[0].glob(f"{pkg}-*.dist-info"))
    return hits[0].name if hits else pkg


def added_has_signal(hunks) -> bool:
    """Há ao menos um hunk com linhas adicionadas suficientemente distintivas?"""
    for h in hunks:
        added = hunk_parts(h)[2]
        seq = [norm(x) for x in added if norm(x)]
        if seq and (len(seq) >= 2 or min(len(s) for s in seq) >= 18):
            return True
    return False


def run_task(tid: str, gold: str, tmp: Path) -> dict:
    tgz = SNAPS / f"{tid}.tgz"
    sdir = tmp / tid
    with tarfile.open(tgz) as tf:
        tf.extractall(sdir, filter="data")
    entries = parse_patch(gold)
    res = {"arquivos": [], "hunks": [], "recuperaveis": 0, "total_hunks": 0,
           "nao_mapeados": [], "veredito": None}
    for path, hunks in entries:
        rel = Path(path)
        if rel.parts and rel.parts[0] in ("tests", "test"):
            continue
        snap_f = sdir / rel
        if not snap_f.exists():
            res["nao_mapeados"].append(f"{path} (não está no snapshot)")
            continue
        snap_lines = snap_f.read_text(errors="replace").splitlines()
        try:
            gold_lines = apply_hunks(snap_lines, hunks)
        except ValueError as e:
            res["arquivos"].append({"path": path, "erro": str(e)})
            continue
        inst_f = installed_path(path)
        if inst_f is None:
            # módulo pode ter sido movido/refatorado na versão nova: procura o fix
            # no pacote inteiro antes de declarar não-mapeado
            pkg = Path(path).parts[1] if Path(path).parts[0] == "src" else Path(path).parts[0]
            pkg_dir = SITE[0] / pkg
            if pkg_dir.exists() and added_has_signal(hunks):
                achados = [fix_present_pkg(pkg_dir, a) for _, _, a in
                           (hunk_parts(h) for h in hunks)]
                for h, alvo in zip(hunks, achados):
                    _, _, added = hunk_parts(h)
                    if not added:
                        continue
                    res["total_hunks"] += 1
                    if alvo:
                        res["hunks"].append({"path": path, "veredito": "fix_present",
                                             "onde": f"{pkg}/{alvo} (módulo movido)"})
                        res["recuperaveis"] += 1
                    else:
                        res["hunks"].append({"path": path,
                                             "veredito": "nao_encontrada_no_pacote"})
                continue
            res["nao_mapeados"].append(f"{path} (sem pacote instalado)")
            continue
        inst_lines = inst_f.read_text(errors="replace").splitlines()
        res["arquivos"].append({"path": path, "instalada": pkg_version(inst_f)})
        for h in hunks:
            pre, removed, added = hunk_parts(h)
            old_start = h[0]
            res["total_hunks"] += 1
            w_snap = window(snap_lines, max(0, old_start - 3))
            w_gold = window(gold_lines, max(0, old_start - 3))
            pos, via = locate(inst_lines, pre, removed, added)
            if pos is None and added and res["arquivos"]:
                # caminho mudou de lugar na versão nova: busca o fix no pacote inteiro
                pkg_dir = inst_f.parents[0]
                alvo = fix_present_pkg(pkg_dir, added)
                if alvo:
                    res["hunks"].append({"path": path, "veredito": "fix_present",
                                         "onde": f"{pkg_dir.name}/{alvo} (módulo movido)"})
                    res["recuperaveis"] += 1
                    continue
                res["hunks"].append({"path": path, "veredito": "nao_localizada_na_instalada"})
                continue
            if via == "added":
                # verificação estrita: a sequência COMPLETA de linhas adicionadas
                # tem que estar em pé no destino (elimina coincidência de 1ª linha)
                ok = [norm(x) for x in inst_lines[pos:pos + len(added)]] == [norm(x) for x in added]
                if ok:
                    res["hunks"].append({"path": path, "veredito": "fix_present",
                                         "onde": f"{inst_f.relative_to(inst_f.parents[2])}:{pos+1}"})
                    res["recuperaveis"] += 1
                else:
                    res["hunks"].append({"path": path, "veredito": "fix_dubio",
                                         "detalhe": "1ª linha casou, sequência não"})
                continue
            w_inst = window(inst_lines, pos)
            r_inst = difflib.SequenceMatcher(None, w_inst, w_gold).ratio()
            r_snap = difflib.SequenceMatcher(None, w_snap, w_gold).ratio()
            if r_inst >= 0.85 and r_inst - r_snap >= 0.10:
                hv = "recuperado_janela"
                res["recuperaveis"] += 1
            elif r_snap >= 0.85 and abs(r_inst - r_snap) < 0.10:
                hv = "instalada_igual_snapshot_sem_fix"
            elif r_inst >= 0.60:
                hv = "divergiu_parcial"
            else:
                hv = "instalada_sem_fix"
            res["hunks"].append({"path": path, "veredito": hv, "via": via,
                                 "r_instalada_gold": round(r_inst, 2),
                                 "r_snapshot_gold": round(r_snap, 2)})
    nm = len(res["nao_mapeados"])
    if nm and res["total_hunks"] == 0:
        res["veredito"] = "NAO_APLICAVEL(arquivo-novo)"
    elif nm and res["recuperaveis"] == 0:
        res["veredito"] = f"PARCIAL({nm} arquivo(s) sem versão instalada)"
    elif res["recuperaveis"] and res["recuperaveis"] >= max(1, res["total_hunks"] // 2):
        res["veredito"] = "RECUPERADO"
    elif res["recuperaveis"]:
        res["veredito"] = "PARCIAL"
    else:
        res["veredito"] = "SEM_FIX_UPSTREAM"
    return res


def main() -> int:
    tasks = load_tasks()
    results = {}
    with tempfile.TemporaryDirectory(prefix="e4_rec_") as td:
        tmp = Path(td)
        for tid in PANEL:
            try:
                results[tid] = run_task(tid, tasks[tid]["patch"], tmp)
            except Exception as e:  # noqa: BLE001
                results[tid] = {"veredito": f"ERRO:{type(e).__name__}", "detalhe": str(e)[:200]}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=1))
    print(f"{'tarefa':18s} {'label':8s} {'veredito':40s} hunks_rec")
    for tid, r in results.items():
        lab = str(LABELS.get(tid))
        print(f"{tid:18s} {lab:8s} {r.get('veredito','?'):40s} "
              f"{r.get('recuperaveis',0)}/{r.get('total_hunks',0)}")
    rec = [t for t, r in results.items() if str(r.get('veredito', '')).startswith('RECUPERADO')]
    parc = [t for t, r in results.items() if str(r.get('veredito', '')).startswith('PARCIAL')]
    print(f"\nRECUPERADOS: {len(rec)}/19 -> {rec}")
    print(f"PARCIAIS:    {len(parc)} -> {parc}")
    print(f"JSON: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
