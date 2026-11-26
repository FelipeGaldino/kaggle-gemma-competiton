"""Utilitários puros do treino GRPO (experimento 07) — só stdlib, sem torch.

Tudo aqui é testável no Mac sem GPU; o treino (scripts/treinar_grpo.py)
importa este módulo tanto no repo quanto no bundle flat do Colab.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROMPT_TEMPLATE = "{prompt}\n\nRespond with ONLY the git diff patch that fixes the bug. Do not explain."
INSTRUCAO_PATCH = (
    "You are an expert software engineer. You receive a bug report from a Python repository. "
    "Respond with ONLY the git diff patch that fixes the bug, starting with 'diff --git'. "
    "No explanations, no commentary, no markdown fences."
)


def montar_mensagens(problem: str) -> list:
    """Formato conversacional (system+user) para modelos de instrução: o
    Gemma-4-it respondia conversando a um prompt cru e nunca emitia git diff
    (reward 0 em todos os rollouts do smoke na L4)."""
    return [
        {"role": "system", "content": INSTRUCAO_PATCH},
        {"role": "user", "content": problem},
    ]


def montar_prompt(problem: str) -> str:
    return PROMPT_TEMPLATE.format(prompt=problem)


def id_da_tarefa(r: dict) -> str:
    """ID da tarefa em qualquer schema: tarefas_prompts.jsonl usa `task_id`;
    tasks.jsonl (dados públicos, base do bundle do smoke) usa `instance_id`."""
    return r.get("task_id") or r.get("instance_id") or ""


def kws_validos(d: dict, assinatura) -> dict:
    """Filtra kwargs para só passar os que a assinatura aceita — o Colab roda
    TRL novo demais para o script: max_prompt_length saiu do GRPOConfig."""
    return {k: v for k, v in d.items() if k in assinatura}


def extrair_patch(texto: str) -> str:
    """Do 1º `diff --git` até o fim do texto (o regex antigo truncava na 1ª
    linha em branco e quebrava patch multi-arquivo). "" se não tem diff."""
    idx = texto.find("diff --git")
    if idx < 0:
        return ""
    return texto[idx:].strip()


def texto_de_completion(c) -> str:
    """Normaliza uma completion do TRL para texto puro.

    Dataset texto (o nosso) entrega str; dataset chat entrega lista de
    mensagens — nesse caso vale o conteúdo do último turno.
    """
    if isinstance(c, str):
        return c
    if isinstance(c, list) and c:
        ultimo = c[-1]
        if isinstance(ultimo, dict):
            return str(ultimo.get("content") or "")
        return str(ultimo)
    return ""


def vereditos_do_batch(
    tids: list[str],
    patches: list[str],
    cache: CacheVereditos,
    julgar,
    workers: int = 2,
) -> dict[str, dict]:
    """Julga em pool os patches ausentes do cache, com DEDUP por chave (patch
    idêntico no mesmo batch julga UMA vez — evita contenção no venv do juiz),
    grava cada veredito no cache e salva ao fim. Devolve {chave: veredito}
    só das chaves presentes; patch vazio não entra."""
    chaves = {
        i: chave_cache(t, p) for i, (t, p) in enumerate(zip(tids, patches)) if p.strip()
    }
    faltando: dict[str, int] = {}
    for i, k in chaves.items():
        if cache.get(k) is None:
            faltando.setdefault(k, i)  # 1º índice de cada chave nova
    if faltando:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            fut_para_k = {
                pool.submit(julgar, tids[i], patches[i]): k for k, i in faltando.items()
            }
            for fut, k in fut_para_k.items():
                try:
                    cache.set(k, fut.result())
                except Exception as exc:
                    # qualquer crash do juiz vira veredito de erro — a amostra
                    # sai com reward 0.0 e o treino NUNCA derruba por infra
                    cache.set(k, {"erro": f"excecao no juiz: {exc.__class__.__name__}: {exc}"[:200]})
        cache.salvar()  # a sessão pode cair a qualquer momento
    return {k: v for k in set(chaves.values()) if (v := cache.get(k)) is not None}


def chave_cache(task_id: str, patch: str) -> str:
    return hashlib.sha256(f"{task_id}\x00{patch}".encode("utf-8")).hexdigest()


class CacheVereditos:
    """Cache de vereditos do juiz em JSON (sobrevive a restart da sessão).

    Atômico no salvar (tmp + rename); arquivo ausente ou corrompido vira
    cache vazio, sem exceção — treino nunca morre por cache ruim.
    """

    def __init__(self, caminho: Path):
        self.caminho = Path(caminho)
        self._dados: dict = {}
        self.carregar()  # carrega na construção: sem risco de sobrescrever esquecido

    def carregar(self) -> None:
        self._dados = {}
        try:
            bruto = json.loads(self.caminho.read_text())
            if isinstance(bruto, dict):
                self._dados = bruto
        except (OSError, ValueError):
            pass

    def get(self, chave: str) -> dict | None:
        v = self._dados.get(chave)
        return v if isinstance(v, dict) else None

    def set(self, chave: str, veredito: dict) -> None:
        self._dados[chave] = veredito

    def __len__(self):
        return len(self._dados)

    def salvar(self) -> None:
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.caminho.with_suffix(self.caminho.suffix + ".tmp")
        tmp.write_text(json.dumps(self._dados, ensure_ascii=False))
        tmp.replace(self.caminho)


def filtrar_com_snapshot(registros: list[dict]) -> tuple[list[dict], int]:
    """Mantém só registros julgáveis: o juiz extrai snapshots/<id>.tgz e
    tarfile.open em arquivo ausente levanta FileNotFoundError — que NINGUÉM
    captura (verificar -> vereditos_do_batch -> reward_func): o treino inteiro
    crasha no 1º prompt sem snapshot. Nos dados reais só 19/129 têm snapshot.
    Registros sem o campo tem_snapshot (bundle do smoke) passam.
    Devolve (mantidos, descartados)."""
    mantidos = [r for r in registros if r.get("tem_snapshot", True)]
    return mantidos, len(registros) - len(mantidos)


def batch_plan(rollouts: int, micro: int) -> tuple[int, int]:
    """(per_device_train_batch_size, gradient_accumulation_steps) tal que o
    produto == rollouts (o GRPOTrainer exige num_generations dividindo o batch
    efetivo). micro maior que rollouts é capado; micro que não divide rollouts
    ajusta para BAIXO até dividir."""
    if rollouts < 1:
        raise ValueError("rollouts >= 1")
    micro = max(1, min(micro, rollouts))
    while rollouts % micro:
        micro -= 1
    return micro, rollouts // micro


def selecionar_precisao(bf16_suportado: bool) -> dict:
    """T4 (Colab grátis) não tem bf16 → fp16; L4/A100 → bf16."""
    return {"bf16": bool(bf16_suportado), "fp16": not bf16_suportado}


def tem_bf16_real(capability) -> bool:
    """`torch.cuda.is_bf16_supported()` MENTE na T4 (devolve True por emulação
    CUDA 11+), mas o hardware Turing não executa gemm bf16->fp32. O teste
    honesto é a capability da GPU: Ampere (8.0) ou mais novo."""
    if not capability:
        return False
    return tuple(capability) >= (8, 0)


def dtype_modelo(bf16_suportado: bool) -> str:
    """dtype de carregamento do modelo. Em GPU sem bf16 (T4, cc 7.5) o modelo
    vai INTEIRO para float16 — incluindo o lm_head, senão o kernel de log-prob
    do trl 1.18 (bf16->fp32) quebra em Turing. Com bf16 (L4/A100, cc 8+), usa o
    dtype nativo do checkpoint."""
    return "auto" if bf16_suportado else "float16"


MARCA_OUT_DTYPE = "out_dtype=torch.float32"
LINHA_V1 = "torch.addmm(acc, a, b, out=acc)"
LINHA_TURING = "return acc + (a @ b)"


def patchar_kernel_turing(caminho, bf16_suportado: bool) -> bool:
    """Converte o addmm do kernel de log-prob do trl 1.x (chunked_logprob.py)
    para a variante Turing: produto em meia precisão somado ao acumulador
    fp32 — a forma `out_dtype=fp32` só existe em Ampere+. Lida com os DOIS
    estados que o arquivo pode ter na VM (original e patch v1 antigo). Patch
    NO ARQUIVO, antes de importar trl. Idempotente. True se mexeu.
    """
    caminho = Path(caminho)
    if bf16_suportado or not caminho.exists():
        return False
    linhas = caminho.read_text().splitlines()
    mudou = False
    for i, linha in enumerate(linhas):
        if LINHA_TURING in linha:
            continue
        if MARCA_OUT_DTYPE in linha:
            linhas[i] = linha.replace("torch.addmm(acc, a, b, out_dtype=torch.float32, out=acc)", LINHA_TURING)
            mudou = True
        elif LINHA_V1 in linha:
            linhas[i] = linha.replace(LINHA_V1, LINHA_TURING)
            mudou = True
    if mudou:
        caminho.write_text("\n".join(linhas) + "\n")
    return mudou


def aplicar_patch_turing(modulo, bf16_suportado: bool, torch_mod) -> bool:
    """Substitui _addmm_fp32 do trl.kernels.chunked_logprob por uma variante
    sem out_dtype=fp32 quando a GPU não tem bf16 nativo (T4, cc 7.5) — o
    addmm bf16->fp32 só existe em Ampere+; sem o out_dtype, acumula em bf16
    (precisão menor, mecânica igual). Devolve True se o patch foi aplicado."""
    if bf16_suportado:
        return False

    def _addmm_turing(acc, a, b):
        return torch_mod.addmm(acc, a, b, out=acc)

    modulo._addmm_fp32 = _addmm_turing
    return True


def escolher_tarefas_smoke(
    linhas_rollouts: list[dict], linhas_tasks: list[dict], n: int
) -> list[str]:
    """Escolhe as tarefas do smoke: reward == 1.0 → repo mais comum entre elas
    (desempate alfabético) → precisa tem_snapshot → patch_bytes crescente → n.
    Espera rollouts de UMA variante só (arquivo rollouts_<run>_<variante>.jsonl).
    """
    boas = [r for r in linhas_rollouts if r.get("reward") == 1.0]
    if not boas or n <= 0:
        return []
    por_id = {t["instance_id"]: t for t in linhas_tasks}
    contagem = Counter(r.get("repo") or "?" for r in boas)
    repo = sorted(contagem.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    candidatos = [
        r
        for r in boas
        if (r.get("repo") or "?") == repo
        and (por_id.get(r["task_id"]) or {}).get("tem_snapshot", True)
    ]
    candidatos.sort(key=lambda r: (r.get("patch_bytes") or 0, r["task_id"]))
    return [r["task_id"] for r in candidatos[:n]]
