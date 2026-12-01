#!/usr/bin/env python3
"""Verificações da esteira — SEM chamada de API paga e SEM modelo.

Cobre o que já quebrou de verdade nas rodadas anteriores: o import que caía
no `.venv`, o patch perdido quando o loop morre, a classificação das chamadas
(que dizia que o v8 "nunca editava"), a separação desfecho × causa × flags,
o proxy com porta livre e o disjuntor de crédito.

Rodar (o arquivo segue o padrão `teste_*.py` do repo — script direto):
  ./.venv/bin/python experimentos/10_esteira_harness/verificacoes/teste_esteira.py
"""

from __future__ import annotations

import json
import sys
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

AQUI = Path(__file__).resolve().parent
SRC = AQUI.parent / "src"
sys.path.insert(0, str(SRC))

import api as api_esteira  # noqa: E402
import diagnostico as dg  # noqa: E402
import evolucao as ev  # noqa: E402
import ambientes  # noqa: E402
from sandbox_fiel import RAIZ, SandboxFiel, escrever_shim_import, escrever_shim_overlay  # noqa: E402

TEM_SNAPSHOT = (RAIZ / "data-tests" / "snapshots" / "requests_6592.tgz").exists()
TRACE_REAL = (RAIZ / "experimentos" / "comum" / "artefatos" / "gate" / "20261128_150514" / "v8" / "requests_6589")


# ------------------------------------------------------------ trajetória ---
def test_classificar_comando():
    casos = {
        # o editor do v8 roda POR DENTRO do run_command
        "python3 .git/agent/edit.py src/x.py <<'EOF'\n<<<<<<< SEARCH\na\n=======\nb\n>>>>>>> REPLACE\nEOF":
            ["edicao"],
        "cd /workspace && python3 .git/agent/edit.py --show 120-160 src/x.py": ["leitura"],
        "cd /workspace && python3 .git/agent/edit.py --lines 120-135 src/x.py <<'EOF'\nn\nEOF": ["edicao"],
        # leitura
        "sed -n '515,535p' src/requests/models.py; echo ---; grep -n 'encode' a.py": ["leitura"],
        "git grep -n -F 'super_len'": ["leitura"],
        # rascunho fora do repo (não é edição do código)
        "cd /tmp && cat > repro.py <<'EOF'\nimport fastapi\nEOF": ["rascunho"],
        "cat > /tmp/repro.py <<'PYEOF'\nfrom x import y\nPYEOF": ["rascunho"],
        # verificação
        "cd /workspace && timeout 120 python3 -m pytest tests/test_utils.py -k netrc -x -q 2>&1 | tail -4":
            ["verificacao"],
        'python3 -c "\nimport requests\nassert len(\'a\') > 0 or 1 >= 1\n"': ["verificacao"],
        "python3 /tmp/repro.py": ["verificacao"],
        # edição por script (com `>` dentro de aspas: não é redirecionamento)
        "cd /workspace && python3 - <<'EOF'\nfrom pathlib import Path\np=Path('rich/markdown.py')\n"
        "s=p.read_text().replace('a','b')\nif len(s) > 3:\n    p.write_text(s)\nEOF": ["edicao"],
        "cd /workspace && sed -i '' 's/a/b/' x.py": ["edicao"],
        "echo '# x' >> .git/info/exclude": ["edicao"],
        # estado e sintaxe
        "cd /workspace && git diff --stat && git status --porcelain": ["estado"],
        "git stash -q && timeout 120 python3 -m pytest t.py -q 2>&1 | tail -5; git stash pop":
            ["verificacao", "estado"],
        "python3 -m compileall -q src/requests/utils.py": ["sintaxe"],
    }
    for comando, esperado in casos.items():
        classes, _ = dg.classificar_comando(comando)
        assert classes == esperado, f"{comando[:60]!r}: {classes} != {esperado}"
    classes, detalhe = dg.classificar_comando("python3 .git/agent/edit.py src/requests/utils.py <<'EOF'\nEOF")
    assert detalhe["editor"] == "robust-edit" and detalhe["alvo"] == "src/requests/utils.py"


def test_casca_shell_nao_confunde_maior_com_redirecionamento():
    alvos = lambda c: dg._alvos_redirecionamento(dg._casca_shell(c))  # noqa: E731
    assert alvos('python3 -c "a > b"') == []
    assert alvos('python3 -c "print(1 >= 2, 2 > 1)" | tail -2') == []
    assert alvos("pytest -q 2>&1 | tail -5") == []
    assert alvos("cat > /tmp/repro.py <<'EOF'\nx > 1\nEOF") == ["/tmp/repro.py"]
    assert alvos("echo oi >> notas.txt") == ["notas.txt"]


def _entrada(tipo, **kw):
    return {"type": tipo, "elapsed_s": 1.0, "author": "agente", **kw}


def test_parear_chamadas_fifo_por_ferramenta():
    ents = [
        _entrada("tool_call", tool="run_skill_script", args={"skill_name": "robust-edit"}),
        _entrada("tool_call", tool="run_command", args={"command": "python3 .git/agent/edit.py a.py <<'EOF'\nEOF"}),
        _entrada("tool_call", tool="read_file", args={"filepath": "a.py", "start_line": "12"}),
        _entrada("tool_response", tool="run_skill_script", result='{"status": "success", "stdout": "ok"}'),
        _entrada("tool_response", tool="run_command", result='{"status": "ok", "stdout": "APPLIED to a.py"}'),
        _entrada("tool_response", tool="read_file",
                 result='{"status": "error", "error_type": "FileReadError", "error_message": "x"}'),
        _entrada("tool_call", tool="run_command", args={"command": "python3 -m pytest tests/ -q"}),
        _entrada("tool_response", tool="run_command",
                 result='{"status": "error", "error_type": "CommandError", "details": {"stdout": "1 failed, 3 passed"}}'),
    ]
    ch = dg.parear_chamadas(ents)
    assert [c.classes for c in ch] == [["setup"], ["edicao"], ["leitura"], ["verificacao"]]
    assert ch[1].ok and ch[2].ok is False and ch[2].erro_tipo == "FileReadError"
    assert ch[3].verificacao == "falhou"


def test_causa_do_fim():
    assert dg.causa_do_fim(None, True) == "submit"
    assert dg.causa_do_fim(None, False) == "fallback_diff"
    assert dg.causa_do_fim("Sandbox execution error: litellm.APIError: Connection error", False) == "erro_api"
    assert dg.causa_do_fim("Agent exceeded tool call budget (30 calls)", False) == "orcamento_chamadas"
    assert dg.causa_do_fim("Agent exceeded session timeout (7.0 min)", False) == "orcamento_tempo"
    assert dg.causa_do_fim("Agent completed execution without calling submit_patch.", False) == "sem_submit"
    assert dg.causa_do_fim("Sandbox execution error: KeyError('x')", False) == "crash"


def test_desfecho_nao_confunde_ambiente_com_logica():
    gold_resolve = {"resolved": True}
    assert dg.desfecho(True, {"resolved": True}, "diff", True, 1.0) == "resolvida"
    assert dg.desfecho(False, {"resolved": False}, "diff", True, 0.0) == "injulgavel"      # gold não passa
    assert dg.desfecho(True, {"resolved": False, "erro": "patch do agente nao aplicou"}, "diff", True, 0.0) == "patch_nao_aplicou"
    assert dg.desfecho(True, {"resolved": False}, "", False, 0.0) == "patch_vazio"
    assert dg.desfecho(True, {"resolved": False, "regressoes": ["t"]}, "diff", True, 1.0) == "regressao"
    assert dg.desfecho(True, {"resolved": False}, "diff", False, 0.0) == "arquivo_errado"
    assert dg.desfecho(True, {"resolved": False}, "diff", True, 0.5) == "parcial"
    assert dg.desfecho(True, {"resolved": False}, "diff", True, 0.0) == "logica_errada"


def _pasta_sintetica(pasta: Path, *, com_verificacao: bool, erro_harness=None, tool_calls=8,
                    com_patch_harness=True):
    """Monta os artefatos de UMA execução falsa, mas com o formato real."""
    pasta.mkdir(parents=True)
    ents = [_entrada("system_instruction", content="sys"), _entrada("task_prompt", content="issue")]
    chamadas = [("run_command", {"command": "python3 .git/agent/edit.py src/x.py <<'EOF'\nEOF"},
                 '{"status": "ok", "stdout": "APPLIED to src/x.py"}')]
    if com_verificacao:
        chamadas.append(("run_command", {"command": "python3 -m pytest tests/test_x.py -q"},
                         '{"status": "ok", "stdout": "3 passed in 0.10s"}'))
    chamadas.append(("submit_patch", {}, '{"status": "ok", "patch_size": 120, "files_changed": 1}'))
    for fer, args, resp in chamadas:
        ents.append(_entrada("tool_call", tool=fer, args=args))
        ents.append(_entrada("tool_response", tool=fer, result=resp))
    ents.append(_entrada("final", content="Patch submitted."))
    (pasta / "eventos.jsonl").write_text("\n".join(json.dumps(e) for e in ents) + "\n")
    (pasta / "resultado.json").write_text(json.dumps({
        "tarefa": pasta.name, "harness": {"resolved": False, "tool_calls": tool_calls, "error": erro_harness,
                                          "duration_seconds": 42.0},
        "ambiente": {"import_fiel": True, "testes": {"estado": "ok", "falhou": 0}},
        "orcamento": {"max_tool_calls": 30}}))
    if com_patch_harness:
        (pasta / "harness" / "patches").mkdir(parents=True)
        (pasta / "harness" / "patches" / "x.patch").write_text("+++ b/src/x.py\n+linha\n")
    return {"repo": "org/x", "patch": "+++ b/src/x.py\n+outra\n"}


def test_diagnostico_gate_de_verificacao(tmp: Path):
    registro = {"repo": "org/x", "patch": "+++ b/src/x.py\n+outra\n"}
    nao_verif = tmp / "nao_verif"
    registro = _pasta_sintetica(nao_verif, com_verificacao=False)
    (nao_verif / "veredito.json").write_text(json.dumps({"resolved": False, "fail_to_pass": []}))
    d = dg.diagnosticar(nao_verif, registro=registro, calibracao={"resolved": True, "fail_to_pass": ["t::a"]})
    assert "gate_violado" in d["flags"], d["flags"]        # entregou sem testar, com 22 chamadas sobrando
    assert d["desfecho"] == "logica_errada" and d["causa"] == "submit" and d["editou_na_chamada"] == 1

    verif = tmp / "verif"
    registro = _pasta_sintetica(verif, com_verificacao=True)
    (verif / "veredito.json").write_text(json.dumps({"resolved": True, "fail_to_pass": ["t::a"]}))
    d = dg.diagnosticar(verif, registro=registro, calibracao={"resolved": True, "fail_to_pass": ["t::a"]})
    assert "verificou_apos_editar" in d["flags"] and d["desfecho"] == "resolvida"
    assert d["cobertura_f2p"] == 1.0 and d["resultado_ultima_verificacao"] == "passou"

    # sem orçamento sobrando, entregar sem testar não é "gate violado"
    sem = tmp / "sem_orcamento"
    registro = _pasta_sintetica(sem, com_verificacao=False, tool_calls=30)
    (sem / "veredito.json").write_text(json.dumps({"resolved": False}))
    d = dg.diagnosticar(sem, registro=registro, calibracao={"resolved": True})
    assert "gate_violado" not in d["flags"] and "sem_verificacao" in d["flags"]

    # API caiu no meio: causa é erro_api, e o patch resgatado entra no diagnóstico
    api = tmp / "erro_api"
    _pasta_sintetica(api, com_verificacao=True, erro_harness="Sandbox execution error: litellm.InternalServerError",
                     com_patch_harness=False)      # a API caiu: o harness não salvou nada
    (api / "resgate" / "r").mkdir(parents=True)
    (api / "resgate" / "r" / "resgate.patch").write_text("+++ b/src/x.py\n+linha\n")
    r = json.loads((api / "resultado.json").read_text())
    r["resgates"] = [{"tarefa": "r", "patch": str(api / "resgate" / "r" / "resgate.patch")}]
    (api / "resultado.json").write_text(json.dumps(r))
    d = dg.diagnosticar(api, registro=registro)
    assert d["causa"] == "erro_api" and d["patch_resgatado"] and d["origem_patch"] == "resgate"

    inj = tmp / "injulgavel"
    _pasta_sintetica(inj, com_verificacao=True)
    (inj / "veredito.json").write_text(json.dumps({"resolved": False}))
    d = dg.diagnosticar(inj, registro=registro, calibracao={"resolved": False, "erro": "install failed"})
    assert d["desfecho"] == "injulgavel"


def test_diagnosticar_le_o_trace_atif_oficial():
    """Sem eventos.jsonl, o diagnóstico lê o trace ATIF que o harness salva —
    é assim que a esteira re-analisa as rodadas antigas do gate."""
    if not (TRACE_REAL / "traces" / "trace_requests_6589.json").exists():
        print("  (sem o trace real de 28/11 no disco — pulando)")
        return
    ents = dg.carregar_entradas(TRACE_REAL)
    assert ents and ents[0]["type"] == "system_instruction"
    ch = dg.parear_chamadas(ents)
    assert any("edicao" in c.classes for c in ch), "o v8 edita via run_command (robust-edit)"
    reads = [c for c in ch if c.ferramenta == "read_file"]
    assert reads and all(c.ok is False for c in reads)
    assert all(isinstance(c.args.get("start_line"), str) for c in reads)   # a causa do FileReadError
    verifs = [c for c in ch if "verificacao" in c.classes]
    assert {c.detalhe.get("verificacao") for c in verifs} == {"pytest", "repro"}
    # a EVIDÊNCIA do import envenenado nessa rodada (sem o sandbox fiel): o repro
    # do agente passa, mas o pytest de test_utils.py reprova 4 testes que não são
    # da tarefa — o código importado era o requests 2.34.2 do .venv
    pytest_utils = [c.verificacao for c in verifs
                    if "test_utils.py" in str(c.args.get("command", "")) and c.detalhe.get("verificacao") == "pytest"]
    assert pytest_utils.count("falhou") >= 2, pytest_utils
    repros = [c.verificacao for c in verifs if c.detalhe.get("verificacao") == "repro"]
    assert "passou" in repros, repros


def _diag(tarefa, *, julgavel, resolvido, desfecho, causa, flags, verificou, erros=None):
    return {"tarefa": tarefa, "julgavel": julgavel, "resolved_juiz": resolvido, "resolved_harness": False,
            "desfecho": desfecho, "causa": causa, "flags": flags, "edicoes": 1,
            "verificou_apos_editar": verificou, "erros_ferramenta": erros or {},
            "chamadas_api": 3, "erros_api": 0, "tokens_entrada": 100, "tokens_saida": 10}


def test_agregar_separa_julgaveis():
    diags = [
        _diag("a", julgavel=True, resolvido=True, desfecho="resolvida", causa="submit",
              flags=["verificou_apos_editar"], verificou=True),
        _diag("b", julgavel=False, resolvido=False, desfecho="injulgavel", causa="submit",
              flags=[], verificou=False, erros={"read_file:FileReadError": 2}),
        _diag("c", julgavel=True, resolvido=False, desfecho="logica_errada", causa="orcamento_chamadas",
              flags=["gate_violado"], verificou=False, erros={"read_file:FileReadError": 1}),
    ]
    a = dg.agregar(diags)
    assert a["placar_juiz"] == "1/3" and a["placar_juiz_julgaveis"] == "1/2"
    assert a["injulgaveis"] == ["b"] and a["harness_vs_juiz_divergentes"] == ["a"]
    assert a["verificou_vs_nao"] == {"verificou_apos_editar": "1/1 (100%)", "nao_verificou": "0/1 (0%)"}
    assert a["erros_ferramenta"] == {"read_file:FileReadError": 3}
    assert a["tarefas_por_desfecho"]["logica_errada"] == ["c"]


# --------------------------------------------------------------- sandbox ---
def test_escrever_shim_import():
    with tempfile.TemporaryDirectory() as td:
        venv = Path(td) / "venv" / "lib" / "python3.12" / "site-packages"
        venv.mkdir(parents=True)
        ws = Path(td) / "workspace"
        pth = escrever_shim_import(venv.parent.parent.parent, ws)
        assert pth is not None and pth.name.endswith(".pth")
        # a linha tem que ser um `import` válido em UMA linha (regra dos .pth)
        linha = pth.read_text().strip()
        assert linha.startswith("import ")
        escopo: dict = {}
        exec(linha, {"__name__": "site"}, escopo)  # noqa: S102 — testa a linha do .pth
        assert not escopo["sys"].path.__contains__(str(ws / "src"))  # src ainda não existe
        (ws / "src").mkdir(parents=True)
        exec(linha, {"__name__": "site"}, escopo)  # noqa: S102
        assert escopo["sys"].path[1] == str(ws / "src")


def test_sandbox_fiel_import_e_resgate():
    """No sandbox do harness: import resolve para o workspace E o diff é salvo
    antes do sandbox morrer (o que o harness puro não faz)."""
    if not TEM_SNAPSHOT:
        print("  (sem snapshot local — pulando)")
        return
    import asyncio

    from swegemma.harness.container_setup import (
        extract_snapshot, install_test_dependencies, setup_baseline_commit,
        setup_git_exclude, setup_workspace_test_config)
    from swegemma.sandbox import sandbox_exec, sandbox_start, sandbox_stop

    async def rodar(import_fiel: bool) -> tuple[str, str, Path]:
        base = Path(tempfile.mkdtemp(prefix="esteira_teste_"))
        m = SandboxFiel(timeout_seconds=60, base_dir=base, resgate_dir=base / "resgate", import_fiel=import_fiel)
        sid = await sandbox_start(m)
        try:
            ws = m.sandboxes[sid]["workspace"]
            extract_snapshot(m, sid, RAIZ / "data-tests" / "snapshots" / "requests_6592.tgz")
            setup_git_exclude(m, sid)
            install_test_dependencies(m, sid, "repo")
            setup_workspace_test_config(m, sid, repo="repo")
            setup_baseline_commit(m, sid, "baseline")
            r = await sandbox_exec(m, sid, "cd /workspace && python3 -c 'import requests; print(requests.__file__)'")
            # simula o agente editando e a API caindo: NÃO há submit_patch
            await sandbox_exec(m, sid, "cd /workspace && python3 - <<'EOF'\np='src/requests/status_codes.py'\n"
                                      "s=open(p).read().replace('425: (\"unordered_collection\", \"unordered\"),'\n"
                                      ", '425: (\"unordered_collection\", \"unordered\", \"too_early\"),')\n"
                                      "open(p,'w').write(s)\nEOF")
        finally:
            m.armar_resgate("requests_6592")
            await sandbox_stop(m, sid)
            m.desarmar_resgate()
        patch = base / "resgate" / "requests_6592" / "resgate.patch"
        return r.stdout.strip(), str(ws), patch

    origem, ws, patch = asyncio.run(rodar(import_fiel=True))
    assert Path(origem).resolve().is_relative_to(Path(ws).resolve()), origem
    assert origem.endswith("src/requests/__init__.py")
    texto = patch.read_text()
    assert "too_early" in texto and "+++ b/src/requests/status_codes.py" in texto
    assert not any(patch.parent.parent.parent.glob("swegemma_sandbox_*")), "sandbox não foi apagado"

    # sem o shim: o import cai na cópia do .venv (o bug que a esteira corrige)
    origem_sem, _, _ = asyncio.run(rodar(import_fiel=False))
    assert ".venv" in origem_sem and "site-packages" in origem_sem, origem_sem


# ------------------------------------------------------- ambiente por tarefa ---
def test_receita_da_tarefa_le_o_proprio_snapshot():
    with tempfile.TemporaryDirectory() as td:
        fonte = Path(td) / "ws"
        (fonte / "requirements").mkdir(parents=True)
        # fastapi: arquivo de requisitos de teste + extra 'all'
        (fonte / "requirements-tests.txt").write_text("-e .[all]\npytest\n")
        (fonte / "pyproject.toml").write_text('[project]\nname = "x"\n[project.optional-dependencies]\n'
                                             'all = ["orjson"]\ntest = ["dirty-equals"]\n')
        r = ambientes.receita_da_tarefa(fonte)
        assert r["requisitos"] == ["requirements-tests.txt"] and r["extras"] == ["test", "all"]
        assert r["args"] == ["-r", "requirements-tests.txt", "-e", ".[test,all]"]   # caminhos relativos ao snapshot
        assert not r["descobrir"]
        # rich (poetry antigo): sem requisitos e sem extra -> instala o projeto e descobre
        for n in ("requirements-tests.txt", "pyproject.toml"):
            (fonte / n).unlink()
        (fonte / "requirements" / "dev.txt").write_text("pytest\n")
        r = ambientes.receita_da_tarefa(fonte)
        assert r["args"] == ["-r", "requirements/dev.txt"]
        (fonte / "requirements" / "dev.txt").unlink()
        r = ambientes.receita_da_tarefa(fonte)
        assert r["descobrir"] and r["args"] == ["-e", "."]


def test_nome_pypi_para_import_que_nao_e_o_nome_do_pacote():
    assert ambientes._nome_pypi("yaml") == "pyyaml"
    assert ambientes._nome_pypi("dirty_equals") == "dirty-equals"
    assert ambientes._nome_pypi("pytest_asyncio") == "pytest-asyncio"
    assert ambientes._nome_pypi("Markdown_It") == "markdown-it"


def test_descoberta_de_dependencia_por_import_error():
    """A coleta do pytest reprova com `No module named 'attrs'` -> instala."""
    with tempfile.TemporaryDirectory() as td:
        raiz = Path(td)
        venv = raiz / "venv" / "bin"
        venv.mkdir(parents=True)
        fonte = raiz / "ws"
        (fonte / "tests").mkdir(parents=True)
        (fonte / "tests" / "test_x.py").write_text("import attrs\n")
        chamadas: list[list[str]] = []

        def py_falso(argv: list[str], **kw):
            class R:
                stdout = "E   ModuleNotFoundError: No module named 'attrs'" if not chamadas else "1 test collected"
                stderr = ""
            return R()

        def pip_falso(argv: list[str], **kw):
            chamadas.append(argv)
            return subprocess.CompletedProcess(argv, 0)

        real_run = subprocess.run
        subprocess.run = lambda argv, **kw: (py_falso(argv, **kw) if "pytest" in argv else pip_falso(argv, **kw))
        try:
            with (raiz / "descoberta.log").open("w") as arq:
                achados = ambientes._descobrir_deps_de_teste(venv.parent, fonte, "ws", ["tests"], arq)
        finally:
            subprocess.run = real_run
        assert achados == ["attrs"] and chamadas[0][-1] == "attrs"


def test_overlay_entra_antes_do_venv_do_projeto_no_sandbox():
    """O overlay da tarefa tem de ganhar do `.venv` (versões da época > versões
    atuais), senão o agente continua rodando contra o starlette errado."""
    if not TEM_SNAPSHOT:
        print("  (sem snapshot local — pulando)")
        return
    import asyncio

    from swegemma.sandbox import sandbox_exec, sandbox_start, sandbox_stop

    async def rodar():
        base = Path(tempfile.mkdtemp(prefix="esteira_teste_"))
        overlay = base / "overlay"
        (overlay / "pacote_falso").mkdir(parents=True)
        (overlay / "pacote_falso" / "__init__.py").write_text("MARCA = 'overlay'\n")
        m = SandboxFiel(timeout_seconds=60, base_dir=base, overlay=overlay)
        sid = await sandbox_start(m)
        try:
            # o .pth do overlay é que coloca <overlay> no sys.path: o teste roda
            # um python do sandbox e pergunta em que posição ele apareceu
            (m.sandboxes[sid]["workspace"] / "sonda.py").write_text(
                "import sys, pacote_falso\n"
                "i = next(k for k, p in enumerate(sys.path) if p.endswith('/overlay'))\n"
                "j = next((k for k, p in enumerate(sys.path) if '/.venv/' in p), 10**6)\n"
                "print(i < j, pacote_falso.MARCA, i, j)\n")
            r = await sandbox_exec(m, sid, "cd /workspace && python3 sonda.py")
            return r.stdout.strip(), r.stderr.strip()
        finally:
            await sandbox_stop(m, sid)

    saida, erro = asyncio.run(rodar())
    assert "True overlay" in saida, f"{saida} {erro}"


# ------------------------------------------------------------------ proxy ---
class _UpstreamFalso:
    """Servidor OpenAI-compatível falso: responde 200 N vezes e depois 402."""

    def __init__(self, ok_ate: int = 10**9):
        self.pedidos: list[dict] = []
        self.ok_ate = ok_ate
        dono = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_POST(self):
                corpo = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                dono.pedidos.append(corpo)
                if len(dono.pedidos) <= dono.ok_ate:
                    self._responde(200, {"id": "x", "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                                         "usage": {"prompt_tokens": 11, "completion_tokens": 2}})
                else:
                    self._responde(402, {"error": {"message": "This request requires more credits", "code": 402}})

            def _responde(self, codigo, dados):
                b = json.dumps(dados).encode()
                self.send_response(codigo)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.servidor.server_address[1]}/v1"

    def fechar(self):
        self.servidor.shutdown()
        self.servidor.server_close()


def _http(url: str, corpo: dict | None = None, timeout: float = 20) -> tuple[int, dict]:
    import urllib.request

    cab = {"Content-Type": "application/json", "Authorization": "Bearer teste"}
    req = urllib.request.Request(url, data=json.dumps(corpo).encode() if corpo is not None else None,
                                 headers=cab, method="POST" if corpo is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:  # type: ignore[attr-defined]
        return e.code, json.loads(e.read() or b"{}")


def test_proxy_porta_livre_reescreve_modelo_e_registra():
    up = _UpstreamFalso()
    try:
        with tempfile.TemporaryDirectory() as td, api_esteira.ProxyAPI(
                up.url, "chave", modelo="glm-teste", log=Path(td) / "api.jsonl") as p1, \
                api_esteira.ProxyAPI(up.url, "chave", modelo="glm-teste") as p2:
            assert p1.porta != p2.porta, "dois proxies não podem disputar a mesma porta"
            codigo, dados = _http(p1.base + "/chat/completions", {
                "model": "openai/main_lora", "messages": [{"role": "user", "content": "oi"}],
                "chat_template_kwargs": {"x": 1}, "top_k": 5})
            assert codigo == 200 and dados["choices"][0]["message"]["content"] == "ok"
            enviado = up.pedidos[-1]
            assert enviado["model"] == "glm-teste"            # o alias do agent.yaml foi reescrito
            assert "chat_template_kwargs" not in enviado and "top_k" not in enviado
            codigo, _ = _http(p1.base + "/models", None)
            assert codigo == 200
            time.sleep(0.2)
            registros = [json.loads(l) for l in (Path(td) / "api.jsonl").read_text().splitlines()]
            assert len(registros) == 1 and registros[0]["status"] == 200
            assert registros[0]["prompt_tokens"] == 11 and registros[0]["completion_tokens"] == 2
    finally:
        up.fechar()


def test_disjuntor_abre_em_erro_grave_e_nao_insiste():
    up = _UpstreamFalso(ok_ate=1)
    try:
        with api_esteira.ProxyAPI(up.url, "chave", modelo="glm-teste", erros_graves_max=3) as p:
            assert _http(p.base + "/chat/completions", {"model": "m", "messages": []})[0] == 200
            for _ in range(3):
                assert _http(p.base + "/chat/completions", {"model": "m", "messages": []})[0] == 402
            assert p.disjuntor_aberto
            antes = len(up.pedidos)
            codigo, dados = _http(p.base + "/chat/completions", {"model": "m", "messages": []})
            assert codigo == 402 and "disjuntor" in dados["error"]["message"]
            assert len(up.pedidos) == antes, "com o disjuntor aberto não se chama a API de novo"
    finally:
        up.fechar()


def test_preflight_denuncia_canal_sem_credito():
    up = _UpstreamFalso(ok_ate=0)
    try:
        r = api_esteira.preflight(up.url, "chave", "glm-teste", max_tokens=16384)
        assert r["ok"] is False and r["status"] == 402 and "credits" in r["erro"]
    finally:
        up.fechar()
    up = _UpstreamFalso(ok_ate=5)
    try:
        r = api_esteira.preflight(up.url, "chave", "glm-teste", max_tokens=16384)
        assert r["ok"] and r["usage"]["prompt_tokens"] == 11
        assert up.pedidos[0]["max_tokens"] == 16384, "o pré-voo usa o MESMO max_tokens da submissão"
    finally:
        up.fechar()


# ------------------------------------------------------------- evolução ---
def _variante_falsa(base: Path) -> Path:
    prompts = base / "variante" / "prompts"
    prompts.mkdir(parents=True)
    (prompts / "system.md").write_text("Rule 1: verify before submit.\n")
    (prompts / "reviewer.md").write_text("VERDICT: PASS or FAIL.\n")
    (base / "variante" / "agent.yaml").write_text("name: x\nmodel: m\ninstruction: !include prompts/system.md\n")
    return base / "variante"


def _diag_falso(tarefa: str, resolvido: bool, desfecho: str, causa: str) -> dict:
    return {"tarefa": tarefa, "julgavel": True, "resolved_juiz": resolvido, "desfecho": desfecho,
            "causa": causa, "flags": [], "erros_ferramenta": {}, "tool_calls": 10,
            "max_tool_calls": 30, "editou_na_chamada": 1, "verificou_apos_editar": resolvido,
            "f2p_feitos": [] if not resolvido else ["t::a"], "f2p_faltando": [] if resolvido else ["t::a"],
            "mensagem_final": "Patch submitted."}


def _exec_falsa(pasta_exec: Path, tarefa: str, resolvido: bool) -> None:
    pasta_t = pasta_exec / "r1" / tarefa
    pasta_t.mkdir(parents=True)
    (pasta_t / "diagnostico.json").write_text(
        json.dumps(_diag_falso(tarefa, resolvido, "resolvida" if resolvido else "logica_errada", "submit")))


def _resposta_modelo(resposta):
    def falso(base, corpo, timeout=300):
        return {"choices": [{"message": {"content": json.dumps(resposta)}}]}
    return falso


def test_evolucao_aplica_valida_e_registra(tmp: Path):
    origem = _variante_falsa(tmp)
    pasta_exec = tmp / "exec"
    pasta_exec.mkdir()
    pasta_var = ev.preparar(pasta_exec, origem)
    assert (pasta_exec / "evolucao" / "gen_0" / "prompts" / "system.md").exists(), "gen 0 não arquivado"
    assert (pasta_var / "agent.yaml").read_text() == (origem / "agent.yaml").read_text()
    _exec_falsa(pasta_exec, "requests_1", resolvido=False)

    novo = "Rule 1: verify before submit.\nRule 2: run one targeted test after every edit.\n"
    resposta = {"changes": [{"file": "system.md", "content": novo}], "rationale": "reforça verificação"}
    chamadas: list[dict] = []
    real = ev.chamar_via_proxy

    def espião(base, corpo, timeout=300):
        chamadas.append(corpo)
        return _resposta_modelo(resposta)(base, corpo, timeout)

    ev.chamar_via_proxy = espião
    try:
        evento = ev.talvez_evoluir(pasta_exec, base_proxy="http://127.0.0.1:1/v1", modelo="glm-teste")
        assert evento and evento["gen"] == 1
        assert (pasta_var / "prompts" / "system.md").read_text() == novo
        assert (pasta_var / "prompts" / "reviewer.md").read_text() == "VERDICT: PASS or FAIL.\n"
        assert (pasta_exec / "evolucao" / "gen_1" / "prompts" / "system.md").read_text() == novo
        eventos = [json.loads(l) for l in (pasta_exec / "evolucao.jsonl").read_text().splitlines()]
        assert eventos[0]["tarefas_motivadoras"] == ["requests_1"] and eventos[0]["arquivos"] == ["system.md"]
        # sem falha nova desde a gen 1: o modelo NEM é chamado
        assert ev.talvez_evoluir(pasta_exec, base_proxy="x", modelo="m") is None
        assert len(chamadas) == 1
        # --evoluir-sempre força a tentativa (e o modelo propõe de novo -> gen 2)
        assert ev.talvez_evoluir(pasta_exec, base_proxy="x", modelo="m", sempre=True)["gen"] == 2
        assert len(chamadas) == 2 and ev.gen_atual(pasta_exec) == 2
    finally:
        ev.chamar_via_proxy = real


def test_evolucao_registra_o_que_a_tarefa_viu(tmp: Path):
    pasta_var = ev.preparar(tmp / "exec", _variante_falsa(tmp))
    pasta_t = tmp / "r1" / "rich_1"
    pasta_t.mkdir(parents=True)
    ev.registrar_tarefa(pasta_t, 1, pasta_var / "prompts")
    assert json.loads((pasta_t / "evolucao.json").read_text()) == {"gen": 1}
    assert (pasta_t / "prompts_usados" / "system.md").exists()
    # registrar de novo não sobrescreve (proveniência é imutável)
    ev.registrar_tarefa(pasta_t, 2, pasta_var / "prompts")
    assert (pasta_t / "prompts_usados" / "system.md").exists()


def test_evolucao_rejeita_o_que_nao_pode(tmp: Path):
    origem = _variante_falsa(tmp)
    pasta_exec = tmp / "exec"
    pasta_exec.mkdir()
    pasta_var = ev.preparar(pasta_exec, origem)
    _exec_falsa(pasta_exec, "requests_2", resolvido=False)
    yaml_antes = (pasta_var / "agent.yaml").read_text()
    system_antes = (pasta_var / "prompts" / "system.md").read_text()

    casos = [
        # arquivo de FORA de prompts/ (tentativa de mexer no orçamento)
        {"changes": [{"file": "../agent.yaml", "content": "name: hackado\n" * 30}], "rationale": "x"},
        # inchaço: system.md atual tem ~30 chars; teto = 2x + folga
        {"changes": [{"file": "system.md", "content": "x" * 6000}], "rationale": "x"},
        # resposta que não é JSON
        "eu não sei responder em JSON, desculpa",
        # JSON sem mudanças
        {"changes": [], "rationale": "nada recorrente"},
    ]
    real = ev.chamar_via_proxy
    for resposta in casos:
        ev.chamar_via_proxy = _resposta_modelo(resposta)
        try:
            assert ev.talvez_evoluir(pasta_exec, base_proxy="x", modelo="m") is None, resposta
        finally:
            ev.chamar_via_proxy = real
    assert (pasta_var / "agent.yaml").read_text() == yaml_antes
    assert (pasta_var / "prompts" / "system.md").read_text() == system_antes
    assert not (pasta_exec / "evolucao.jsonl").exists() and ev.gen_atual(pasta_exec) == 0


def test_evolucao_validador_descarta_so_o_arquivo_invalido(tmp: Path):
    pasta_var = tmp
    (pasta_var / "prompts").mkdir()
    (pasta_var / "prompts" / "system.md").write_text("a" * 100)
    (pasta_var / "prompts" / "reviewer.md").write_text("b" * 100)
    proposta = {"changes": [
        {"file": "reviewer.md", "content": "b" * 150 + " — run git diff before verdict."},
        {"file": "agent.yaml", "content": "hackeado"},
        {"file": "system.md", "content": "curto"},
    ], "rationale": "misto"}
    r = ev.validar(pasta_var, proposta, total_gen0=200)
    assert list(r["prompts"]) == ["reviewer.md"], r
    assert "agent.yaml" in r["motivo"] and "system.md" in r["motivo"]


def test_evolucao_cria_skill_nova_e_registra(tmp: Path):
    origem = _variante_falsa(tmp)
    pasta_exec = tmp / "exec"
    pasta_exec.mkdir()
    pasta_var = ev.preparar(pasta_exec, origem)
    _exec_falsa(pasta_exec, "requests_3", resolvido=False)

    skill_md = ("---\nname: test-picker\n"
                "description: Picks the existing test files most likely to cover a reported symbol.\n"
                "---\n\nRun via run_skill_script: skill_name `test-picker`, "
                "file_path `scripts/pick.py`, args {\"symbol\": \"<symbol>\"}.\n")
    pick_py = "import json\nimport sys\n\nprint(json.dumps({'candidates': []}))\n"
    resposta = {"changes": [], "new_skills": [{
        "name": "test-picker", "files": [
            {"path": "SKILL.md", "content": skill_md},
            {"path": "scripts/pick.py", "content": pick_py}],
        "usage": "Before editing, call test-picker with the issue's main symbol to pick target test files.",
    }], "rationale": "test-driven precisa de alvo"}
    real = ev.chamar_via_proxy
    ev.chamar_via_proxy = _resposta_modelo(resposta)
    try:
        evento = ev.talvez_evoluir(pasta_exec, base_proxy="x", modelo="m", com_skills=True)
    finally:
        ev.chamar_via_proxy = real
    assert evento and evento["skills_novas"] == ["test-picker"]
    dir_nova = pasta_var / "skills" / "test-picker"
    assert (dir_nova / "SKILL.md").read_text() == skill_md
    assert (dir_nova / "scripts" / "pick.py").read_text() == pick_py
    assert "  - skills/test-picker" in (pasta_var / "agent.yaml").read_text(), "skill não registrada"
    assert "## Skill test-picker" in (pasta_var / "prompts" / "system.md").read_text()
    # a MESMA skill de novo é rejeitada (já existe): nenhuma geração nova
    _exec_falsa(pasta_exec, "requests_4", resolvido=False)
    ev.chamar_via_proxy = _resposta_modelo(resposta)
    try:
        assert ev.talvez_evoluir(pasta_exec, base_proxy="x", modelo="m", com_skills=True) is None
    finally:
        ev.chamar_via_proxy = real
    assert ev.gen_atual(pasta_exec) == 1


def test_evolucao_rejeita_skill_invalida(tmp: Path):
    origem = _variante_falsa(tmp)
    pasta_exec = tmp / "exec"
    pasta_exec.mkdir()
    pasta_var = ev.preparar(pasta_exec, origem)
    _exec_falsa(pasta_exec, "rich_5", resolvido=False)
    casos = [
        # nome fora de kebab-case
        {"new_skills": [{"name": "TestPicker", "files": [
            {"path": "SKILL.md", "content": "---\nname: TestPicker\n---\nx"},
            {"path": "scripts/a.py", "content": "print(1)\n"}], "usage": "x"}]},
        # script com erro de sintaxe
        {"new_skills": [{"name": "test-picker", "files": [
            {"path": "SKILL.md", "content": "---\nname: test-picker\n---\nx"},
            {"path": "scripts/a.py", "content": "def f(:\n"}], "usage": "x"}]},
        # sem SKILL.md
        {"new_skills": [{"name": "test-picker", "files": [
            {"path": "scripts/a.py", "content": "print(1)\n"}], "usage": "x"}]},
        # frontmatter name não casa com o nome da skill
        {"new_skills": [{"name": "test-picker", "files": [
            {"path": "SKILL.md", "content": "---\nname: outro\n---\nx"},
            {"path": "scripts/a.py", "content": "print(1)\n"}], "usage": "x"}]},
        # path com traversal
        {"new_skills": [{"name": "test-picker", "files": [
            {"path": "../SKILL.md", "content": "---\nname: test-picker\n---\nx"},
            {"path": "scripts/a.py", "content": "print(1)\n"}], "usage": "x"}]},
        # sem usage
        {"new_skills": [{"name": "test-picker", "files": [
            {"path": "SKILL.md", "content": "---\nname: test-picker\n---\nx"},
            {"path": "scripts/a.py", "content": "print(1)\n"}]}]},
    ]
    real = ev.chamar_via_proxy
    for resposta in casos:
        ev.chamar_via_proxy = _resposta_modelo(resposta)
        try:
            assert ev.talvez_evoluir(pasta_exec, base_proxy="x", modelo="m", com_skills=True) is None, resposta
        finally:
            ev.chamar_via_proxy = real
    assert not (pasta_var / "skills" / "test-picker").exists()
    assert "skills/test-picker" not in (pasta_var / "agent.yaml").read_text()
    assert ev.gen_atual(pasta_exec) == 0


def test_evolucao_atualiza_script_de_skill_existente(tmp: Path):
    origem = _variante_falsa(tmp)
    setup = origem / "skills" / "robust-edit" / "scripts" / "setup.py"
    setup.parent.mkdir(parents=True)
    setup.write_text("print('setup antigo')\n")
    pasta_exec = tmp / "exec"
    pasta_exec.mkdir()
    pasta_var = ev.preparar(pasta_exec, origem)
    _exec_falsa(pasta_exec, "httpx_6", resolvido=False)

    # atualização válida entra; .py que não compila não entra; caminho fora de skills/ não entra
    resposta_valida = {"skill_updates": [{"path": "skills/robust-edit/scripts/setup.py",
                                          "content": "print('setup novo')\n"}]}
    resposta_quebrada = {"skill_updates": [{"path": "skills/robust-edit/scripts/setup.py",
                                            "content": "def quebrado(:\n"}]}
    resposta_de_fora = {"skill_updates": [{"path": "prompts/system.md", "content": "h4ck\n" * 20}]}
    system_antes = (pasta_var / "prompts" / "system.md").read_text()
    real = ev.chamar_via_proxy
    for resposta, deve_aplicar in ((resposta_valida, True), (resposta_quebrada, False),
                                   (resposta_de_fora, False)):
        ev.chamar_via_proxy = _resposta_modelo(resposta)
        try:
            evento = ev.talvez_evoluir(pasta_exec, base_proxy="x", modelo="m", com_skills=True)
        finally:
            ev.chamar_via_proxy = real
        assert bool(evento) is deve_aplicar, resposta
        if deve_aplicar:
            assert (pasta_var / "skills/robust-edit/scripts/setup.py").read_text() == "print('setup novo')\n"
            assert evento["skill_updates"] == ["skills/robust-edit/scripts/setup.py"]
            assert ev.gen_atual(pasta_exec) == 1
    assert (pasta_var / "prompts" / "system.md").read_text() == system_antes


def test_evolucao_aceita_caminho_com_prefixo_prompts(tmp: Path):
    """O modelo responde com o caminho que vê no contexto (`prompts/system.md`);
    o validador normaliza — sem isso, toda proposta era descartada (29/11)."""
    origem = _variante_falsa(tmp)
    pasta_exec = tmp / "exec"
    pasta_exec.mkdir()
    ev.preparar(pasta_exec, origem)
    _exec_falsa(pasta_exec, "requests_9", resolvido=False)
    novo = "Rule 1: verify before submit.\nRule 2: always run one targeted pytest.\n"
    resposta = {"changes": [{"file": "prompts/system.md", "content": novo}], "rationale": "x"}
    real = ev.chamar_via_proxy
    ev.chamar_via_proxy = _resposta_modelo(resposta)
    try:
        evento = ev.talvez_evoluir(pasta_exec, base_proxy="x", modelo="m")
    finally:
        ev.chamar_via_proxy = real
    assert evento and evento["arquivos"] == ["system.md"]
    assert (pasta_exec / "variante" / "prompts" / "system.md").read_text() == novo


def _main() -> int:
    import inspect

    fns = [(n, f) for n, f in globals().items() if n.startswith("test_") and inspect.isfunction(f)]
    falhas = 0
    for nome, fn in fns:
        params = inspect.signature(fn).parameters
        try:
            with tempfile.TemporaryDirectory() as td:
                fn(Path(td)) if "tmp" in params else fn()
            print(f"  ok   {nome}")
        except AssertionError as exc:
            falhas += 1
            print(f"  FALHOU {nome}: {exc}")
        except Exception as exc:  # noqa: BLE001
            falhas += 1
            print(f"  ERRO  {nome}: {type(exc).__name__}: {exc}")
    print(f"\n{len(fns) - falhas}/{len(fns)} verificações passaram")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(_main())
