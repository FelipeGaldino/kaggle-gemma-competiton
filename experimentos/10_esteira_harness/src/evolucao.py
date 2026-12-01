#!/usr/bin/env python3
"""Evolução dos prompts DURANTE a execução (--evoluir): a esteira vira treinadora.

Depois de cada tarefa julgada, a esteira mostra ao MODELO os prompts atuais
+ os diagnósticos acumulados do painel (desfecho, causa, flags, erros de
ferramenta) e pergunta: vale reescrever algum prompt? A resposta vem em JSON
estrito, passa por validação e é aplicada na CÓPIA da variante que vive
DENTRO da pasta da execução (`<exec>/variante/`). Como cada tarefa compila a
submissão num processo novo e os prompts são lidos do disco na compilação
(`!include prompts/system.md`), as tarefas seguintes nascem com a geração
mais recente.

Por que numa cópia: a variante original (ex.: gate/variantes/v8) é artefato
compartilhado — uma execução com evolução NUNCA a altera.

Garantias (cada uma é um risco real):

  só o permitido     padrão: só `prompts/` muda. Com `--evoluir-skills`, também
                     `skills/` (scripts validados por ast) e skills NOVAS —
                     mas o `agent.yaml` é editado só por este código (registro
                     da skill), e eval_config/budget nunca mudam
  sem overfit       a instrução proíbe citar tarefa/repo/issue/símbolo; o
                    alvo são padrões que se REPETEM entre tarefas
  sem inchaço       arquivo novo ≤ 2x o atual (+ folga); total de `prompts/`
                    ≤ 1,5x o gen 0 + folga — contexto também é orçamento
  atômico           `os.replace` por arquivo: quem está compilando vê o
                    arquivo velho INTEIRO ou o novo INTEIRO
  rastreável        cada tarefa grava `evolucao.json` + `prompts_usados/`
                    (o texto EXATO que o agente viu); cada geração é
                    arquivada em `evolucao/gen_N/`; `evolucao.jsonl` registra
                    decisão, justificativa e tarefas que a motivaram
  economia          sem falha nova desde a última geração, o modelo nem é
                    chamado (`--evoluir-sempre` força o contrário)

Importante: no harness oficial do Kaggle não há canal de estado entre tarefas
— cada tarefa roda a MESMA submissão. Esta evolução é um otimizador LOCAL:
o artefato que vai pro Kaggle é a ÚLTIMA geração, congelada
(`<exec>/variante/`, copiada para a variante final após o painel).
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import tempfile
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

FOLGA_ARQUIVO = 2000        # chars além de 2x o tamanho atual do arquivo
FATOR_TOTAL = 1.5           # total de prompts/ vs o total do gen 0...
FOLGA_TOTAL = 4000          # ...com folga absoluta (gen 0 pequeno não trava o conjunto)
MIN_MUDANCA = 40            # conteúdo novo menor que isso é ruído
MAX_DIAGS = 30              # diagnósticos enviados ao modelo (mais recentes)

# ---- skills (com --evoluir-skills) ----
RE_KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")   # a mesma regra do ADK
MAX_SKILLS = 6              # total de skills na submissão (hoje: 2)
MAX_SKILL_BYTES = 200_000   # por skill nova (o compilador aceita 50 MiB)
MAX_ARQUIVOS_SKILL_NOVA = 3 # SKILL.md + até 2 scripts por geração

INSTRUCAO = """You are a prompt engineer improving the instruction files of a SWE agent \
that fixes real GitHub issues in a sandbox (tools: run_command, read_file, edit_file, \
write_file, get_status, submit_patch; about 30 tool calls and 7 minutes per task; \
graded by hidden tests).

You receive: the agent's current prompt files, machine diagnostics from an \
evaluation panel (per task: outcome, stop cause, behavior flags, tool errors, \
budget use, final message) and the history of previous prompt generations.

Hard rules for your edits:
- Target RECURRING failure patterns visible ACROSS tasks. Generalize: NEVER mention \
task ids, repo names, issue texts, file paths or symbols taken from the diagnostics \
inside the new prompts.
- Preserve every hard rule already present (never modify tests, offline, submit \
early, tool hygiene). Budget numbers stay EXACTLY as written.
- Targeted edits beat rewrites: keep each file's structure, tone and English.
- Length budget: each changed file at most 2x its current length. Removing \
redundancy is a win. Do not pad.
- If the evidence does not show a recurring, fixable pattern, propose no changes.

Answer with STRICT JSON only, no markdown fence:
{"changes": [{"file": "<existing prompt file name>", "content": "<full new content>"}], \
"rationale": "<at most 3 short sentences>"}
Use "changes": [] when no change is warranted."""

INSTRUCAO_SKILLS = """
Skills scope (only when the run enables it — these files are CODE executed in the task sandbox):
- "skill_updates": [{"path": "<existing file under skills/>", "content": "<full new content>"}] — \
update EXISTING scripts (*.py) or docs (*.md) of the current skills. Path relative to the \
submission root, e.g. "skills/robust-edit/scripts/setup.py".
- "new_skills": create AT MOST ONE new skill per answer: \
{"name": "<kebab-case-name>", "files": [{"path": "SKILL.md", "content": "..."}, \
{"path": "scripts/<tool>.py", "content": "..."}], "usage": "<one short sentence for the system \
prompt telling the agent when and how to call it>"}. SKILL.md MUST start with a frontmatter block \
(--- name: <same kebab name> / description: ... ---). Scripts are plain stdlib-only Python, run \
inside the offline task sandbox, no network, no third-party imports.
- Prefer fixing a bug or sharpening the SKILL.md instructions of an existing skill over creating \
a new one. A new skill must serve a RECURRING mechanical need (a reusable tool script), never \
per-task logic.
- JSON answer shape: {"changes": [...], "skill_updates": [...], "new_skills": [...], \
"rationale": "..."} — omit empty lists."""


# ------------------------------------------------------------- variante ---
def copiar_variante(origem: Path, destino: Path) -> Path:
    if destino.exists():
        shutil.rmtree(destino)
    shutil.copytree(origem, destino)
    return destino


def pasta_prompts(pasta_exec: Path) -> Path:
    return pasta_exec / "variante" / "prompts"


def preparar(pasta_exec: Path, origem_variante: Path) -> Path:
    """Copia a variante pra dentro da execução e arquiva o gen 0 (uma vez)."""
    pasta_var = copiar_variante(origem_variante, pasta_exec / "variante")
    if not (pasta_exec / "evolucao" / "gen_0").exists():
        arquivar_gen(pasta_exec, 0)
    return pasta_var


def arquivar_gen(pasta_exec: Path, gen: int) -> Path:
    destino = pasta_exec / "evolucao" / f"gen_{gen}" / "prompts"
    if not destino.exists():
        shutil.copytree(pasta_prompts(pasta_exec), destino)
    return destino


def historico(pasta_exec: Path) -> list[dict[str, Any]]:
    arquivo = pasta_exec / "evolucao.jsonl"
    if not arquivo.exists():
        return []
    saida: list[dict[str, Any]] = []
    for linha in arquivo.read_text().splitlines():
        try:
            saida.append(json.loads(linha))
        except ValueError:
            continue
    return saida


def gen_atual(pasta_exec: Path) -> int:
    eventos = historico(pasta_exec)
    return int(eventos[-1].get("gen") or 0) if eventos else 0


def registrar_tarefa(pasta_t: Path, gen: int, prompts_origem: Path) -> None:
    """Proveniência: qual geração a tarefa viu e o texto EXATO dos prompts."""
    destino = pasta_t / "prompts_usados"
    if prompts_origem.is_dir() and not destino.exists():
        shutil.copytree(prompts_origem, destino)
    (pasta_t / "evolucao.json").write_text(json.dumps({"gen": gen}))


# ---------------------------------------------------------- diagnóstico ---
def coletar_diagnosticos(pasta_exec: Path) -> list[dict[str, Any]]:
    """Um por tarefa julgada, do mais antigo ao mais recente (mtime)."""
    arquivos = sorted(pasta_exec.glob("r*/*/diagnostico.json"),
                      key=lambda p: p.stat().st_mtime)
    diags: list[dict[str, Any]] = []
    for arquivo in arquivos:
        try:
            d = json.loads(arquivo.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("tarefa"):
            diags.append(d)
    return diags[-MAX_DIAGS:]


def _projecao_diag(d: dict[str, Any]) -> dict[str, Any]:
    """O que o modelo precisa ver por tarefa — compacto e sem patch/issue."""
    feitos = len(d.get("f2p_feitos") or [])
    total = feitos + len(d.get("f2p_faltando") or [])
    return {"tarefa": d.get("tarefa"), "desfecho": d.get("desfecho"), "causa": d.get("causa"),
            "flags": d.get("flags"), "chamadas": f"{d.get('tool_calls')}/{d.get('max_tool_calls') or '?'}",
            "editou_na_chamada": d.get("editou_na_chamada"),
            "verificou_apos_editar": d.get("verificou_apos_editar"),
            "erros_ferramenta": d.get("erros_ferramenta"),
            "f2p": f"{feitos}/{total}" if total else None,
            "mensagem_final": (d.get("mensagem_final") or "")[:220]}


# --------------------------------------------------------------- modelo ---
def chamar_via_proxy(base_url: str, corpo: dict[str, Any], timeout: int = 300) -> dict[str, Any]:
    """Passa pelo proxy da esteira: herda retry, disjuntor e o log em api.jsonl."""
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions", data=json.dumps(corpo).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer esteira"},
        method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def _extrair_json(texto: str) -> dict[str, Any] | None:
    inicio, fim = texto.find("{"), texto.rfind("}")
    if inicio < 0 or fim <= inicio:
        return None
    try:
        dados = json.loads(texto[inicio:fim + 1])
    except ValueError:
        return None
    return dados if isinstance(dados, dict) else None


def _inventario_skills(pasta_var: Path) -> str:
    """O que o modelo precisa saber das skills atuais: nome, descrição, scripts."""
    base = pasta_var / "skills"
    if not base.is_dir():
        return "none"
    itens = []
    for dir_skill in sorted(p for p in base.iterdir() if p.is_dir()):
        md = dir_skill / "SKILL.md"
        if not md.is_file():
            continue
        desc = ""
        for linha in md.read_text(errors="replace").splitlines():
            if linha.startswith("description:"):
                desc = linha[len("description:"):].strip()[:160]
                break
        scripts = sorted(str(p.relative_to(dir_skill))
                         for p in (dir_skill / "scripts").glob("*.py")) if (dir_skill / "scripts").is_dir() else []
        itens.append({"name": dir_skill.name, "description": desc, "scripts": scripts})
    return json.dumps(itens, ensure_ascii=False, indent=1)


def _contexto(pp: Path, diags: list[dict[str, Any]], eventos: list[dict[str, Any]],
              pendentes: list[dict[str, Any]], pasta_var: Path | None = None) -> str:
    partes = ["## Current prompt files"]
    for nome, conteudo in _prompts_atuais(pp).items():
        partes += [f"### prompts/{nome}", conteudo]
    if pasta_var is not None:
        partes += ["", "## Current skills", _inventario_skills(pasta_var)]
    partes += ["", "## Diagnostics (oldest first, newest last)",
               json.dumps([_projecao_diag(d) for d in diags], ensure_ascii=False, indent=1)]
    partes += ["", "## Previous prompt generations",
               json.dumps([{"gen": e.get("gen"), "files": e.get("arquivos"),
                            "motivated_by": e.get("tarefas_motivadoras"),
                            "rationale": e.get("justificativa")} for e in eventos] or "none",
                          ensure_ascii=False)]
    if pendentes:
        partes += ["", "## Failing tasks that no prompt generation has addressed yet",
                   ", ".join(f"{d['tarefa']} ({d.get('desfecho')}/{d.get('causa')})"
                             for d in pendentes)]
    return "\n".join(partes)


def _pedir(pp: Path, diags: list[dict[str, Any]], eventos: list[dict[str, Any]],
           pendentes: list[dict[str, Any]], base_proxy: str, modelo: str,
           pasta_var: Path | None = None) -> dict[str, Any] | None:
    instrucao = INSTRUCAO + (INSTRUCAO_SKILLS if pasta_var is not None else "")
    corpo = {"model": modelo, "temperature": 0.2, "max_tokens": 16384,
             "messages": [{"role": "system", "content": instrucao},
                          {"role": "user", "content": _contexto(pp, diags, eventos, pendentes, pasta_var)}]}
    try:
        dados = chamar_via_proxy(base_proxy, corpo)
    except Exception:  # noqa: BLE001 — API caiu: segue com os prompts atuais
        return None
    try:
        texto = dados["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        return None
    return _extrair_json(texto)


# ------------------------------------------------------------ validação ---
def _prompts_atuais(pp: Path) -> dict[str, str]:
    return {p.name: p.read_text() for p in sorted(pp.glob("*.md"))}


def _total_gen0(pasta_exec: Path, pp: Path) -> int:
    snap = pasta_exec / "evolucao" / "gen_0" / "prompts"
    origem = snap if snap.is_dir() else pp
    return sum(len(p.read_text()) for p in origem.glob("*.md"))


def _adk_aceita(dir_skill: Path) -> str | None:
    """Valida com o CARREGADOR do compilador oficial (google.adk). Ele exige
    frontmatter kebab-case, `name` == nome do DIRETÓRIO e campos completos —
    é exatamente o que faria a submissão não compilar no Kaggle. None = ok."""
    try:
        from google.adk.skills import load_skill_from_dir
    except ImportError:
        return None                      # sem ADK no processo: fica no gate do ast
    try:
        load_skill_from_dir(dir_skill)
    except Exception as exc:  # noqa: BLE001
        return f"ADK recusou: {type(exc).__name__}: {str(exc)[:140]}"
    return None


def _validar_skill_nova(pasta_var: Path, s: Any, motivos: list[str]) -> dict[str, Any] | None:
    """Nome kebab, SKILL.md com frontmatter casando, scripts .py que PARSEM."""
    rotulo = s.get("name") if isinstance(s, dict) else "?"
    if not isinstance(s, dict) or not isinstance(rotulo, str) or not RE_KEBAB.match(rotulo):
        motivos.append(f"skill {rotulo!r}: nome precisa ser kebab-case")
        return None
    if (pasta_var / "skills" / rotulo).exists():
        motivos.append(f"skill {rotulo!r}: já existe")
        return None
    n_skills = len([p for p in (pasta_var / "skills").glob("*") if p.is_dir()]) if (pasta_var / "skills").is_dir() else 0
    if n_skills + 1 > MAX_SKILLS:
        motivos.append(f"skill {rotulo!r}: excederia {MAX_SKILLS} skills")
        return None
    arquivos = s.get("files") or []
    if not isinstance(arquivos, list) or not (1 <= len(arquivos) <= MAX_ARQUIVOS_SKILL_NOVA):
        motivos.append(f"skill {rotulo!r}: 1 a {MAX_ARQUIVOS_SKILL_NOVA} arquivos")
        return None
    limpos: dict[str, str] = {}
    for a in arquivos:
        if not isinstance(a, dict):
            motivos.append(f"skill {rotulo!r}: arquivo não é objeto")
            continue
        caminho, conteudo = a.get("path"), a.get("content")
        if not isinstance(caminho, str) or not isinstance(conteudo, str) or not conteudo.strip():
            motivos.append(f"skill {rotulo!r}: {caminho!r} sem conteúdo")
            continue
        p = Path(caminho)
        valido = (caminho == "SKILL.md"
                  or (len(p.parts) == 2 and p.parts[0] == "scripts" and p.suffix == ".py"))
        if p.is_absolute() or ".." in p.parts or not valido:
            motivos.append(f"skill {rotulo!r}: {caminho!r} fora do padrão (SKILL.md ou scripts/*.py)")
            continue
        if len(conteudo.encode()) > MAX_SKILL_BYTES:
            motivos.append(f"skill {rotulo!r}: {caminho!r} passa de {MAX_SKILL_BYTES} bytes")
            continue
        if p.suffix == ".py":
            try:
                ast.parse(conteudo)
            except SyntaxError as exc:
                motivos.append(f"skill {rotulo!r}: {caminho!r} não compila (linha {exc.lineno})")
                continue
        limpos[caminho] = conteudo
    if "SKILL.md" not in limpos:
        motivos.append(f"skill {rotulo!r}: SKILL.md é obrigatório")
        return None
    if not re.search(rf"^name:\s*{re.escape(rotulo)}\s*$", limpos["SKILL.md"], re.M):
        motivos.append(f"skill {rotulo!r}: frontmatter `name:` tem que casar com o nome")
        return None
    if not any(c.startswith("scripts/") for c in limpos):
        motivos.append(f"skill {rotulo!r}: precisa de ao menos um scripts/*.py")
        return None
    usage = s.get("usage")
    if not isinstance(usage, str) or not usage.strip():
        motivos.append(f"skill {rotulo!r}: `usage` (instrução curta pro system.md) é obrigatório")
        return None
    # gate final: o carregador do compilador oficial tem que aceitar
    com_teste = Path(tempfile.mkdtemp(prefix="evolucao_skill_")) / rotulo
    com_teste.mkdir(parents=True)
    for caminho, conteudo in limpos.items():
        alvo = com_teste / caminho
        alvo.parent.mkdir(parents=True, exist_ok=True)
        alvo.write_text(conteudo)
    erro = _adk_aceita(com_teste)
    shutil.rmtree(com_teste.parent, ignore_errors=True)
    if erro:
        motivos.append(f"skill {rotulo!r}: {erro}")
        return None
    return {"name": rotulo, "files": limpos, "usage": usage.strip()[:600]}


def _validar_skill_updates(pasta_var: Path, updates: Any, motivos: list[str]) -> dict[str, str]:
    """Só arquivos que JÁ existem sob skills/; .py precisa parsear."""
    base = (pasta_var / "skills").resolve()
    aceitos: dict[str, str] = {}
    for u in updates or []:
        if not isinstance(u, dict):
            motivos.append("skill_update não é objeto")
            continue
        caminho, conteudo = u.get("path"), u.get("content")
        if not isinstance(caminho, str) or not isinstance(conteudo, str) or not conteudo.strip():
            motivos.append(f"skill_update {caminho!r}: sem conteúdo")
            continue
        alvo = (pasta_var / caminho).resolve()
        if not alvo.is_relative_to(base) or not alvo.is_file():
            motivos.append(f"skill_update {caminho!r}: não é arquivo existente sob skills/")
            continue
        if alvo.suffix == ".py":
            try:
                ast.parse(conteudo)
            except SyntaxError as exc:
                motivos.append(f"skill_update {caminho!r}: não compila (linha {exc.lineno})")
                continue
        elif alvo.suffix != ".md":
            motivos.append(f"skill_update {caminho!r}: só .py ou .md")
            continue
        aceitos[caminho] = conteudo
    return aceitos


def validar(pasta_var: Path, proposta: dict[str, Any], total_gen0: int,
            com_skills: bool = False) -> dict[str, Any]:
    """-> {prompts, skill_updates, novas_skills, motivo}. Tudo que não pode
    entrar é descartado com o motivo; se nada sobrar, não há evolução."""
    pp = pasta_var / "prompts"
    atuais = _prompts_atuais(pp)
    mudancas: dict[str, str] = {}
    motivos: list[str] = []
    for c in proposta.get("changes") or []:
        if not isinstance(c, dict):
            motivos.append("entrada não é um objeto")
            continue
        nome, conteudo = c.get("file"), c.get("content")
        rotulo = nome if isinstance(nome, str) else "?"
        if isinstance(nome, str) and nome.startswith("prompts/"):
            nome = nome[len("prompts/"):]   # o contexto mostra prompts/system.md
        if not isinstance(nome, str) or not isinstance(conteudo, str) or not conteudo.strip():
            motivos.append(f"{rotulo}: conteúdo vazio")
            continue
        if nome not in atuais:
            motivos.append(f"{rotulo}: não é um prompt existente (só prompts/*.md)")
            continue
        if len(conteudo) < MIN_MUDANCA:
            motivos.append(f"{rotulo}: conteúdo novo pequeno demais")
            continue
        teto = len(atuais[nome]) * 2 + FOLGA_ARQUIVO
        if len(conteudo) > teto:
            motivos.append(f"{rotulo}: inchaço ({len(conteudo)} chars > teto {teto})")
            continue
        mudancas[nome] = conteudo

    skill_updates: dict[str, str] = {}
    novas: list[dict[str, Any]] = []
    if com_skills:
        skill_updates = _validar_skill_updates(pasta_var, proposta.get("skill_updates"), motivos)
        novas_raw = proposta.get("new_skills") or []
        for s in novas_raw[:1]:          # no máximo UMA skill nova por geração
            nova = _validar_skill_nova(pasta_var, s, motivos)
            if nova:
                novas.append(nova)

    total = sum(len(mudancas.get(n, s)) for n, s in atuais.items())
    total += sum(len(n["usage"]) + 24 for n in novas)   # o que o usage vai somar ao system.md
    teto = total_gen0 * FATOR_TOTAL + FOLGA_TOTAL
    if total > teto:
        motivos.append(f"inchaço do conjunto ({total} chars > teto {teto})")
        mudancas, novas = {}, []          # o conjunto inteiro estourou: nada entra
    return {"prompts": mudancas, "skill_updates": skill_updates, "novas_skills": novas,
            "motivo": "; ".join(motivos)}


# --------------------------------------------------------------- aplicar ---
def _registrar_skill(pasta_var: Path, nome: str) -> None:
    """Acrescenta `skills/<nome>` na lista `skills:` do agent.yaml (o modelo
    NUNCA edita o agent.yaml — só este código, com escrita atômica)."""
    yaml = pasta_var / "agent.yaml"
    linhas = yaml.read_text().splitlines()
    try:
        i_skills = next(i for i, l in enumerate(linhas) if re.match(r"^skills:\s*$", l))
    except StopIteration:
        linhas += ["", "skills:", f"  - skills/{nome}"]
    else:
        fim = i_skills + 1
        while fim < len(linhas) and re.match(r"^\s+- ", linhas[fim]):
            fim += 1
        linhas.insert(fim, f"  - skills/{nome}")
    tmp = yaml.parent / f".{yaml.name}.tmp"
    tmp.write_text("\n".join(linhas) + "\n")
    os.replace(tmp, yaml)


def _anunciar_skill(pp: Path, nome: str, usage: str) -> None:
    """Uma instrução curta no system.md: quando e como chamar a skill nova."""
    system = pp / "system.md"
    system.write_text(system.read_text().rstrip() + f"\n\n## Skill {nome}\n{usage}\n")


def aplicar(pasta_exec: Path, mudancas: dict[str, str], justificativa: str,
            tarefas_motivadoras: list[str], *, skill_updates: dict[str, str] | None = None,
            nova_skill: dict[str, Any] | None = None) -> dict[str, Any]:
    pasta_var = pasta_exec / "variante"
    pp = pasta_prompts(pasta_exec)
    antes = {n: (pp / n).read_text() for n in mudancas}
    for nome, conteudo in mudancas.items():
        tmp = pp / f".{nome}.tmp"
        tmp.write_text(conteudo)
        os.replace(tmp, pp / nome)
    if skill_updates:
        for caminho, conteudo in skill_updates.items():
            alvo = pasta_var / caminho
            tmp = alvo.parent / f".{alvo.name}.tmp"
            tmp.write_text(conteudo)
            os.replace(tmp, alvo)
    if nova_skill:
        dir_nova = pasta_var / "skills" / nova_skill["name"]
        dir_nova.mkdir(parents=True)     # validar garantiu que não existe
        for caminho, conteudo in nova_skill["files"].items():
            alvo = dir_nova / caminho
            alvo.parent.mkdir(parents=True, exist_ok=True)
            alvo.write_text(conteudo)
        _registrar_skill(pasta_var, nova_skill["name"])
        _anunciar_skill(pp, nova_skill["name"], nova_skill["usage"])
    gen = gen_atual(pasta_exec) + 1
    arquivar_gen(pasta_exec, gen)
    evento = {"gen": gen, "quando": datetime.now().isoformat(timespec="seconds"),
              "arquivos": sorted(mudancas),
              "skill_updates": sorted(skill_updates or {}),
              "skills_novas": [nova_skill["name"]] if nova_skill else [],
              "bytes_antes": {n: len(s) for n, s in antes.items()},
              "bytes_depois": {n: len(s) for n, s in mudancas.items()},
              "tarefas_motivadoras": tarefas_motivadoras,
              "justificativa": justificativa[:400]}
    with (pasta_exec / "evolucao.jsonl").open("a") as arq:
        arq.write(json.dumps(evento, ensure_ascii=False) + "\n")
    return evento


def talvez_evoluir(pasta_exec: Path, *, base_proxy: str, modelo: str,
                   sempre: bool = False, com_skills: bool = False, log=None) -> dict[str, Any] | None:
    """O gancho da esteira: decide, pede, valida e aplica — ou não faz nada."""
    pasta_var = pasta_exec / "variante"
    pp = pasta_prompts(pasta_exec)
    if not pp.is_dir():
        return None
    diags = coletar_diagnosticos(pasta_exec)
    if not diags:
        return None
    consumidas = {t for e in historico(pasta_exec) for t in e.get("tarefas_motivadoras") or []}
    falhas = [d for d in diags if d.get("julgavel") is not False and not d.get("resolved_juiz")]
    pendentes = [d for d in falhas if d["tarefa"] not in consumidas]
    if not pendentes and not sempre:
        return None                      # nada de novo pra aprender: nem chama
    proposta = _pedir(pp, diags, historico(pasta_exec), pendentes, base_proxy, modelo,
                      pasta_var=pasta_var if com_skills else None)
    if proposta is None:
        return None
    r = validar(pasta_var, proposta, _total_gen0(pasta_exec, pp), com_skills=com_skills)
    mudancas, skill_updates, novas = r["prompts"], r["skill_updates"], r["novas_skills"]
    if not mudancas and not skill_updates and not novas:
        if log:
            log(f"    (evolução: o modelo não propôs nada aplicável — {r['motivo']})")
        return None
    motivadoras = [d["tarefa"] for d in pendentes] or [diags[-1]["tarefa"]]
    return aplicar(pasta_exec, mudancas, proposta.get("rationale") or "", motivadoras,
                   skill_updates=skill_updates or None,
                   nova_skill=novas[0] if novas else None)
