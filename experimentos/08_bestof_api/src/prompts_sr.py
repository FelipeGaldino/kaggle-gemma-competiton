"""SEARCH/REPLACE -> unified diff com numeros de linha calculados por maquina
(fase 3, docs/DESIGN_FASE3.md).

O modelo NAO escreve diff (erra numeros de linha sistematicamente — fase 2
provou: 0/3 com reward 0.10 "nao aplicou"). Ele responde com blocos estilo
aider:

    caminho/arquivo.py
    <<<<<<< SEARCH
    (linhas EXATAS copiadas do codigo real, que esta no prompt)
    =======
    (substituicao)
    >>>>>>> REPLACE

O conversor localiza o SEARCH no conteudo REAL do snapshot, aplica a troca e
gera o diff via difflib — os cabecalhos @@ sauem calculados, nao adivinhados.
"""
from __future__ import annotations

import difflib

M_SEARCH = "<<<<<<< SEARCH"
M_DIV = "======="
M_REPLACE = ">>>>>>> REPLACE"


def parsear_blocos(resposta: str) -> list[dict]:
    """Extrai blocos {caminho, search, replace}. Bloco sem linha de caminho
    propria herda o caminho do bloco anterior. Resposta sem blocos -> []."""
    blocos: list[dict] = []
    estado: str | None = None
    caminho_atual: str | None = None
    ultimo_nao_vazio = ""
    search: list[str] = []
    replace: list[str] = []

    for linha in resposta.splitlines():
        if linha.startswith(M_SEARCH):
            caminho = None
            cand = ultimo_nao_vazio.strip()
            if cand and ("/" in cand or cand.endswith(".py")):
                caminho = cand
            if caminho:
                caminho_atual = caminho
            search, replace = [], []
            estado = "search"
            continue
        if estado == "search" and linha.strip() == M_DIV:
            estado = "replace"
            continue
        if estado == "replace" and linha.startswith(M_REPLACE):
            blocos.append({
                "caminho": caminho_atual,
                "search": "\n".join(search) + ("\n" if search else ""),
                "replace": "\n".join(replace) + ("\n" if replace else ""),
            })
            estado = None
            ultimo_nao_vazio = ""
            continue
        if estado == "search":
            search.append(linha)
        elif estado == "replace":
            replace.append(linha)
        elif linha.strip():
            ultimo_nao_vazio = linha
    return blocos


def _aplicar_sr(old: str, search: str, replace: str) -> str | None:
    """Troca a 1a ocorrencia do SEARCH em old. 1) substring exata;
    2) linha a linha ignorando espacos das pontas. Nao achou -> None."""
    if not search.strip():
        return None
    if search in old:
        return old.replace(search, replace, 1)
    linhas_old = old.splitlines()
    linhas_busca = search.splitlines()
    n = len(linhas_busca)
    if n == 0:
        return None
    alvo = [l.strip() for l in linhas_busca]
    for i in range(len(linhas_old) - n + 1):
        if [l.strip() for l in linhas_old[i:i + n]] == alvo:
            novas = linhas_old[:i] + replace.splitlines() + linhas_old[i + n:]
            resultado = "\n".join(novas)
            if old.endswith("\n"):
                resultado += "\n"
            return resultado
    return None


def _caminho_limpo(caminho: str) -> str:
    return caminho.lstrip("./")


def _achar_arquivo(conteudos: dict[str, str], caminho: str) -> str | None:
    """O snapshot guarda './src/x.py'; o modelo escreve 'src/x.py' — mesma
    coisa. Tenta o caminho tal qual, com './' na frente, e sem './'."""
    if caminho in conteudos:
        return caminho
    com_ponto = "./" + caminho
    if com_ponto in conteudos:
        return com_ponto
    sem_ponto = caminho.lstrip("./")
    for chave in conteudos:
        if chave.lstrip("./") == sem_ponto:
            return chave
    return None


PROMPT_SR = (
    "You are an expert software engineer. You receive a bug report and the CURRENT code "
    "of the repository. Fix the bug by editing the code with SEARCH/REPLACE blocks, in "
    "EXACTLY this format:\n\n"
    "path/to/file.py\n"
    "<<<<<<< SEARCH\n"
    "(exact lines copied verbatim from the current code)\n"
    "=======\n"
    "(replacement lines)\n"
    ">>>>>>> REPLACE\n\n"
    "Rules: SEARCH must be copied VERBATIM from the code shown in the context (enough "
    "surrounding lines to be unique). Never invent line numbers or diff headers. "
    "No explanations, no markdown fences — only the blocks."
)


def montar_mensagens_sr(problem: str, contexto: str = "") -> list[dict]:
    """System de SR + usuario com problema e (opcional) codigo do repo."""
    usuario = f"Bug report:\n{problem}\n"
    if contexto:
        usuario += f"\nCurrent repository code (context):\n{contexto}\n"
    return [
        {"role": "system", "content": PROMPT_SR},
        {"role": "user", "content": usuario},
    ]


def sr_para_diff(arquivos: dict[str, str], resposta: str) -> str:
    """Converte blocos SEARCH/REPLACE em unified diff. Regras
    (docs/DESIGN_FASE3.md): bloco com arquivo desconhecido ou SEARCH nao
    encontrado -> descartado; blocos no mesmo arquivo acumulam e viram UM
    unico diff (original vs estado final) — git apply odeio secoes repetidas
    para o mesmo arquivo; nenhum bloco aplicado -> ''."""
    blocos = parsear_blocos(resposta)
    finais: dict[str, str] = {}
    originais: dict[str, str] = {}
    ordem: list[str] = []
    for bloco in blocos:
        chave = _achar_arquivo(arquivos, bloco["caminho"]) if bloco["caminho"] else None
        if chave is None:
            continue
        base = finais.get(chave, arquivos[chave])
        novo = _aplicar_sr(base, bloco["search"], bloco["replace"])
        if novo is None or novo == base:
            continue
        if chave not in finais:
            ordem.append(chave)
            originais[chave] = arquivos[chave]
        finais[chave] = novo  # proximo bloco do mesmo arquivo ve o estado novo

    partes: list[str] = []
    for chave in ordem:
        limpo = _caminho_limpo(chave)
        cab = f"diff --git a/{limpo} b/{limpo}\n"
        hunks = difflib.unified_diff(
            originais[chave].splitlines(keepends=True),
            finais[chave].splitlines(keepends=True),
            fromfile=f"a/{limpo}",
            tofile=f"b/{limpo}",
        )
        partes.append(cab + "".join(hunks).rstrip("\n") + "\n")
    return "\n".join(partes)
