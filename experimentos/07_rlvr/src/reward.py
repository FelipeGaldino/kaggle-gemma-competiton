#!/usr/bin/env python3
"""Reward do RLVR: traduz o veredito do juiz em recompensa de treino.

Recompensa (documentada em docs/DECISOES.md):
  patch vazio                 -> 0.0
  resolvido (f2p + sem reg.)  -> 1.0
  nao resolvido               -> 0.3 * (f2p_passadas / total_f2p) - 0.2 * min(regressoes, 2), piso 0
  erro de verificacao         -> None (a amostra e descartada do treino, nao ensina nada)

Dois modos:
  1. Funcao live (importada pelo GRPOTrainer durante o treino):
       reward_de_veredito(dict_veredito) -> float | None
       veredito_de_patch(snapshot_tgz, test_patch, patch_text) -> dict (roda o juiz)
  2. CLI retroativa (valida runs do gate sem rodar agentes):
       ./..venv/bin/python src/reward.py --gate-run experimentos/comum/artefatos/gate/<pasta>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "experimentos" / "comum" / "src"))
sys.path.insert(0, str(RAIZ / "experimentos" / "comum" / "avaliacao"))

REWARD_RESOLVIDO = 1.0
FATOR_PARCIAL = 0.3
PENALIDADE_REGRESSAO = 0.2
MAX_REGRESSOES_CONTABILIZADAS = 2
REWARD_FORMATO = 0.1  # diff estruturado que nao aplicou (caminhos/contexto errados)


def reward_de_veredito(veredito: dict, patch_bytes: int | None = None,
                       recompensa_formato: bool = False) -> float | None:
    """Converte um veredito em recompensa. Aceita DOIS schemas:
    - veredito live do verificar_patch: resolved, erro, fail_to_pass (passadas),
      ainda_falhando, regressoes, patch_bytes
    - entrada retroativa de resultado.json do gate: resolved_robusto,
      erro_verificacao, fail_to_pass (passadas), regressoes, patch_bytes

    Escada do treino live (recompensa_formato=True): patch vazio 0.0 <
    nao-aplicou 0.1 < aplicou-nao-resolveu 0.3*f2p < resolvido 1.0 — sem o
    degrau de formato, todo patch alucinado vale 0.0 igual ao vazio e o GRPO
    nao tem variancia nenhuma para aprender (smoke L4 26/11: 36 amostras
    todas 0.0). Retroativo (gate) mantem a semantica antiga.
    """
    erro = veredito.get("erro") or veredito.get("erro_verificacao")
    if erro:
        if (recompensa_formato and patch_bytes
                and str(erro).startswith("patch do agente nao aplicou")):
            return REWARD_FORMATO
        return None
    # o juiz robusto manda: resolved_robusto (verificar_patch) antes do "resolved"
    # interno do ADK, que pode ser False mesmo com patch correto (memoria 24/11)
    resolved = veredito.get("resolved_robusto")
    if resolved is None:
        resolved = veredito.get("resolved")
    if patch_bytes is None:
        patch_bytes = veredito.get("patch_bytes") or 0
    if patch_bytes <= 0:
        return 0.0
    f2p = veredito.get("fail_to_pass") or []
    f2p_falhando = veredito.get("ainda_falhando") or []
    if resolved:
        return REWARD_RESOLVIDO
    total = max(len(f2p) + len(f2p_falhando), len(f2p), 1)
    regressoes = min(len(veredito.get("regressoes") or []), MAX_REGRESSOES_CONTABILIZADAS)
    parcial = FATOR_PARCIAL * (len(f2p) / total) - PENALIDADE_REGRESSAO * regressoes
    return max(0.0, round(parcial, 4))


def veredito_de_patch(snapshot_tgz: Path, test_patch: str, patch_text: str) -> dict:
    """Roda o juiz robusto (verificar_patch) e devolve o dict do veredito."""
    from verificar_patch import verificar
    return verificar(snapshot_tgz, test_patch, patch_text)


def reward_de_run_gate(pasta_run: Path, variante: str | None = None) -> dict:
    """Recompensa retroativa a partir de resultado.json de um run do gate."""
    resultado = json.loads((pasta_run / "resultado.json").read_text())
    variantes = [variante] if variante else list(resultado.get("agregados", {}))
    saida: dict = {}
    for var in variantes:
        por_tarefa = resultado["por_tarefa"].get(var, [])
        soma, amostras, descartadas = 0.0, 0, 0
        por_tarefa_reward = []
        for t in por_tarefa:
            if t.get("erro_verificacao"):
                saida_var = None
                descartadas += 1
            else:
                saida_var = reward_de_veredito(t, patch_bytes=t.get("patch_bytes") or 0)
                if saida_var is None:
                    descartadas += 1
                else:
                    soma += saida_var
                    amostras += 1
            por_tarefa_reward.append({"task": t["task"], "reward": saida_var})
        saida[var] = {
            "reward_media": round(soma / amostras, 4) if amostras else None,
            "amostras": amostras,
            "descartadas": descartadas,
            "por_tarefa": por_tarefa_reward,
        }
    return saida


def main() -> None:
    args = sys.argv[1:]
    if "--gate-run" in args:
        pasta = Path(args[args.index("--gate-run") + 1])
        variante = None
        if "--variante" in args:
            variante = args[args.index("--variante") + 1]
        saida = reward_de_run_gate(pasta, variante)
        print(json.dumps(saida, indent=1, ensure_ascii=False))
        return
    print(__doc__)


if __name__ == "__main__":
    main()
