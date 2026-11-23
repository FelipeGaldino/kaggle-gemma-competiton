#!/usr/bin/env python3
"""Converte traces verificados do harness ADK em dataset de SFT para o LoRA.

Fonte: artefatos/<avaliacao>/<task>/traces/trace_<task>.json (ATIF), que contem
o prompt do sistema, o enunciado da tarefa, as mensagens do agente, as chamadas
de ferramenta (nome + argumentos) e as observacoes (resultados das ferramentas).
Formato de saida: messages no padrao OpenAI (system/user/assistant com
tool_calls/tool), pronto para tokenizer.apply_chat_template(tools=...) no treino.

Regras:
  - so entram trajetorias de tarefas RESOLVIDAS no veredito robusto
    (fail_to_pass ok + zero regressoes), salvo --incluir-falhas
  - turnos do agente sem texto e sem tool call sao descartados
  - argumentos de ferramenta sao normalizados (int como numero quando o schema
    do ADK espera int) para corrigir o modo de falha "start_line como string"

Uso:
  ./.venv/bin/python src/trajetorias_para_sft.py artefatos/gate/<data>/v3_nova \
      --saida artefatos/lora/sft_trajetorias.jsonl
  ./.venv/bin/python src/trajetorias_para_sft.py --todas --saida ...
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TAREFAS = ROOT / "experimentos" / "comum" / "dados" / "tasks.jsonl"
ARTEFATOS = ROOT / "experimentos" / "comum" / "artefatos"

# argumentos que o ADK espera como inteiro (corrige o erro FileReadError visto)
ARGS_INT = {"start_line", "end_line", "line", "timeout", "max_lines"}


def carregar_tarefas() -> dict[str, dict]:
    return {json.loads(l)["instance_id"]: json.loads(l)
            for l in TAREFAS.read_text().splitlines() if l.strip()}


def normalizar_argumentos(nome: str, args: dict) -> dict:
    """Converte strings numericas em int nos campos que o ADK espera int."""
    saida = {}
    for k, v in args.items():
        if k in ARGS_INT and isinstance(v, str):
            try:
                v = int(v)
            except ValueError:
                pass
        saida[k] = v
    return saida


def trace_para_messages(trace: dict, max_passos: int = 200) -> list[dict] | None:
    """Converte um trace ATIF em messages OpenAI (system/user/assistant/tool)."""
    passos = trace.get("steps", [])
    if not passos:
        return None
    messages: list[dict] = []
    ultimo = None
    for p in passos[:max_passos]:
        fonte = p.get("source")
        msg = (p.get("message") or "").strip()
        if fonte == "system":
            messages.append({"role": "system", "content": msg})
            ultimo = "system"
        elif fonte == "user":
            messages.append({"role": "user", "content": msg})
            ultimo = "user"
        elif fonte == "agent":
            chamadas = p.get("tool_calls") or []
            if not msg and not chamadas:
                continue
            m: dict = {"role": "assistant", "content": msg}
            if chamadas:
                m["tool_calls"] = [
                    {
                        "id": tc.get("tool_call_id") or f"call_{p.get('step_id')}_{i}",
                        "type": "function",
                        "function": {
                            "name": tc.get("function_name", ""),
                            "arguments": json.dumps(
                                normalizar_argumentos(tc.get("function_name", ""),
                                                      tc.get("arguments") or {}),
                                ensure_ascii=False),
                        },
                    }
                    for i, tc in enumerate(chamadas)
                ]
                messages.append(m)
                obs = (p.get("observation") or {}).get("content") or ""
                for tc, _ in zip(chamadas, chamadas):
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.get("tool_call_id")
                        or m["tool_calls"][chamadas.index(tc)]["id"],
                        "name": tc.get("function_name", ""),
                        "content": obs[:12000],
                    })
            else:
                messages.append(m)
            ultimo = "agent"
    if ultimo != "agent" or not any(m["role"] == "assistant" for m in messages):
        return None
    return messages


def carregar_vereditos(pasta: Path) -> dict[str, bool]:
    """Le resultado.json da pasta (ou do pai) para saber o que foi resolvido."""
    vereditos: dict[str, bool] = {}
    for base in (pasta, pasta.parent, pasta.parent.parent):
        resumo = base / "resultado.json"
        if not resumo.exists():
            continue
        try:
            d = json.loads(resumo.read_text())
            for nome, tarefas in (d.get("por_tarefa") or {}).items():
                for r in tarefas:
                    vereditos[r["task"]] = bool(r.get("resolved_robusto"))
        except Exception:
            pass
    return vereditos


def coletar(pasta: Path) -> list[dict]:
    """Varre pasta/traces e monta os exemplos SFT."""
    exemplos = []
    for arq in sorted(pasta.glob("*/traces/trace_*.json")):
        task = arq.stem.replace("trace_", "")
        trace = json.loads(arq.read_text())
        msgs = trace_para_messages(trace)
        if not msgs:
            continue
        exemplos.append({
            "meta": {"task": task, "pasta": str(pasta)},
            "messages": msgs,
        })
    return exemplos


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pastas", nargs="*", help="pastas de avaliacao (com */traces/)")
    ap.add_argument("--todas", action="store_true", help="varre artefatos/avaliacao e artefatos/gate")
    ap.add_argument("--incluir-falhas", action="store_true")
    ap.add_argument("--saida", default=str(ARTEFATOS / "lora" / "sft_trajetorias.jsonl"))
    args = ap.parse_args()

    pastas = [Path(p) for p in args.pastas]
    if args.todas:
        base = ARTEFATOS
        pastas += [d for d in (base / "avaliacao").glob("*") if d.is_dir()]
        for g in (base / "gate").glob("*/"):
            pastas += [d for d in g.glob("*") if d.is_dir()]

    if not pastas:
        sys.exit("informe pastas ou --todas")

    exemplos = []
    for pasta in pastas:
        if not pasta.exists():
            continue
        vereditos = carregar_vereditos(pasta)
        for ex in coletar(pasta):
            task = ex["meta"]["task"]
            resolvido = vereditos.get(task)
            if resolvido is None and not args.incluir_falhas:
                continue  # sem veredito: nao arrisca ensinar trajetoria ruim
            if resolvido is False and not args.incluir_falhas:
                continue
            ex["meta"]["resolved"] = resolvido
            exemplos.append(ex)

    saida = Path(args.saida)
    saida.parent.mkdir(parents=True, exist_ok=True)
    with saida.open("w") as f:
        for e in exemplos:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    print(f"ok: {len(exemplos)} trajetorias -> {saida}")
    for e in exemplos:
        passos = sum(1 for m in e["messages"] if m["role"] == "assistant")
        print(f"  {e['meta']['task']}: {passos} turnos do agente")


if __name__ == "__main__":
    main()
