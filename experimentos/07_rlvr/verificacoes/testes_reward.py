"""Testes da escada de reward (experimento 07) — roda por caminho explicito:
  ./.venv/bin/python -m pytest experimentos/07_rlvr/verificacoes/testes_reward.py -v
"""
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from reward import REWARD_FORMATO, reward_de_veredito  # noqa: E402


def test_escada_formato():
    # patch nao-vazio que nao aplicou: com formato -> 0.1; sem -> None
    v = {"resolved": False, "erro": "patch do agente nao aplicou (can't find file to patch)"}
    assert reward_de_veredito(v, patch_bytes=579, recompensa_formato=True) == REWARD_FORMATO
    assert reward_de_veredito(v, patch_bytes=579) is None


def test_erro_infra_nao_ganha_formato():
    # erro de infra (instalacao) mesmo com formato segue None (nao ensina)
    v = {"resolved": False, "erro": "instalacao do repo falhou: pip quebrou"}
    assert reward_de_veredito(v, patch_bytes=579, recompensa_formato=True) is None


def test_resolvido_e_vazio():
    v = {"resolved": True, "erro": None, "fail_to_pass": ["t1"], "regressoes": []}
    assert reward_de_veredito(v, patch_bytes=100, recompensa_formato=True) == 1.0
    assert reward_de_veredito({"resolved": False, "erro": None}, patch_bytes=0) == 0.0


def test_aplicou_mas_nao_resolveu():
    # schema real do juiz: f2p = testes que PASSARAM agora; ainda_falhando = os que continuam
    v = {"resolved": False, "erro": None, "fail_to_pass": [],
         "ainda_falhando": ["t1", "t2"], "regressoes": []}
    # 0.3 * (0/2) = 0.0 (piso) — aplicou sem acertar nada equivale a formato
    assert reward_de_veredito(v, patch_bytes=100, recompensa_formato=True) == 0.0
    v2 = {"resolved": False, "erro": None, "fail_to_pass": ["t1"],
          "ainda_falhando": ["t2"], "regressoes": []}
    # 0.3 * (1/2) = 0.15 — parcial entre formato e resolvido
    assert reward_de_veredito(v2, patch_bytes=100, recompensa_formato=True) == 0.15
