"""Testes do conversor SEARCH/REPLACE (fase 3) — sempre por caminho explicito:
./.venv/bin/python -m pytest experimentos/08_bestof_api/verificacoes/testes_prompts_sr.py -v
"""
import sys
from pathlib import Path

PROPRIO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROPRIO / "src"))
import prompts_sr as psr

ARQ = "def soma(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n"


def test_parsear_blocos_multi_arquivo():
    resposta = (
        "src/a.py\n"
        "<<<<<<< SEARCH\n"
        "return a + b\n"
        "=======\n"
        "return (a + b)\n"
        ">>>>>>> REPLACE\n"
        "src/b.py\n"
        "<<<<<<< SEARCH\n"
        "x = 1\n"
        "=======\n"
        "x = 2\n"
        ">>>>>>> REPLACE\n"
    )
    blocos = psr.parsear_blocos(resposta)
    assert [(b["caminho"], b["search"], b["replace"]) for b in blocos] == [
        ("src/a.py", "return a + b\n", "return (a + b)\n"),
        ("src/b.py", "x = 1\n", "x = 2\n"),
    ]


def test_parsear_bloco_sem_caminho_herda_anterior():
    resposta = (
        "src/a.py\n"
        "<<<<<<< SEARCH\n"
        "return a + b\n"
        "=======\n"
        "return (a + b)\n"
        ">>>>>>> REPLACE\n"
        "<<<<<<< SEARCH\n"
        "return a - b\n"
        "=======\n"
        "return (a - b)\n"
        ">>>>>>> REPLACE\n"
    )
    blocos = psr.parsear_blocos(resposta)
    assert len(blocos) == 2 and blocos[1]["caminho"] == "src/a.py"


def test_parsear_lixo_vazio():
    assert psr.parsear_blocos("explicacao sem nenhum bloco") == []


def test_sr_para_diff_numeros_de_linha_corretos():
    resposta = (
        "src/calc.py\n"
        "<<<<<<< SEARCH\n"
        "    return a - b\n"
        "=======\n"
        "    return a - b  # corrigido\n"
        ">>>>>>> REPLACE\n"
    )
    arq = "l1\nl2\nl3\nl4\nl5\n    return a - b\nl7\nl8\n"  # linha 6
    diff = psr.sr_para_diff({"src/calc.py": arq}, resposta)
    assert diff.startswith("diff --git a/src/calc.py b/src/calc.py")
    assert "+++ b/src/calc.py" in diff
    assert "-    return a - b" in diff and "+    return a - b  # corrigido" in diff
    # contexto 3: hunk começa na linha 3, 6 linhas de cada lado
    assert "@@ -3,6 +3,6 @@" in diff


def test_sr_para_diff_busca_normalizada_quando_exato_falha():
    resposta = (
        "src/a.py\n"
        "<<<<<<< SEARCH\n"
        "return a + b   \n"          # com espaco sobrando no fim
        "=======\n"
        "return a + b  # ok\n"
        ">>>>>>> REPLACE\n"
    )
    diff = psr.sr_para_diff({"src/a.py": ARQ}, resposta)  # arquivo sem o espaco
    assert "+return a + b  # ok" in diff


def test_sr_para_diff_search_inexistente_descarta_bloco():
    resposta = (
        "src/a.py\n"
        "<<<<<<< SEARCH\n"
        "trecho que nao existe\n"
        "=======\n"
        "qualquer coisa\n"
        ">>>>>>> REPLACE\n"
    )
    assert psr.sr_para_diff({"src/a.py": ARQ}, resposta) == ""


def test_sr_para_diff_dois_blocos_no_mesmo_arquivo_acumulam():
    resposta = (
        "src/a.py\n"
        "<<<<<<< SEARCH\n"
        "    return a + b\n"
        "=======\n"
        "    return a + b  # A\n"
        ">>>>>>> REPLACE\n"
        "<<<<<<< SEARCH\n"
        "    return a - b\n"
        "=======\n"
        "    return a - b  # B\n"
        ">>>>>>> REPLACE\n"
    )
    diff = psr.sr_para_diff({"src/a.py": ARQ}, resposta)
    assert "+    return a + b  # A" in diff
    assert "+    return a - b  # B" in diff
    assert diff.count("diff --git") == 1          # 1 arquivo, hunks juntos


def test_sr_para_diff_dois_arquivos_geram_dois_diffs():
    resposta = (
        "src/a.py\n"
        "<<<<<<< SEARCH\n"
        "    return a + b\n"
        "=======\n"
        "    return a + b  # A\n"
        ">>>>>>> REPLACE\n"
        "src/b.py\n"
        "<<<<<<< SEARCH\n"
        "y = 1\n"
        "=======\n"
        "y = 2\n"
        ">>>>>>> REPLACE\n"
    )
    diff = psr.sr_para_diff({"src/a.py": ARQ, "src/b.py": "y = 1\n"}, resposta)
    assert diff.count("diff --git") == 2
    assert "b/src/b.py" in diff and "y = 2" in diff


def test_sr_para_diff_arquivo_desconhecido_ignora_bloco():
    resposta = (
        "src/fantasma.py\n"
        "<<<<<<< SEARCH\n"
        "x\n"
        "=======\n"
        "y\n"
        ">>>>>>> REPLACE\n"
    )
    assert psr.sr_para_diff({"src/a.py": ARQ}, resposta) == ""


def test_sr_para_diff_normaliza_prefixo_ponto_barra():
    """O snapshot guarda './src/x.py'; o modelo escreve 'src/x.py' — mesma coisa."""
    resposta = (
        "src/a.py\n"
        "<<<<<<< SEARCH\n"
        "    return a + b\n"
        "=======\n"
        "    return a + b  # A\n"
        ">>>>>>> REPLACE\n"
    )
    diff = psr.sr_para_diff({"./src/a.py": ARQ}, resposta)  # chave COM ./ no snapshot
    assert "diff --git a/src/a.py b/src/a.py" in diff
    assert "+    return a + b  # A" in diff
