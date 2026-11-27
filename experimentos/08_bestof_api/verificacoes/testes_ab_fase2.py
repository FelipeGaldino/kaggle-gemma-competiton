"""Testes do runner do A/B (fase 2) — sempre por caminho explicito:
./.venv/bin/python -m pytest experimentos/08_bestof_api/verificacoes/testes_ab_fase2.py -v
"""
import json
import sys
from pathlib import Path

PROPRIO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROPRIO / "src"))
import ab_fase2 as ab
import melhor_de_n as mdn

PATCH_BOM = "diff --git a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-old\n+new"
PATCH_OUTRO = "diff --git a/g.py\n+++ b/g.py\n@@ -1 +1 @@\n-a\n+b"
TAREFA = {"instance_id": "x_1", "problem_statement": "bug", "test_patch": "diff --git a/t.py"}


def test_candidatos_de_dedup_e_ordem():
    textos = [PATCH_BOM + "\n```", PATCH_BOM, "conversa sem diff", PATCH_OUTRO]
    assert ab.candidatos_de(textos) == [PATCH_BOM, PATCH_OUTRO]


def test_raiz_do_modulo_aponta_para_o_repo():
    """Armadilha 2x cometida: parents[2] = experimentos/, raiz correta = parents[3]."""
    assert (ab.RAIZ / "data-tests" / "tasks.jsonl").exists()
    assert (ab.RAIZ / "data-tests" / "snapshots").is_dir()


def test_tarefas_diversas_tem_repos_distintos(monkeypatch):
    tarefas = [
        {"instance_id": "a_1", "repo": "x/y"},
        {"instance_id": "a_2", "repo": "x/y"},
        {"instance_id": "b_1", "repo": "z/w"},
        {"instance_id": "c_1", "repo": "v/u"},
    ]
    monkeypatch.setattr(mdn, "tarefas_julgaveis", lambda pasta=None: tarefas)
    escolhidas = ab.tarefas_diversas(3)
    repos = [t["repo"] for t in escolhidas]
    assert len(escolhidas) == 3 and len(set(repos)) == 3


def _julgador_falso(rewards, chamadas):
    def julgar(tarefa, patch):
        chamadas.append(patch)
        r = rewards.get(patch, 0.0)
        return {"reward": r, "veredito": {"resolved_robusto": r == 1.0}}
    return julgar


def test_rodar_variante_a_padrao(monkeypatch):
    chamadas = []

    def gerar(mensagens):
        return PATCH_BOM, {"prompt_tokens": 100, "completion_tokens": 200}

    linha = ab.rodar_variante(
        TAREFA, "A", gerar=gerar, julgar_fn=_julgador_falso({PATCH_BOM: 1.0}, chamadas),
        reranquear_fn=None, preco=(0.15, 0.50),
    )
    assert linha["task_id"] == "x_1" and linha["variante"] == "A"
    assert linha["resolved"] is True and linha["reward_campeao"] == 1.0
    assert linha["chamadas_api"] == 1 and linha["julgamentos"] == 1
    assert linha["tokens_in"] == 100 and linha["tokens_out"] == 200
    assert linha["custo_usd"] == round((100 * 0.15 + 200 * 0.50) / 1e6, 6)


def test_rodar_variante_c_rerank_julga_so_um(monkeypatch):
    chamadas = []
    textos = [PATCH_OUTRO, PATCH_BOM, PATCH_OUTRO]

    def gerar(mensagens):
        return textos.pop(0), {"prompt_tokens": 10, "completion_tokens": 10}

    picks = []
    def reranquear_fn(problem, candidatos, contexto):
        picks.append(list(candidatos))
        return 1  # elege PATCH_BOM

    linha = ab.rodar_variante(
        TAREFA, "C", gerar=gerar, julgar_fn=_julgador_falso({PATCH_BOM: 1.0}, chamadas),
        reranquear_fn=reranquear_fn, preco=(0.15, 0.50),
    )
    assert picks and picks[0] == [PATCH_OUTRO, PATCH_BOM]   # dedup: 2 unicos pro re-rank
    assert chamadas == [PATCH_BOM]                          # juiz so viu o eleito
    assert linha["resolved"] is True and linha["julgamentos"] == 1
    assert linha["campeao_patch"] == PATCH_BOM
    assert linha["chamadas_api"] == 3


def test_rodar_variante_b_usa_melhor_de_n(monkeypatch):
    chamadas = []
    fila = [PATCH_BOM, PATCH_OUTRO, PATCH_BOM]  # 3 chamadas (n=3), dedup -> 2 unicos

    def gerar(mensagens):
        return fila.pop(0), {"prompt_tokens": 5, "completion_tokens": 5}

    linha = ab.rodar_variante(
        TAREFA, "B", gerar=gerar, julgar_fn=_julgador_falso({PATCH_BOM: 1.0, PATCH_OUTRO: 0.1}, chamadas),
        reranquear_fn=None, preco=(0.15, 0.50),
    )
    assert len(chamadas) == 2                                # juiz nos 2 unicos
    assert linha["campeao_patch"] == PATCH_BOM
    assert linha["reward_campeao"] == 1.0 and linha["resolved"] is True
    assert linha["estilo"] == "diff"                         # default


def test_rodar_variante_estilo_sr_registrado():
    linha = ab.rodar_variante(
        TAREFA, "B", gerar=lambda m: (PATCH_BOM, {}), julgar_fn=_julgador_falso({PATCH_BOM: 1.0}, []),
        preco=(0.15, 0.50), estilo="sr",
    )
    assert linha["estilo"] == "sr"


def test_rodar_variante_usa_mensagens_fn_injetada():
    sentinela = [{"role": "user", "content": "SR-STYLE"}]
    recebidas = []

    def mensagens_fn(problem, contexto_txt):
        return sentinela

    def gerar(mensagens):
        recebidas.append(mensagens)
        return PATCH_BOM, {}

    ab.rodar_variante(
        TAREFA, "A", gerar=gerar, julgar_fn=_julgador_falso({PATCH_BOM: 1.0}, []),
        mensagens_fn=mensagens_fn,
    )
    assert recebidas == [sentinela]                          # A usou as mensagens do injetor, nao as de diff
