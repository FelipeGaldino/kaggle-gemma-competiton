"""Testes do servidor MCP (experimento 08) — sempre por caminho explicito:
./.venv/bin/python -m pytest experimentos/08_bestof_api/verificacoes/testes_servidor_mcp.py -v
"""
import json
import sys
from pathlib import Path

PROPRIO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROPRIO / "src"))
import servidor_mcp as srv   # sys.path src/ resolvido no proprio modulo


def test_listar_tarefas_json(monkeypatch):
    monkeypatch.setattr(srv.core, "tarefas_julgaveis", lambda pasta=None: [{"instance_id": "a_1"}, {"instance_id": "b_2"}])
    saida = json.loads(srv.listar_tarefas())
    assert saida == {"tarefas": ["a_1", "b_2"]}


def test_melhor_patch_task_inexistente_erro_amigavel(monkeypatch):
    monkeypatch.setattr(srv.core, "tarefas_julgaveis", lambda pasta=None: [])
    saida = json.loads(srv.melhor_patch("fantasma_1", n=2))
    assert "erro" in saida and "fantasma_1" in saida["erro"]


def test_julgar_patch_tool_devolve_veredito(monkeypatch):
    tarefa = {"instance_id": "a_1", "test_patch": "t", "problem_statement": "p"}
    monkeypatch.setattr(srv.core, "tarefas_julgaveis", lambda pasta=None: [tarefa])
    monkeypatch.setattr(srv.core, "julgar_patch", lambda t, p, cache: {"reward": 1.0, "veredito": {"resolved_robusto": True}})
    saida = json.loads(srv.julgar_patch("a_1", "diff --git a/f.py"))
    assert saida["reward"] == 1.0 and saida["veredito"]["resolved_robusto"] is True
