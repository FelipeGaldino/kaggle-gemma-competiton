#!/usr/bin/env python3
"""Diagnóstico automático de uma execução — o que o agente FEZ e onde QUEBROU.

Entradas (tudo que já está no disco; nenhum custo de API):
  eventos.jsonl / trace ATIF   a trajetória evento-a-evento
  resultado.json               veredito do harness + sondagem do ambiente
  veredito.json                juiz local (baseline vs patch)
  calibracao.json              juiz(gold): a tarefa é julgável? quais testes devem virar?
  api.jsonl                    chamadas ao modelo (token, latência, erro)
  tasks.jsonl                  o patch oficial (gold), só para comparação

Saída: `diagnostico.json` por tarefa com três eixos INDEPENDENTES —
misturá-los foi o que confundiu as análises anteriores:

  desfecho  o que o juiz diz do PATCH     (resolvida, logica_errada, parcial,
                                           regressao, arquivo_errado, patch_vazio,
                                           patch_nao_aplicou, injulgavel)
  causa     POR QUE o agente parou        (submit, orcamento_chamadas,
                                           orcamento_tempo, erro_api, crash, sem_submit)
  flags     COMO ele se comportou         (verificou_apos_editar, gate_violado,
                                           read_file_com_string, ...)

Uma falha de AMBIENTE (API fora, teste sem dependência, gold que o juiz não
consegue aprovar) nunca cai em `logica_errada`: vai para `injulgavel`, para
`causa=erro_api` ou para uma flag de ambiente.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

FALTA_DEPS = ("error during collection", "errors during collection", "modulenotfounderror",
              "importerror while importing", "importerror while loading")

# ------------------------------------------------------------- trajetória ---
@dataclass
class Chamada:
    indice: int                       # ordem entre as chamadas (0-based)
    entrada: int                      # posição no fluxo de entradas
    ferramenta: str
    args: dict[str, Any]
    classes: list[str]
    detalhe: dict[str, Any]
    ok: bool | None = None
    erro_tipo: str = ""
    resposta: dict[str, Any] = field(default_factory=dict)
    verificacao: str = ""             # passou | falhou | erro | ''
    stdout: str = ""


def _subpasta(pasta: Path, nome: str) -> Path:
    """`harness/<nome>` (layout da esteira) ou `<nome>` (layout antigo do gate.py)."""
    nova = pasta / "harness" / nome
    return nova if nova.is_dir() else pasta / nome


def carregar_entradas(pasta: Path) -> list[dict[str, Any]]:
    """Entradas do trace na ordem: a cópia evento-a-evento, ou o ATIF oficial."""
    tee = pasta / "eventos.jsonl"
    if tee.exists():
        ents = []
        for linha in tee.read_text().splitlines():
            try:
                d = json.loads(linha)
                if isinstance(d, dict):
                    ents.append(d)
            except json.JSONDecodeError:
                continue
        if ents:
            return ents
    pasta_traces = _subpasta(pasta, "traces")
    for tr in sorted(pasta_traces.glob("trace_*.json")) if pasta_traces.is_dir() else []:
        import sys

        harness = Path(__file__).resolve().parents[2] / "comum" / "harness"
        if str(harness) not in sys.path:
            sys.path.insert(0, str(harness))
        from adk_eval_core.tracing import SessionTrace

        return [e.to_dict() for e in SessionTrace.from_json(tr).entries]
    return []


def _casca_shell(comando: str) -> str:
    """O comando sem o conteúdo de aspas e sem o corpo dos heredocs — é na
    'casca' que um `>` é redirecionamento (dentro de `python3 -c "a > b"` não é)."""
    s = re.sub(r"<<-?\s*(['\"]?)([A-Za-z_]\w*)\1[^\n]*\n.*?^\2[ \t]*$", " <<HEREDOC ", comando,
               flags=re.S | re.M)
    s = re.sub(r"'[^'\n]*'", "''", s)
    s = re.sub(r'"(?:[^"\\]|\\.)*"', '""', s)   # aspas duplas atravessam linhas (python -c "...")
    return s


def _alvos_redirecionamento(casca: str) -> list[str]:
    """Alvos de `>` e `>>` na casca do comando (exclui `2>`, `&>`, `2>&1`)."""
    return [m.group(1) for m in re.finditer(r"(?<![0-9&\d>])>{1,2}\s*['\"]?([^\s'\";&|>]+)", casca)]


def _eh_rascunho(alvo: str, comando: str) -> bool:
    nome = alvo.rsplit("/", 1)[-1].lower()
    return (alvo.startswith(("/tmp", "$TMP", "/var/folders")) or "cd /tmp" in comando
            or bool(re.match(r"^(repro|scratch|debug|check|diag)", nome))
            or nome.endswith((".patch", ".diff", ".log", ".out", ".txt")))


def classificar_comando(comando: str) -> tuple[list[str], dict[str, Any]]:
    """Classes de um `run_command` (pode ter mais de uma) + detalhes.

    O v8 edita POR DENTRO do run_command (robust-edit em heredoc, scripts
    python, sed -i) — olhar só `edit_file`/`write_file`, como fazia o
    analisar_traces.py antigo, diz que o agente "nunca editou"."""
    classes: list[str] = []
    detalhe: dict[str, Any] = {}
    resto = comando
    m = re.search(r"\.git/agent/edit\.py\s+(.*)$", comando, re.S)
    if m:
        tokens = [t for t in m.group(1).split() if not t.startswith("--") and not re.fullmatch(r"\d+-\d+", t)]
        detalhe["editor"] = "robust-edit"
        detalhe["alvo"] = tokens[0] if tokens else ""
        classes.append("leitura" if "--show" in comando.split("\n")[0] else "edicao")
        resto = comando[:m.start()]          # o heredoc do editor não é 'verificação'
    elif (re.search(r"\.write_text\(|\.write_bytes\(|open\([^)]*['\"][wa]b?['\"]|sed\s+-i", comando)
          or (".replace(" in comando and "open(" in comando)):
        classes.append("edicao")
        detalhe["editor"] = "script"

    casca = _casca_shell(resto)
    alvos = _alvos_redirecionamento(casca)
    if "edicao" not in classes and alvos:
        for alvo in alvos:
            if alvo.startswith(("/dev/", "/dev/null")) or alvo.startswith("$"):
                continue
            if _eh_rascunho(alvo, comando):
                classes.append("rascunho")
            else:
                classes.append("edicao")
                detalhe.setdefault("editor", "redirecionamento")
                detalhe.setdefault("alvo", alvo)

    leitura = re.sub(r"\bcat\s*>{1,2}", " ", casca)
    if re.search(r"\bpytest\b|\bpy\.test\b|\bunittest\b", casca):
        classes.append("verificacao")
        detalhe["verificacao"] = "pytest"
    elif "edicao" not in classes and re.search(
            r"\bpython3?(?:\s+-\S+)*\s+-\s*<<|\bpython3?\s+-c\b|\bpython3?\s+[\w./-]+\.py\b", casca):
        classes.append("verificacao")
        detalhe["verificacao"] = "repro"
    if re.search(r"\bcompileall\b|\bpy_compile\b|\bast\.parse\b", casca):
        classes.append("sintaxe")
    if re.search(r"git\s+(?:diff|status|stash)\b", casca):
        classes.append("estado")
    if re.search(r"\bsed\s+-n\b|\bcat\b|\bgrep\b|\brg\b|\bls\b|\bfind\b|"
                 r"git\s+(?:grep|log|show|blame|ls-files|rev-parse|remote)\b", leitura):
        classes.append("leitura")
    if not classes:
        classes.append("outro")
    return list(dict.fromkeys(classes)), detalhe


def _resumo_da_verificacao(c: Chamada) -> str:
    """passou | falhou | erro (dependência de teste ausente = ambiente, não modelo)."""
    saida = f"{c.stdout} {json.dumps(c.resposta.get('details') or {}, ensure_ascii=False)}"
    if c.detalhe.get("verificacao") == "pytest" and any(s in saida.lower() for s in FALTA_DEPS):
        return "erro"
    passou, falhou, erros = (re.search(rf"(\d+) {palavra}", saida) for palavra in ("passed", "failed", "error"))
    if passou:
        return "falhou" if (falhou or erros) else "passou"
    # o agente costuma cortar a saída com `| tail -N`: a linha de resumo some,
    # mas as linhas FAILED/ERROR do resumo curto ficam
    if re.search(r"^(FAILED|ERROR) \S+", saida, re.M):
        return "falhou"
    return "passou" if c.ok else "falhou"


def parear_chamadas(entradas: list[dict[str, Any]]) -> list[Chamada]:
    """Casa cada tool_call com a resposta seguinte de mesma ferramenta (FIFO)."""
    chamadas: list[Chamada] = []
    pendentes: dict[str, list[Chamada]] = {}
    for pos, e in enumerate(entradas):
        tipo = e.get("type")
        if tipo == "tool_call":
            args = dict(e.get("args") or {})
            fer = str(e.get("tool") or "")
            if fer == "run_command":
                classes, detalhe = classificar_comando(str(args.get("command", "")))
            elif fer in ("edit_file", "write_file"):
                classes, detalhe = ["edicao"], {"editor": fer, "alvo": args.get("filepath", "")}
            elif fer == "read_file":
                classes, detalhe = ["leitura"], {}
            elif fer == "submit_patch":
                classes, detalhe = ["submit"], {}
            elif fer == "get_status":
                classes, detalhe = ["status"], {}
            elif fer == "run_skill_script":
                classes, detalhe = ["setup"], {"skill": args.get("skill_name", "")}
            else:
                classes, detalhe = ["outra"], {}
            c = Chamada(indice=len(chamadas), entrada=pos, ferramenta=fer, args=args,
                        classes=classes, detalhe=detalhe)
            chamadas.append(c)
            pendentes.setdefault(fer, []).append(c)
        elif tipo == "tool_response":
            nome = str(e.get("tool") or "")
            fila = pendentes.get(nome)
            if not fila:  # trace sem nome na resposta: casa com a única fila pendente
                vivas = [f for f in pendentes.values() if f]
                if len(vivas) != 1:
                    continue
                fila = vivas[0]
            c = fila.pop(0)
            bruto = str(e.get("result") or "")
            try:
                d = json.loads(bruto)
            except (ValueError, TypeError):
                d = None
            if isinstance(d, dict):
                c.resposta = d
                st = str(d.get("status", "")).lower()
                c.ok = st in ("ok", "success")
                c.erro_tipo = str(d.get("error_type") or ("erro" if st == "error" else ""))
                det = d.get("details") if isinstance(d.get("details"), dict) else {}
                c.stdout = str(d.get("stdout") or det.get("stdout") or d.get("content") or d.get("error_message") or "")
            else:
                c.ok = False
                c.erro_tipo = "resposta_nao_json"
                c.stdout = bruto
            if "verificacao" in c.classes:
                c.verificacao = _resumo_da_verificacao(c)
    return chamadas


# -------------------------------------------------------------- patch/gold ---
def arquivos_do_patch(patch: str) -> list[str]:
    return sorted(set(re.findall(r"^\+\+\+ b/(.+)$", patch or "", re.M)))


def linhas_adicionadas(patch: str) -> list[str]:
    saida = []
    for l in (patch or "").splitlines():
        if l.startswith("+") and not l.startswith("+++"):
            limpa = re.sub(r"\s+", " ", l[1:]).strip()
            if limpa:
                saida.append(limpa)
    return saida


def testes_que_falham_no_log(texto: str) -> list[str]:
    """IDs `FAILED tests/x.py::teste` / `ERROR ...` do resumo curto do pytest."""
    return sorted(set(re.findall(r"^(?:FAILED|ERROR) (\S+)", texto or "", re.M)))


def causa_do_fim(erro_harness: str | None, submeteu: bool) -> str:
    e = (erro_harness or "").lower()
    if not e:
        return "submit" if submeteu else "fallback_diff"
    if "sandbox execution error" in e or "evaluation error" in e:
        if any(s in e for s in ("litellm", "apierror", "openaiexception", "connection error",
                                "internalservererror", "ratelimit", "apiconnection", "timed out",
                                "apitimeout", "serviceunavailable")):
            return "erro_api"
        return "crash"
    if "tool call budget" in e:
        return "orcamento_chamadas"
    if "session timeout" in e:
        return "orcamento_tempo"
    if "turns budget" in e or "maximum allowed llm turns" in e:
        return "orcamento_turnos"
    if "without calling submit_patch" in e:
        return "sem_submit"
    if "failed to apply agent patch" in e:
        return "patch_nao_aplicou"
    if "contextwindowexceeded" in e or "context window" in e:
        return "contexto_estourado"
    return "outro"


def desfecho(julgavel: bool | None, veredito: dict[str, Any], patch: str,
             acertou_arquivo: bool, cobertura_f2p: float) -> str:
    if julgavel is False:
        return "injulgavel"
    if veredito.get("erro") and not veredito.get("resolved"):
        return "patch_nao_aplicou" if "aplic" in str(veredito["erro"]) else "erro_juiz"
    if veredito.get("resolved"):
        return "resolvida"
    if not (patch or "").strip():
        return "patch_vazio"
    if veredito.get("regressoes") and cobertura_f2p >= 1.0:
        return "regressao"
    if not acertou_arquivo:
        return "arquivo_errado"
    if 0.0 < cobertura_f2p < 1.0:
        return "parcial"
    return "logica_errada"


def _ler_json(p: Path) -> dict[str, Any] | None:
    try:
        d = json.loads(p.read_text())
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ núcleo ---
def diagnosticar(pasta: Path, *, registro: dict[str, Any] | None = None,
                 calibracao: dict[str, Any] | None = None,
                 api: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Monta o diagnóstico completo de UMA tarefa a partir dos artefatos."""
    resultado = _ler_json(pasta / "resultado.json") or {}
    veredito = _ler_json(pasta / "veredito.json") or {}
    harness = resultado.get("harness") or {}
    ambiente = resultado.get("ambiente") or {}
    entradas = carregar_entradas(pasta)
    chamadas = parear_chamadas(entradas)

    patch, origem_patch = "", ""
    pasta_patches = _subpasta(pasta, "patches")
    if pasta_patches.is_dir():
        for p in sorted(pasta_patches.glob("*.patch")):
            patch, origem_patch = p.read_text(), "harness"
    resgate = next((r for r in (resultado.get("resgates") or []) if r.get("patch")), None)
    if not patch.strip() and resgate and Path(resgate["patch"]).exists():
        patch, origem_patch = Path(resgate["patch"]).read_text(), "resgate"

    gold = (registro or {}).get("patch", "") or ""
    arq_gold, arq_fez = arquivos_do_patch(gold), arquivos_do_patch(patch)
    acertou_arquivo = bool(set(arq_fez) & set(arq_gold))

    # o que DEVE virar = o que o GOLD faz virar (calibração); o que VIROU = o patch do agente
    f2p_gold = set((calibracao or {}).get("fail_to_pass") or [])
    f2p_agente = set(veredito.get("fail_to_pass") or [])
    base = f2p_gold or f2p_agente
    feitos = f2p_gold & f2p_agente if f2p_gold else f2p_agente
    cobertura_f2p = round(len(feitos) / len(base), 2) if base else 0.0
    julgavel = None if calibracao is None else bool(calibracao.get("resolved"))

    # ---------------- comportamento lido da trajetória ----------------
    edicoes = [c for c in chamadas if "edicao" in c.classes]
    edicoes_ok = [c for c in edicoes if c.ok and "NOT APPLIED" not in c.stdout]
    verifs = [c for c in chamadas if "verificacao" in c.classes]
    submits = [c for c in chamadas if "submit" in c.classes]
    submit_i = submits[0].indice if submits else -1
    ultima_edicao = max((c.indice for c in edicoes_ok), default=-1)
    verif_depois = [c for c in verifs if c.indice > ultima_edicao and (submit_i < 0 or c.indice < submit_i)] \
        if ultima_edicao >= 0 else []
    usados = int(harness.get("tool_calls") or 0)
    max_calls = (resultado.get("orcamento") or {}).get("max_tool_calls")
    sem_orcamento = bool(max_calls and usados >= int(max_calls))
    antes_do_fim = [c for c in chamadas if submit_i < 0 or c.indice < submit_i]

    identicas = Counter((c.ferramenta, json.dumps(c.args, sort_keys=True, ensure_ascii=False))
                        for c in chamadas if "setup" not in c.classes)
    erros_ferramenta = Counter(f"{c.ferramenta}:{c.erro_tipo}" for c in chamadas if c.ok is False)

    flags: list[str] = []
    if ultima_edicao >= 0:
        if verif_depois:
            flags.append("verificou_apos_editar")
        elif submits and not sem_orcamento:
            flags.append("gate_violado")           # entregou sem testar, com chamadas sobrando
        else:
            flags.append("sem_verificacao")
    reads = [c for c in chamadas if c.ferramenta == "read_file"]
    if any(c.ok is False for c in reads):
        flags.append("read_file_falhou")
        if any(isinstance(c.args.get(k), str) for c in reads for k in ("start_line", "end_line")):
            flags.append("read_file_com_string")
    if any(c.ferramenta == "write_file" and "traversal" in c.stdout.lower() for c in chamadas):
        flags.append("write_file_fora_do_workspace")
    if any(c.verificacao == "erro" for c in verifs) or ambiente.get("testes", {}).get("estado") in (
            "import_error", "erro_coleta"):
        flags.append("ambiente_testes_quebrados")
    if ambiente.get("import_fiel") is False:
        flags.append("import_nao_fiel")
    if any("rascunho" in c.classes for c in chamadas):
        flags.append("criou_rascunho")
    if any("estado" in c.classes for c in antes_do_fim):
        flags.append("checou_diff_antes_de_submeter")
    if any("git stash" in str(c.args.get("command", "")) for c in chamadas):
        flags.append("investigou_falhas_preexistentes")
    if any("status" in c.classes for c in chamadas):
        flags.append("usou_get_status")
    if len(submits) > 1:
        flags.append("submit_multiplo")
    if sum(identicas.values()) > len(identicas):
        flags.append("repetiu_chamada")
    if len(edicoes_ok) < len(edicoes):
        flags.append("edicao_falhou")
    if any(c.detalhe.get("editor") in ("script", "redirecionamento") for c in edicoes_ok):
        flags.append("editou_por_script")

    # ---------------- harness x juiz ----------------
    fase2 = ""
    pasta_fase2 = _subpasta(pasta, "test_outputs")
    if pasta_fase2.is_dir():
        for p in sorted(pasta_fase2.glob("*.log")):
            fase2 = p.read_text()
    falhas_fase2 = testes_que_falham_no_log(fase2)
    falhas_base = set(ambiente.get("testes", {}).get("falhas_ids") or [])

    # ---------------- nudge / tempo / tokens ----------------
    nudges = sum(1 for e in entradas if e.get("type") == "continuation_nudge")
    uso = [e.get("usage") or {} for e in entradas if e.get("usage")]
    api = api or []
    erros_api = [r for r in api if not (isinstance(r.get("status"), int) and 200 <= r["status"] < 300)]
    final = next((e.get("content") for e in reversed(entradas) if e.get("type") == "final"), "")
    cham = {c.indice: c for c in chamadas}
    primeira_edicao_s = None
    if edicoes_ok:
        primeira_edicao_s = round(float(entradas[edicoes_ok[0].entrada].get("elapsed_s") or 0), 1)

    causa = causa_do_fim(harness.get("error"), bool(submits))
    resolvido_juiz = bool(veredito.get("resolved"))
    resolvido_harness = bool(harness.get("resolved"))
    explicacao_harness = ""
    if not resolvido_harness and resolvido_juiz:
        novas = [t for t in falhas_fase2 if t not in falhas_base] if falhas_base else []
        explicacao_harness = ("exit≠0 só por testes que JÁ falhavam no baseline (artefato de ambiente)"
                              if falhas_fase2 and not novas else
                              "exit≠0 do arquivo de teste inteiro; o juiz compara baseline vs patch")

    return {
        "tarefa": resultado.get("tarefa") or pasta.name,
        "repo": (registro or {}).get("repo", ""),
        # ---- eixo 1: o que o juiz diz do patch ----
        "desfecho": desfecho(julgavel, veredito, patch, acertou_arquivo, cobertura_f2p),
        "resolved_juiz": resolvido_juiz,
        "resolved_harness": resolvido_harness,
        "harness_explicacao": explicacao_harness,
        "julgavel": julgavel,
        "origem_patch": origem_patch or "nenhum",
        "patch_bytes": len(patch),
        "arquivos_fez": arq_fez,
        "arquivos_gold": arq_gold,
        "acertou_arquivo": acertou_arquivo,
        "cobertura_f2p": cobertura_f2p,
        "f2p_feitos": sorted(feitos),
        "f2p_faltando": sorted(base - feitos),
        "regressoes": veredito.get("regressoes") or [],
        "erro_juiz": veredito.get("erro") or "",
        # ---- eixo 2: por que parou ----
        "causa": causa,
        "erro_harness": harness.get("error"),
        "nudges": nudges,
        "tool_calls": usados,
        "max_tool_calls": max_calls,
        "patch_resgatado": origem_patch == "resgate",
        # ---- eixo 3: como se comportou ----
        "flags": flags,
        "verificou_apos_editar": bool(verif_depois),
        "edicoes": len(edicoes),
        "edicoes_ok": len(edicoes_ok),
        "verificacoes": len(verifs),
        "verificacao_pytest": sum(1 for c in verifs if c.detalhe.get("verificacao") == "pytest"),
        "verificacao_repro": sum(1 for c in verifs if c.detalhe.get("verificacao") == "repro"),
        "resultado_ultima_verificacao": verifs[-1].verificacao if verifs else "",
        "editou_na_chamada": edicoes_ok[0].indice + 1 if edicoes_ok else None,
        "chamadas": len(chamadas),
        "por_ferramenta": dict(Counter(c.ferramenta for c in chamadas)),
        "erros_ferramenta": dict(erros_ferramenta),
        "chamadas_repetidas": sum(identicas.values()) - len(identicas),
        "mensagem_final": (final or "")[:600],
        # ---- ambiente ----
        "ambiente": {
            "import_fiel": ambiente.get("import_fiel"),
            "testes_estado": ambiente.get("testes", {}).get("estado"),
            "testes_falham_no_baseline": ambiente.get("testes", {}).get("falhou", 0),
            "testes_modulo_ausente": ambiente.get("testes", {}).get("modulo", ""),
        },
        # ---- custo ----
        "chamadas_api": len(api),
        "erros_api": len(erros_api),
        "tentativas_api": sum(max(int(r.get("tentativa") or 1) - 1, 0) for r in api),
        "latencia_api_s": round(sum(float(r.get("latencia_s") or 0) for r in api), 1),
        "tokens_entrada": sum(int(u.get("prompt_tokens") or 0) for u in uso),
        "tokens_saida": sum(int(u.get("completion_tokens") or 0) for u in uso),
        "segundos_agente": round(float(harness.get("duration_seconds") or 0), 1),
        "primeira_edicao_s": primeira_edicao_s,
        "_chamadas": cham,
    }


def _sem_privado(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if not k.startswith("_")}


# ------------------------------------------------------------- agregação ---
def _taxa(grupo: list[dict[str, Any]]) -> str:
    if not grupo:
        return "—"
    r = sum(1 for d in grupo if d["resolved_juiz"])
    return f"{r}/{len(grupo)} ({100 * r / len(grupo):.0f}%)"


def agregar(diags: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(diags)
    julgaveis = [d for d in diags if d["julgavel"] is not False]
    com_verif = [d for d in julgaveis if d["verificou_apos_editar"]]
    sem_verif = [d for d in julgaveis if d["edicoes"] > 0 and not d["verificou_apos_editar"]]
    flags = Counter(f for d in diags for f in d["flags"])
    res_juiz = sum(1 for d in diags if d["resolved_juiz"])
    return {
        "n": n,
        "julgaveis": len(julgaveis),
        "injulgaveis": sorted(d["tarefa"] for d in diags if d["julgavel"] is False),
        "resolvidas": sorted(d["tarefa"] for d in diags if d["resolved_juiz"]),
        "placar_juiz": f"{res_juiz}/{n}",
        "placar_juiz_julgaveis": f"{res_juiz}/{len(julgaveis)}" if julgaveis else "—",
        "placar_harness": f"{sum(1 for d in diags if d['resolved_harness'])}/{n}",
        "desfechos": dict(Counter(d["desfecho"] for d in diags).most_common()),
        "tarefas_por_desfecho": {k: sorted(d["tarefa"] for d in diags if d["desfecho"] == k)
                                 for k in Counter(d["desfecho"] for d in diags)},
        "causas": dict(Counter(d["causa"] for d in diags).most_common()),
        "flags": dict(flags.most_common()),
        "erros_ferramenta": dict(sum((Counter(d["erros_ferramenta"]) for d in diags), Counter()).most_common()),
        "verificou_vs_nao": {"verificou_apos_editar": _taxa(com_verif),
                             "nao_verificou": _taxa(sem_verif)},
        "harness_vs_juiz_divergentes": sorted(d["tarefa"] for d in diags
                                              if d["resolved_juiz"] != d["resolved_harness"]),
        "chamadas_api": sum(d["chamadas_api"] for d in diags),
        "erros_api": sum(d["erros_api"] for d in diags),
        "tokens_entrada": sum(d["tokens_entrada"] for d in diags),
        "tokens_saida": sum(d["tokens_saida"] for d in diags),
    }


# --------------------------------------------------------- linha do tempo ---
def linha_do_tempo(pasta: Path, largura: int = 220) -> str:
    """A execução em texto plano, para ler sem o HUD colorido do harness."""
    entradas = carregar_entradas(pasta)
    chamadas = parear_chamadas(entradas)
    por_entrada = {c.entrada: c for c in chamadas}
    respondidas: dict[int, Chamada] = {}
    pendentes: dict[str, list[Chamada]] = {}
    for pos, e in enumerate(entradas):
        if e.get("type") == "tool_call":
            c = por_entrada[pos]
            pendentes.setdefault(c.ferramenta, []).append(c)
        elif e.get("type") == "tool_response":
            fila = pendentes.get(str(e.get("tool") or ""))
            if not fila:
                vivas = [f for f in pendentes.values() if f]
                if len(vivas) != 1:
                    continue
                fila = vivas[0]
            respondidas[pos] = fila.pop(0)

    linhas = [f"# {pasta.name}"]
    for pos, e in enumerate(entradas):
        t, dt = e.get("type"), float(e.get("elapsed_s") or 0)
        if t == "tool_call":
            c = por_entrada[pos]
            a = c.args
            s = str(a.get("command") or a.get("filepath") or a.get("skill_name") or json.dumps(a, ensure_ascii=False))
            s = " ⏎ ".join(l for l in s.splitlines() if l.strip())
            linhas.append(f"\n[{dt:6.1f}s] #{c.indice + 1} {c.ferramenta} ({'+'.join(c.classes)}): {s[:largura]}")
        elif t == "tool_response":
            c = respondidas.get(pos)
            if c is None:
                continue
            marca = "OK " if c.ok else "ERR"
            corpo = " ⏎ ".join(l for l in c.stdout.strip().splitlines() if l.strip())[:largura]
            linhas.append(f"[{dt:6.1f}s]   -> {marca} {c.erro_tipo or ''} {c.verificacao or ''} :: {corpo}")
        elif t == "thinking":
            linhas.append(f"[{dt:6.1f}s] (pensou {len(str(e.get('content') or ''))} chars)")
        elif t == "text":
            linhas.append(f"[{dt:6.1f}s] disse: {str(e.get('content') or '')[:largura]}")
        elif t == "final":
            linhas.append(f"[{dt:6.1f}s] FINAL: {str(e.get('content') or '')[:1200]}")
        elif t == "continuation_nudge":
            linhas.append(f"[{dt:6.1f}s] >>> NUDGE do harness: {str(e.get('content') or '')[:160]}")
    return "\n".join(linhas) + "\n"
