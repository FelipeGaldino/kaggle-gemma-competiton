#!/usr/bin/env python3
"""Reavalia os vereditos de um run do gate SEM rodar os agentes de novo.

Util quando o juiz falhou por bug de ambiente (ex.: o NameError de TESTES do
24/11): os patches ja estao em <run>/<variante>/<tarefa>/patches/, e o que
faltou foi o veredito. Roda resumo_tarefa (juiz verificar_patch) para cada
tarefa e REESCREVE relatorio.md e resultado.json na pasta do run.

Uso:
  ./.venv/bin/python data-tests/reavaliar.py                       # run mais recente
  ./.venv/bin/python data-tests/reavaliar.py experimentos/comum/artefatos/gate/20261124_153226
"""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "experimentos" / "comum" / "avaliacao"))
sys.path.insert(0, str(RAIZ / "experimentos" / "comum" / "src"))
sys.path.insert(0, str(RAIZ))

from avaliar_local import resumo_tarefa  # noqa: E402


def pontuar(resumos: list[dict]) -> dict:
    return {
        "resolvidas": sum(1 for r in resumos if r.get("resolved_robusto")),
        "total": len(resumos),
        "vazios": sum(1 for r in resumos if not (r.get("patch_bytes") or 0)),
        "erros_verificacao": sum(1 for r in resumos if r.get("erro_verificacao")),
        "regressoes": sum(len(r.get("regressoes") or []) for r in resumos),
    }


def main() -> None:
    pasta = Path(sys.argv[1]) if len(sys.argv) > 1 else \
        max(RAIZ.glob("experimentos/comum/artefatos/gate/2*"), key=lambda p: p.name)
    variantes = [d for d in pasta.iterdir() if d.is_dir() and (d / "patches").exists() or any(d.glob("*/patches"))]
    variantes = [d for d in pasta.iterdir() if d.is_dir() and any(x.is_dir() for x in d.iterdir())]
    print(f"run: {pasta} | variantes: {[v.name for v in variantes]}")

    resultado = {"agregados": {}, "por_tarefa": {}}
    for var in variantes:
        tarefas = sorted(d.name for d in var.iterdir() if d.is_dir())
        resumos = []
        for i, tarefa in enumerate(tarefas, 1):
            r = resumo_tarefa(tarefa, resultados_dir=var)
            resumos.append(r)
            marca = "✓" if r.get("resolved_robusto") else ("ERRO" if r.get("erro_verificacao") else "✗")
            print(f"  [{i:2d}/{len(tarefas)}] {tarefa}: {marca} "
                  f"(f2p={len(r.get('fail_to_pass') or [])}, "
                  f"regressoes={len(r.get('regressoes') or [])})", flush=True)
            time.sleep(0.2)
        resultado["agregados"][var.name] = pontuar(resumos)
        resultado["por_tarefa"][var.name] = resumos

    (pasta / "resultado.json").write_text(json.dumps(resultado, indent=1, ensure_ascii=False))

    linhas = [f"# Run reavaliado em {datetime.now():%d/%m %H:%M} (juiz verificar_patch)"]
    for var, agg in resultado["agregados"].items():
        linhas.append(f"\n## {var}: {agg['resolvidas']}/{agg['total']} resolvidas "
                      f"| vazios: {agg['vazios']} | regressoes: {agg['regressoes']} "
                      f"| erros de verificacao: {agg['erros_verificacao']}")
        linhas.append("\n| tarefa | veredito | f2p ok | regressoes | patch (B) |")
        linhas.append("|---|---|---|---|---|")
        for r in resultado["por_tarefa"][var]:
            marca = "✓" if r.get("resolved_robusto") else ("ERRO" if r.get("erro_verificacao") else "✗")
            f2p = len(r.get("fail_to_pass") or [])
            linhas.append(f"| {r['task']} | {marca} | {f2p} | "
                          f"{len(r.get('regressoes') or [])} | {r.get('patch_bytes') or 0} |")
    (pasta / "relatorio.md").write_text("\n".join(linhas) + "\n")
    print(f"\nPLACAR: {json.dumps(resultado['agregados'], ensure_ascii=False)}")
    print(f"relatorio: {pasta / 'relatorio.md'}")


if __name__ == "__main__":
    main()
