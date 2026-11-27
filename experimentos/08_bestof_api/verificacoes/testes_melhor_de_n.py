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


def test_chamar_modelo_desliga_pensamento_no_zai(monkeypatch):
    guardado = {}
    def espião(url, **k):
        guardado["json"] = k.get("json")
        return _Resp(200, json.dumps({"choices": [{"message": {"content": "ok"}}]}))

    monkeypatch.setattr(mdn.requests, "post", espião)
    mdn.chamar_modelo([{"role": "user", "content": "oi"}], chave="k")  # base_url padrao = z.ai
    assert guardado["json"]["thinking"] == {"type": "disabled"}


def test_chamar_modelo_omite_pensamento_fora_do_zai(monkeypatch):
    guardado = {}
    def espião(url, **k):
        guardado["json"] = k.get("json")
        return _Resp(200, json.dumps({"choices": [{"message": {"content": "ok"}}]}))

    monkeypatch.setattr(mdn.requests, "post", espião)
    mdn.chamar_modelo([{"role": "user", "content": "oi"}], chave="k", base_url="http://x/v1")
    assert "thinking" not in guardado["json"]


def test_chamar_modelo_pensamento_ativado_quando_pedido(monkeypatch):
    guardado = {}
    def espião(url, **k):
        guardado["json"] = k.get("json")
        return _Resp(200, json.dumps({"choices": [{"message": {"content": "ok"}}]}))

    monkeypatch.setattr(mdn.requests, "post", espião)
    mdn.chamar_modelo([{"role": "user", "content": "oi"}], chave="k", pensando=True)
    assert guardado["json"]["thinking"] == {"type": "enabled"}


def test_chamar_modelo_falha_de_rede_vira_erro_api(monkeypatch):
    def rede_cai(*a, **k):
        raise mdn.requests.exceptions.ConnectionError("conexao recusada")

    monkeypatch.setattr(mdn.requests, "post", rede_cai)
    with pytest.raises(mdn.ErroAPI, match="conexao recusada"):
        mdn.chamar_modelo([{"role": "user", "content": "oi"}], chave="k")


def test_chamar_modelo_json_malformado_vira_erro_api(monkeypatch):
    monkeypatch.setattr(mdn.requests, "post", lambda *a, **k: _Resp(200, "<html>gateway</html>"))
    with pytest.raises(mdn.ErroAPI):
        mdn.chamar_modelo([{"role": "user", "content": "oi"}], chave="k")


def test_chamar_modelo_com_uso_devolve_usage(monkeypatch):
    corpo = json.dumps({
        "choices": [{"message": {"content": "diff --git a/x"}}],
        "usage": {"prompt_tokens": 200, "completion_tokens": 500},
    })

    def fake_post(url, **k):
        return _Resp(200, corpo)

    monkeypatch.setattr(mdn.requests, "post", fake_post)
    texto, uso = mdn.chamar_modelo_com_uso([{"role": "user", "content": "oi"}], chave="k")
    assert texto == "diff --git a/x"
    assert uso["prompt_tokens"] == 200 and uso["completion_tokens"] == 500


def test_custo_usd():
    uso = {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000}
    assert mdn.custo_usd(uso, (0.15, 0.50)) == 0.65
    assert mdn.custo_usd({}, (0.15, 0.50)) == 0.0
    assert mdn.custo_usd({"prompt_tokens": 200, "completion_tokens": 500}) == round(
        (200 * 0.15 + 500 * 0.50) / 1e6, 6
    )


TAREFA_RR = {"instance_id": "x_1", "problem_statement": "bug", "test_patch": "t"}


def test_reranquear_escolhe_indice(monkeypatch):
    corpo = json.dumps({"choices": [{"message": {"content": "2"}}]})
    monkeypatch.setattr(mdn.requests, "post", lambda *a, **k: _Resp(200, corpo))
    idx = mdn.reranquear("bug", [PATCH_RUIM, PATCH_BOM], "", chave="k")
    assert idx == 1


def test_reranquear_parse_ruim_cai_no_primeiro_nao_vazio(monkeypatch):
    corpo = json.dumps({"choices": [{"message": {"content": "acho que o 5!"}}]})
    monkeypatch.setattr(mdn.requests, "post", lambda *a, **k: _Resp(200, corpo))
    idx = mdn.reranquear("bug", [PATCH_RUIM, PATCH_BOM], "", chave="k")
    assert idx == 0


def test_reranquear_erro_api_cai_no_primeiro_nao_vazio(monkeypatch):
    monkeypatch.setattr(mdn.requests, "post", lambda *a, **k: (_ for _ in ()).throw(mdn.ErroAPI("HTTP 500")))
    idx = mdn.reranquear("bug", ["sem diff", PATCH_BOM], "", chave="k")
    assert idx == 1                              # 1o candidato NAO vazio


PATCH_BOM = "diff --git a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-old\n+new"     # sem \n final: extrair_patch faz strip
PATCH_RUIM = "diff --git a/g.py\n+++ b/g.py\n@@ -1 +1 @@\n-a\n+b"
TAREFA = {"instance_id": "x_1", "problem_statement": "bug", "test_patch": "diff --git a/t.py"}


def _julgador_falso(rewards, chamadas):
    def julgar(tarefa, patch):
        chamadas.append(patch)
        return {"reward": rewards[patch], "veredito": {"resolved_robusto": rewards[patch] == 1.0}}
    return julgar


def test_melhor_de_n_escolhe_campeao_e_dedup():
    fila = [PATCH_BOM, PATCH_BOM, "conversa sem diff", PATCH_RUIM]
    chamadas = []
    saida = mdn.melhor_de_n(
        TAREFA, n=4,
        gerar=lambda msgs: fila.pop(0),
        julgar_fn=_julgador_falso({PATCH_BOM: 1.0, PATCH_RUIM: 0.1}, chamadas),
        chave="k",
    )
    assert saida["n_pedidos"] == 4 and saida["n_unicos"] == 2
    assert len(chamadas) == 2                      # dedup: juiz 1x por patch unico
    assert saida["campeao"]["patch"] == PATCH_BOM and saida["campeao"]["reward"] == 1.0
    assert len(saida["candidatos"]) == 4


def test_melhor_de_n_erro_api_em_um_candidato_nao_derruba():
    respostas = [mdn.ErroAPI("HTTP 429: rate limit"), PATCH_BOM]
    chamadas = []
    def gerar(msgs):
        item = respostas.pop(0)
        if isinstance(item, mdn.ErroAPI):
            raise item
        return item
    saida = mdn.melhor_de_n(TAREFA, n=2, gerar=gerar,
                            julgar_fn=_julgador_falso({PATCH_BOM: 1.0}, chamadas), chave="k")
    assert saida["campeao"]["patch"] == PATCH_BOM
    assert any(c.get("erro_api") for c in saida["candidatos"])


def test_melhor_de_n_so_conversa_sem_diff():
    saida = mdn.melhor_de_n(TAREFA, n=2, gerar=lambda msgs: "explicacao sem diff",
                            julgar_fn=lambda t, p: {"reward": 0.0, "veredito": {"vazio": True}}, chave="k")
    assert saida["campeao"] is None
    assert all(c["reward"] == 0.0 for c in saida["candidatos"])


def test_melhor_de_n_corta_cercado_markdown_do_patch():
    texto = "Segue o patch:\n```diff\n" + PATCH_BOM + "\n```\n"
    chamadas = []
    saida = mdn.melhor_de_n(TAREFA, n=1, gerar=lambda msgs: texto,
                            julgar_fn=_julgador_falso({PATCH_BOM: 1.0}, chamadas), chave="k")
    assert chamadas == [PATCH_BOM]          # sem ``` no patch julgado
    assert saida["campeao"]["patch"] == PATCH_BOM


def test_salvar_rollouts_append(tmp_path):
    destino = tmp_path / "rollouts.jsonl"
    reg = {"task_id": "x_1", "modelo": "m", "patch": PATCH_BOM, "reward": 1.0,
           "resolved_robusto": True, "f2p_passadas": 2, "f2p_total": 2, "regressoes": 0,
           "erro": None, "erro_api": None}
    assert mdn.salvar_rollouts([reg, dict(reg, reward=0.0, patch=PATCH_RUIM)], destino) == 2
    assert mdn.salvar_rollouts([dict(reg, task_id="x_2")], destino) == 1
    linhas = [json.loads(l) for l in destino.read_text().strip().splitlines()]
    assert len(linhas) == 3 and linhas[-1]["task_id"] == "x_2"
