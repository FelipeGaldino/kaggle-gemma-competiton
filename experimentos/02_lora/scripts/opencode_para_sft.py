#!/usr/bin/env python3
"""Converte sessoes JSON do OpenCode (formato json) em dataset SFT no formato ADK.

Permite usar o OpenCode (harness mais forte) como gerador de trajetorias de
alta qualidade e alimentar o LoRA da submissao ADK. Mapeia as ferramentas do
OpenCode para as 5 ferramentas ativas da submissao ADK (`run_command`,
`edit_file`, `write_file`, `get_status`, `submit_patch`) — incluindo `read` ->
`run_command` via `sed -n` (evita `read_file`, removido por FileReadError) —
e injeta um `submit_patch` final quando ausente.

Uso:
  ./.venv/bin/python src/opencode_para_sft.py artefatos/opencode/requests_6592 \
      --saida artefatos/lora/sft_opencode.jsonl
  ./.venv/bin/python src/opencode_para_sft.py --todas --saida ...
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TAREFAS = ROOT / "experimentos" / "comum" / "dados" / "tasks.jsonl"
ARTEFATOS = ROOT / "experimentos" / "comum" / "artefatos"
SYSTEM_PROMPT_PATH = ROOT / "experimentos" / "01_submissao_adk" / "submission" / "prompts" / "system.md"

ARGS_INT = {"start_line", "end_line", "line", "timeout", "max_lines"}


def carregar_tarefas() -> dict[str, dict]:
    out = {}
    if TAREFAS.exists():
        for l in TAREFAS.read_text().splitlines():
            if l.strip():
                d = json.loads(l)
                out[d["instance_id"]] = d
    return out


def normalizar_args(nome: str, args: dict) -> dict:
    saida = {}
    for k, v in (args or {}).items():
        if k in ARGS_INT and isinstance(v, str):
            try:
                v = int(v)
            except ValueError:
                pass
        saida[k] = v
    return saida


def _get(inp, *keys):
    for k in keys:
        if isinstance(inp, dict) and k in inp and inp[k] is not None:
            return inp[k]
    return None


def mapear_tool(nome: str, inp: dict):
    inp = inp or {}
    n = (nome or "").lower()
    if n in ("read",):
        fp = _get(inp, "path", "filePath", "filepath", "file")
        if fp is None:
            return None
        off = _get(inp, "offset", "start_line")
        lim = _get(inp, "limit", "end_line")
        try:
            start = max(1, int(off) + 1) if off is not None else 1
        except (TypeError, ValueError):
            start = 1
        try:
            end = start + max(1, int(lim)) - 1 if lim is not None else start + 149
        except (TypeError, ValueError):
            end = start + 149
        return "run_command", {"command": f"sed -n '{start},{end}p' {shlex.quote(str(fp))}"}
    if n in ("edit", "patch"):
        args = {
            "filepath": _get(inp, "path", "filePath", "filepath", "file"),
            "old_string": _get(inp, "oldString", "old_string", "old"),
            "new_string": _get(inp, "newString", "new_string", "new"),
        }
        if args["filepath"] is None or args["old_string"] is None or args["new_string"] is None:
            return None
        return "edit_file", normalizar_args("edit_file", args)
    if n in ("write",):
        args = {
            "filepath": _get(inp, "path", "filePath", "filepath", "file"),
            "content": _get(inp, "content", "contents", "text"),
        }
        if args["filepath"] is None or args["content"] is None:
            return None
        return "write_file", normalizar_args("write_file", args)
    if n in ("shell", "bash"):
        cmd = _get(inp, "command", "cmd", "script")
        if cmd is None:
            return None
        return "run_command", {"command": cmd}
    if n in ("grep", "glob", "list", "ls"):
        if n == "grep":
            pat = _get(inp, "pattern", "query", "search")
            path = _get(inp, "path", "directory", "dir") or "."
            cmd = "grep -rn %r %s" % (pat, path) if pat else "grep -rn ."
        elif n == "glob":
            pat = _get(inp, "pattern", "glob") or "*"
            path = _get(inp, "path", "directory") or "."
            cmd = "find %s -name %r" % (path, pat)
        else:
            path = _get(inp, "path", "directory") or "."
            cmd = "ls -la %s" % path
        return "run_command", {"command": cmd}
    if n in ("submit_patch", "submit"):
        return "submit_patch", {}
    if n in ("get_status", "status"):
        return "get_status", {}
    return None


def _obs_text(part: dict) -> str:
    state = part.get("state") or {}
    out = state.get("output")
    if out is None:
        content = state.get("content") or []
        if isinstance(content, list):
            out = "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
        else:
            out = content
    if out is None:
        out = ""
    return str(out)[:12000]


def sessao_para_messages(sessao_path: Path, task: dict, system_prompt: str):
    eventos = []
    with sessao_path.open() as f:
        for linha in f:
            if linha.strip():
                try:
                    eventos.append(json.loads(linha))
                except Exception:
                    continue
    if not eventos:
        return None

    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    problema = (task.get("problem_statement") or "").strip()
    hints = (task.get("hints_text") or "").strip()
    user = problema
    if hints:
        user += "\n\n## Hints\n" + hints
    messages.append({"role": "user", "content": user})

    pendentes = {}
    ordem_msg = []
    textos = {}
    for ev in eventos:
        if ev.get("type") == "text":
            mid = (ev.get("part") or {}).get("messageID")
            txt = (ev.get("part") or {}).get("text") or ""
            if mid:
                textos[mid] = (textos.get(mid, "") + "\n" + txt).strip()
            continue
        if ev.get("type") != "tool_use":
            continue
        part = ev.get("part") or {}
        mid = part.get("messageID")
        tool = part.get("tool")
        state = part.get("state") or {}
        inp = state.get("input") or {}
        mapeado = mapear_tool(tool, inp)
        if mapeado is None:
            continue
        nome, args = mapeado
        tc_id = part.get("id") or "call_%d" % len(ordem_msg)
        tc = {
            "id": tc_id,
            "type": "function",
            "function": {"name": nome, "arguments": json.dumps(args, ensure_ascii=False)},
        }
        obs = _obs_text(part)
        if mid not in pendentes:
            pendentes[mid] = []
            ordem_msg.append(mid)
        pendentes[mid].append((tc, nome, obs))

    emitidos = set()
    for mid in ordem_msg:
        if mid in emitidos:
            continue
        emitidos.add(mid)
        tcs = pendentes[mid]
        msg_txt = textos.get(mid, "")
        m = {"role": "assistant", "content": msg_txt, "tool_calls": [tc for tc, _, _ in tcs]}
        messages.append(m)
        for tc, nome, obs in tcs:
            messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "name": nome,
                "content": obs,
            })

    for mid, txt in textos.items():
        if mid not in emitidos and txt:
            messages.append({"role": "assistant", "content": txt})

    if not any(
        m.get("role") == "assistant" and any(
            (tc.get("function") or {}).get("name") == "submit_patch"
            for tc in (m.get("tool_calls") or [])
        ) for m in messages
    ):
        messages.append({
            "role": "assistant",
            "content": "",
            "tool_calls": [{
                "id": "call_submit_final",
                "type": "function",
                "function": {"name": "submit_patch", "arguments": "{}"},
            }],
        })
        messages.append({
            "role": "tool",
            "tool_call_id": "call_submit_final",
            "name": "submit_patch",
            "content": "submitted",
        })

    if not any(m["role"] == "assistant" for m in messages):
        return None
    return messages


def carregar_vereditos_pasta(pasta: Path) -> dict:
    vereditos = {}
    resumo = pasta / "resultado.json"
    if resumo.exists():
        try:
            d = json.loads(resumo.read_text())
            if isinstance(d, dict):
                if "pytest_ok" in d:
                    chave = d.get("task") or pasta.name
                    vereditos[chave] = bool(d.get("pytest_ok") or d.get("resolved_robusto") or d.get("resolved"))
                if "por_tarefa" in d:
                    for _, tarefas in (d.get("por_tarefa") or {}).items():
                        for r in tarefas:
                            vereditos[r["task"]] = bool(r.get("resolved_robusto") or r.get("resolved"))
        except Exception:
            pass
    return vereditos


def coletar(pasta: Path, tarefas: dict) -> list:
    exemplos = []
    candidatos = list(pasta.rglob("session.jsonl")) + list(pasta.rglob("session.json"))
    if not candidatos and pasta.is_file():
        candidatos = [pasta]
    for arq in candidatos:
        task_id = None
        for part in arq.parts:
            if part in tarefas:
                task_id = part
                break
        if task_id is None and arq.stem in tarefas:
            task_id = arq.stem
        if task_id is None:
            rj = arq.parent / "resultado.json"
            if rj.exists():
                try:
                    d = json.loads(rj.read_text())
                    task_id = d.get("task")
                except Exception:
                    pass
        if task_id is None or task_id not in tarefas:
            continue
        task = tarefas[task_id]
        system_prompt = ""
        if SYSTEM_PROMPT_PATH.exists():
            system_prompt = SYSTEM_PROMPT_PATH.read_text()
        msgs = sessao_para_messages(arq, task, system_prompt)
        if not msgs:
            continue
        exemplos.append({"meta": {"task": task_id, "pasta": str(arq.parent)}, "messages": msgs})
    return exemplos


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pastas", nargs="*", help="pastas de avaliacao (com session.jsonl)")
    ap.add_argument("--todas", action="store_true", help="varre artefatos/opencode")
    ap.add_argument("--incluir-falhas", action="store_true")
    ap.add_argument("--saida", default=str(ARTEFATOS / "lora" / "sft_opencode.jsonl"))
    args = ap.parse_args()

    tarefas = carregar_tarefas()
    pastas = [Path(p) for p in args.pastas]
    if args.todas:
        base = ARTEFATOS / "opencode"
        if base.exists():
            pastas.append(base)

    if not pastas:
        sys.exit("informe pastas ou --todas")

    exemplos = []
    for pasta in pastas:
        if not pasta.exists():
            continue
        vereditos = carregar_vereditos_pasta(pasta)
        if pasta.is_dir():
            for sub in pasta.iterdir():
                if sub.is_dir():
                    vereditos.update(carregar_vereditos_pasta(sub))
        for ex in coletar(pasta, tarefas):
            task = ex["meta"]["task"]
            resolvido = vereditos.get(task)
            if resolvido is None:
                sp = Path(ex["meta"]["pasta"])
                v2 = carregar_vereditos_pasta(sp)
                resolvido = v2.get(task, resolvido)
            if resolvido is None and not args.incluir_falhas:
                continue
            if resolvido is False and not args.incluir_falhas:
                continue
            ex["meta"]["resolved"] = resolvido
            exemplos.append(ex)

    saida = Path(args.saida)
    saida.parent.mkdir(parents=True, exist_ok=True)
    with saida.open("w") as f:
        for e in exemplos:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    print("ok: %d trajetorias -> %s" % (len(exemplos), saida))
    for e in exemplos:
        passos = sum(1 for m in e["messages"] if m["role"] == "assistant")
        print("  %s: %d turnos do agente" % (e["meta"]["task"], passos))


if __name__ == "__main__":
    main()
