"""Testes de contexto (fase 2) — sempre por caminho explicito:
./.venv/bin/python -m pytest experimentos/08_bestof_api/verificacoes/testes_contexto.py -v
"""
import io
import sys
import tarfile
from pathlib import Path

PROPRIO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROPRIO / "src"))
import contexto as ctx


def _tgz(tmp_path):
    """Snapshot falso: repo minusculo com .py pequeno, grande (>40000), teste e .git."""
    snap = tmp_path / "snap.tgz"
    arqs = {
        "./src/a.py": "def x():\n    return 1\n",
        "./src/grande.py": "# grande\n" + ("x = 1\n" * 8000),  # >40000 chars
        "./tests/test_a.py": "def test_x():\n    assert x()\n",
        "./.git/config.py": "secreto = 1\n",
    }
    with tarfile.open(snap, "w:gz") as t:
        for cam, conteudo in arqs.items():
            dados = conteudo.encode()
            info = tarfile.TarInfo(cam)
            info.size = len(dados)
            t.addfile(info, io.BytesIO(dados))
    return snap, arqs


def test_listar_py_sem_git(tmp_path):
    snap, _ = _tgz(tmp_path)
    caminhos = ctx.listar_py(snap)
    assert "./src/a.py" in caminhos
    assert "./tests/test_a.py" in caminhos
    assert "./src/grande.py" in caminhos
    assert all(".git" not in c for c in caminhos)


def test_extrair_arquivos(tmp_path):
    snap, arqs = _tgz(tmp_path)
    conteudos = ctx.extrair_arquivos(snap, ["./src/a.py", "./nao_existe.py"])
    assert set(conteudos) == {"./src/a.py"}
    assert conteudos["./src/a.py"] == arqs["./src/a.py"]


def test_escolher_prioriza_citados(tmp_path):
    snap, _ = _tgz(tmp_path)
    caminhos = ctx.listar_py(snap)
    escolha = ctx.escolher_arquivos(
        problem="Rewrite grande.py to fix the bug",
        test_patch="",
        caminhos=caminhos,
        snapshot=snap,
    )
    assert "./src/grande.py" in escolha          # citado por nome: pode, mesmo grande
    assert all(".git" not in c for c in escolha)


def test_escolher_respeita_orcamento(tmp_path):
    snap, _ = _tgz(tmp_path)
    caminhos = ctx.listar_py(snap)
    escolha = ctx.escolher_arquivos(
        problem="bug in a.py, function x is wrong",
        test_patch="--- a/tests/test_a.py\n+++ b/tests/test_a.py\n",
        caminhos=caminhos,
        snapshot=snap,
        orcamento=25,
    )
    total = sum(len(ctx.extrair_arquivos(snap, escolha).get(c, "")) for c in escolha)
    assert total <= 25
    assert escolha == ["./src/a.py"]             # a.py (citado, 22 chars) cabe; test_a.py estouraria


def test_escolher_tem_fallback_quando_nada_citado(tmp_path):
    snap, _ = _tgz(tmp_path)
    caminhos = ctx.listar_py(snap)
    escolha = ctx.escolher_arquivos(
        problem="something is broken somewhere",
        test_patch="",
        caminhos=caminhos,
        snapshot=snap,
    )
    assert escolha                               # nunca vazio: cai p/ arquivos de src/


def test_montar_contexto_formato(tmp_path):
    texto = ctx.montar_contexto({"./src/a.py": "def x():\n    return 1\n"})
    assert "### ./src/a.py" in texto
    assert "return 1" in texto
    assert texto.count("```") == 2


def test_escolher_por_conteudo_ranqueia_pelo_corpo(tmp_path):
    snap, arqs = _tgz(tmp_path)
    # o bug fala de "soma" e "parcela" — so o conteudo de a.py menciona
    snap2 = tmp_path / "snap2.tgz"
    arqs2 = {
        "./src/a.py": "def soma(parcela):\n    return parcela + 1\n",
        "./src/outra.py": "def nada():\n    return 0\n",
        "./tests/test_a.py": "def test_x():\n    assert x()\n",
    }
    with tarfile.open(snap2, "w:gz") as t:
        for cam, conteudo in arqs2.items():
            dados = conteudo.encode()
            info = tarfile.TarInfo(cam)
            info.size = len(dados)
            t.addfile(info, io.BytesIO(dados))
    escolha = ctx.escolher_por_conteudo(
        problem="Fix the soma function: parcela is ignored",
        caminhos=ctx.listar_py(snap2),
        snapshot=snap2,
    )
    assert escolha[0] == "./src/a.py"


def test_escolher_por_conteudo_respeita_orcamento_e_grandes(tmp_path):
    snap, arqs = _tgz(tmp_path)
    caminhos = ctx.listar_py(snap)
    escolha = ctx.escolher_por_conteudo(
        problem="x = 1 assignment is wrong",
        caminhos=caminhos,
        snapshot=snap,
        orcamento=30,
    )
    total = sum(len(ctx.extrair_arquivos(snap, [c]).get(c, "")) for c in escolha)
    assert total <= 30
    assert "./src/grande.py" not in escolha      # >40000 chars: fora sem citacao


def test_escolher_por_conteudo_descarta_tokens_genericos_e_capped(tmp_path):
    """Token presente em TODO arquivo (ex.: nome do repo) nao pode ranquear nada;
    maximo de 8 arquivos mesmo com orcamento sobrando."""
    snap3 = tmp_path / "snap3.tgz"
    # 10 arquivos: todos contêm "projeto"; so o a.py contém "alvo"
    arqs3 = {f"./src/modulo{i}.py": "projeto\n" + ("x = 1\n" * 5) for i in range(9)}
    arqs3["./src/alvo.py"] = "projeto\nalvo = calcular()\n"
    with tarfile.open(snap3, "w:gz") as t:
        for cam, conteudo in arqs3.items():
            dados = conteudo.encode()
            info = tarfile.TarInfo(cam)
            info.size = len(dados)
            t.addfile(info, io.BytesIO(dados))
    escolha = ctx.escolher_por_conteudo(
        problem="the alvo calculation is broken",
        caminhos=ctx.listar_py(snap3),
        snapshot=snap3,
        orcamento=999999,
    )
    assert escolha[0] == "./src/alvo.py"         # o unico com o termo especifico
    assert len(escolha) <= 8                     # cap de arquivos
