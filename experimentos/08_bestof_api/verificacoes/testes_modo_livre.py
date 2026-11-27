"""Testes do modo livre (uso em QUALQUER pasta de codigo) — sempre por caminho explicito:
./.venv/bin/python -m pytest experimentos/08_bestof_api/verificacoes/testes_modo_livre.py -v
"""
import json
import sys
from pathlib import Path

PROPRIO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROPRIO / "src"))
import modo_livre as ml

CENARIO = {
    "app.py": "def soma(a, b):\n    return a - b\n",  # o bug
    "util.py": "def ajuda():\n    return 0\n",
    "README.md": "documentacao",
}
COMANDO = 'python -c "from app import soma; assert soma(2, 3) == 5"'
SR_RESPOSTA = (
    "app.py\n"
    "<<<<<<< SEARCH\n"
    "    return a - b\n"
    "=======\n"
    "    return a + b\n"
    ">>>>>>> REPLACE\n"
)
DIFF_ESPERADO_TRECHO = "+    return a + b"


def _cenario(tmp_path):
    for cam, conteudo in CENARIO.items():
        p = tmp_path / cam
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(conteudo)
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config.py").write_text("x = 1\n")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "lixo.py").write_text("y = 2\n")
    return tmp_path


def test_listar_py_pasta_ignora_lixo(tmp_path):
    pasta = _cenario(tmp_path)
    arqs = ml.listar_py_pasta(pasta)
    assert "app.py" in arqs and "util.py" in arqs
    assert all(".git" not in a and ".venv" not in a for a in arqs)
    assert "README.md" not in arqs


def test_selecionar_por_conteudo_no_disco(tmp_path):
    pasta = _cenario(tmp_path)
    escolha = ml.selecionar_por_conteudo("fix the soma function, it returns wrong value", pasta)
    assert escolha[0] == "app.py"                # unico arquivo com "soma" no corpo


def test_verificar_com_teste_resolve(tmp_path):
    pasta = _cenario(tmp_path)
    diff = (
        "diff --git a/app.py b/app.py\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def soma(a, b):\n"
        "-    return a - b\n"
        "+    return a + b\n"
    )
    ver = ml.verificar_com_teste(pasta, diff, COMANDO)
    assert ver["baseline_falhou"] is True        # bug reproduz antes
    assert ver["depois_passou"] is True          # passa depois do patch
    assert ver["resolved"] is True


def test_verificar_sem_reproducao(tmp_path):
    pasta = _cenario(tmp_path)
    # comando que JA PASSA antes de qualquer patch (testa util.py, que esta ok)
    comando_util = 'python -c "from util import ajuda; assert ajuda() == 0"'
    diff_util = (
        "diff --git a/util.py b/util.py\n"
        "--- a/util.py\n"
        "+++ b/util.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def ajuda():\n"
        "-    return 0\n"
        "+    return 1\n"
    )
    ver = ml.verificar_com_teste(pasta, diff_util, comando_util)
    assert ver["baseline_falhou"] is False       # comando ja passa sem o patch
    assert ver["resolved"] is False
    assert ver["motivo"] == "sem_reproducao"


def test_corrigir_end_to_end_com_gerar_falso(tmp_path):
    pasta = _cenario(tmp_path)
    resultado = ml.corrigir(
        "fix the soma function", pasta=pasta, teste_comando=COMANDO,
        gerar=lambda msgs: (SR_RESPOSTA, {"prompt_tokens": 50, "completion_tokens": 30}),
        n=1, chave="k",
    )
    assert resultado["resolved"] is True
    assert DIFF_ESPERADO_TRECHO in resultado["diff"]
    assert resultado["custo_usd"] > 0
    assert resultado["status"] == "verificado"


def test_corrigir_sem_teste_nao_verificado(tmp_path):
    pasta = _cenario(tmp_path)
    resultado = ml.corrigir(
        "fix the soma function", pasta=pasta, teste_comando="",
        gerar=lambda msgs: (SR_RESPOSTA, {}), n=1, chave="k",
    )
    assert resultado["status"] == "nao_verificado"
    assert "diff" in resultado and resultado["diff"]
    assert resultado["resolved"] is None         # ninguem provou nada
