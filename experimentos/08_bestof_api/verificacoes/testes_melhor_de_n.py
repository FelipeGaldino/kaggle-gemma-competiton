"""Testes do nucleo melhor_de_n (experimento 08) — sempre por caminho explicito:
./.venv/bin/python -m pytest experimentos/08_bestof_api/verificacoes/testes_melhor_de_n.py -v
"""
import json
import os
import sys
from pathlib import Path

import pytest

PROPRIO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROPRIO / "src"))
import melhor_de_n as mdn


def test_carregar_env_le_e_nao_sobrescreve(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# comentario\nglm=yyy\nZZZ=1\n\n")
    monkeypatch.setenv("glm", "xxx")
    lido = mdn.carregar_env(env)
    assert lido == {"glm": "yyy", "ZZZ": "1"}
    assert os.environ["glm"] == "xxx"


def test_chave_api_encontra_glm(monkeypatch):
    monkeypatch.setenv("glm", "k1")
    monkeypatch.delenv("GLM_API_KEY", raising=False)
    monkeypatch.delenv("ZAI_API_KEY", raising=False)
    assert mdn.chave_api() == "k1"


def test_chave_api_ausente_interrompe_com_mensagem_clara(monkeypatch):
    for v in ("glm", "GLM_API_KEY", "ZAI_API_KEY"):
        monkeypatch.delenv(v, raising=False)
    with pytest.raises(SystemExit, match="glm"):
        mdn.chave_api()


def test_tarefas_julgaveis_filtra(tmp_path):
    (tmp_path / "tasks.jsonl").write_text(
        json.dumps({"instance_id": "a_1", "problem_statement": "x"}) + "\n"
        + json.dumps({"instance_id": "b_2", "problem_statement": "y"}) + "\n"
    )
    (tmp_path / "snapshots").mkdir()
    (tmp_path / "snapshots" / "a_1.tgz").write_bytes(b"")
    tarefas = mdn.tarefas_julgaveis(tmp_path)
    assert [t["instance_id"] for t in tarefas] == ["a_1"]
    assert tarefas[0]["tem_snapshot"] is True


class _Resp:
    def __init__(self, status, corpo):
        self.status_code = status
        self.text = corpo

    def json(self):
        return json.loads(self.text)


def test_chamar_modelo_erro_http_claro(monkeypatch):
    def fake_post(*a, **k):
        return _Resp(401, "bad key")

    monkeypatch.setattr(mdn.requests, "post", fake_post)
    with pytest.raises(mdn.ErroAPI, match="401"):
        mdn.chamar_modelo([{"role": "user", "content": "oi"}], chave="k")


def test_chamar_modelo_extrai_conteudo(monkeypatch):
    corpo = json.dumps({"choices": [{"message": {"content": "diff --git a/x"}}]})
    capturado = {}

    def fake_post(url, **k):
        capturado["url"] = url
        capturado["json"] = k.get("json")
        return _Resp(200, corpo)

    monkeypatch.setattr(mdn.requests, "post", fake_post)
    saida = mdn.chamar_modelo([{"role": "user", "content": "oi"}], chave="k", modelo="m1", base_url="http://x/v4")
    assert saida == "diff --git a/x"
    assert capturado["url"] == "http://x/v4/chat/completions"
    assert capturado["json"]["model"] == "m1"
