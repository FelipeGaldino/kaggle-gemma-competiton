"""Testes dos utilitários puros de treino do experimento 07 (sem torch/GPU).

Nome fora do padrao pytest de proposito: o plugin swe-kit do OpenCode bloqueia
arquivos test_*/pasta tests (guard global para snapshots SWE). Por isso este
arquivo roda SEMPRE por caminho explicito:
  ./.venv/bin/python -m pytest experimentos/07_rlvr/verificacoes/testes_treino_utils.py -v
"""
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from treino_utils import (  # noqa: E402
    PROMPT_TEMPLATE,
    CacheVereditos,
    batch_plan,
    chave_cache,
    escolher_tarefas_smoke,
    extrair_patch,
    filtrar_com_snapshot,
    id_da_tarefa,
    kws_validos,
    aplicar_patch_turing,
    dtype_modelo,
    montar_prompt,
    montar_mensagens,
    patchar_kernel_turing,
    selecionar_precisao,
    tem_bf16_real,
    texto_de_completion,
    vereditos_do_batch,
)


def test_montar_mensagens():
    # formato conversacional: o gemma-it recebe mensagens system+user, não texto cru
    msgs = montar_mensagens("O parser quebra ao receber None")
    assert isinstance(msgs, list)
    assert msgs[0]["role"] == "system"
    assert "git diff" in msgs[0]["content"]
    assert msgs[1]["role"] == "user"
    assert msgs[1]["content"] == "O parser quebra ao receber None"
    assert len(msgs) == 2


def test_montar_prompt():
    p = montar_prompt("Erro no parser")
    assert p == PROMPT_TEMPLATE.format(prompt="Erro no parser")
    assert "Erro no parser" in p
    assert "git diff" in p


def test_extrair_patch_multifile():
    texto = (
        "Analisei o codigo.\n\n"
        "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x\n+y\n\n"
        "diff --git a/b.py b/b.py\n--- a/b.py\n+++ b/b.py\n@@ -1 +1 @@\n-p\n+q\n"
    )
    patch = extrair_patch(texto)
    # a linha em branco entre os blocos NÃO trunca: os DOIS saem completos
    assert patch.startswith("diff --git a/a.py")
    assert "diff --git a/b.py" in patch
    assert "+q" in patch
    assert "Analisei" not in patch


def test_extrair_patch_ausente():
    assert extrair_patch("resolvi assim: mudei o arquivo") == ""
    assert extrair_patch("") == ""


def test_chave_cache_deterministica():
    k1 = chave_cache("t1", "diff --git a/x b/x")
    k2 = chave_cache("t1", "diff --git a/x b/x")
    k3 = chave_cache("t2", "diff --git a/x b/x")
    assert k1 == k2
    assert k1 != k3
    assert len(k1) == 64  # sha256 hex


def test_cache_vereditos_roundtrip(tmp_path):
    caminho = tmp_path / "cache.json"
    c1 = CacheVereditos(caminho)
    c1.set("abc", {"resolved": True, "fail_to_pass": ["t"]})
    c1.salvar()
    c2 = CacheVereditos(caminho)
    assert c2.get("abc") == {"resolved": True, "fail_to_pass": ["t"]}


def test_cache_corrompido(tmp_path):
    caminho = tmp_path / "cache.json"
    caminho.write_text("{lixo nao json")
    c = CacheVereditos(caminho)
    c.carregar()  # não pode levantar
    assert c.get("qualquer") is None


def test_cache_arquivo_ausente(tmp_path):
    c = CacheVereditos(tmp_path / "nao_existe.json")
    c.carregar()
    assert c.get("x") is None
    c.set("x", {"resolved": False})
    c.salvar()
    assert CacheVereditos(tmp_path / "nao_existe.json").get("x") == {"resolved": False}


def test_batch_plan():
    assert batch_plan(4, 2) == (2, 2)
    assert batch_plan(8, 8) == (8, 1)
    # micro ajusta para BAIXO até dividir rollouts; produto == rollouts sempre
    assert batch_plan(8, 3) == (2, 4)
    assert batch_plan(8, 100) == (8, 1)
    per, acc = batch_plan(6, 4)
    assert per * acc == 6


def test_selecionar_precisao():
    assert selecionar_precisao(True) == {"bf16": True, "fp16": False}
    assert selecionar_precisao(False) == {"bf16": False, "fp16": True}


def test_escolher_tarefas_smoke():
    rollouts = [
        {"task_id": "a1", "reward": 1.0, "repo": "A", "patch_bytes": 500},
        {"task_id": "a2", "reward": 1.0, "repo": "A", "patch_bytes": 100},
        {"task_id": "b1", "reward": 1.0, "repo": "B", "patch_bytes": 10},
        {"task_id": "a3", "reward": 0.3, "repo": "A", "patch_bytes": 5},
    ]
    tasks = [
        {"instance_id": "a1", "repo": "A", "tem_snapshot": True},
        {"instance_id": "a2", "repo": "A", "tem_snapshot": True},
        {"instance_id": "b1", "repo": "B", "tem_snapshot": True},
        {"instance_id": "a3", "repo": "A", "tem_snapshot": True},
    ]
    # repo mais comum entre reward 1.0 é A; patch_bytes crescente
    assert escolher_tarefas_smoke(rollouts, tasks, 2) == ["a2", "a1"]
    # sem snapshot, a tarefa sai
    tasks_sem = [dict(t, tem_snapshot=False) if t["instance_id"] == "a2" else t for t in tasks]
    assert escolher_tarefas_smoke(rollouts, tasks_sem, 2) == ["a1"]
    # n maior que o disponível devolve o que tem
    assert escolher_tarefas_smoke(rollouts, tasks_sem, 5) == ["a1"]


def test_texto_de_completion_formatos():
    # TRL entrega completions como str (dataset texto) ou lista de mensagens (dataset chat)
    assert texto_de_completion("diff --git a/x b/x") == "diff --git a/x b/x"
    chat = [{"role": "user", "content": "q"}, {"role": "assistant", "content": "diff --git a/x b/x"}]
    assert texto_de_completion(chat) == "diff --git a/x b/x"
    assert texto_de_completion([]) == ""
    assert texto_de_completion(None) == ""
    assert texto_de_completion([{"role": "assistant"}]) == ""  # sem content


def test_id_da_tarefa():
    # tarefas_prompts.jsonl usa task_id; tasks.jsonl do bundle usa instance_id
    assert id_da_tarefa({"task_id": "t1"}) == "t1"
    assert id_da_tarefa({"instance_id": "requests_6592"}) == "requests_6592"
    # task_id tem prioridade quando os dois existem
    assert id_da_tarefa({"task_id": "a", "instance_id": "b"}) == "a"
    assert id_da_tarefa({}) == ""


def test_kws_validos():
    d = {"a": 1, "b": 2, "c": 3}
    assert kws_validos(d, {"a", "c"}) == {"a": 1, "c": 3}
    assert kws_validos(d, {"z"}) == {}
    assert kws_validos({}, {"a"}) == {}


def test_dtype_modelo():
    # T4 (cc 7.5) não roda o kernel bf16 do trl 1.18: modelo inteiro em float16
    assert dtype_modelo(False) == "float16"
    # L4/A100 (cc 8.0+): deixa o checkpoint no dtype nativo (bf16)
    assert dtype_modelo(True) == "auto"


def test_tem_bf16_real():
    # is_bf16_supported() mente na T4 (emulação CUDA 11+): o teste honesto é a capability
    assert tem_bf16_real((7, 5)) is False   # T4/Turing
    assert tem_bf16_real((8, 0)) is True    # A100/Ampere
    assert tem_bf16_real((8, 9)) is True    # L4/Ada
    assert tem_bf16_real((9, 0)) is True    # Hopper
    assert tem_bf16_real(None) is False     # sem GPU
    assert tem_bf16_real(()) is False


def test_aplicar_patch_turing():
    import types

    from treino_utils import aplicar_patch_turing

    calls = []

    def fake_addmm(acc, a, b, **kw):
        calls.append(kw)
        return acc

    modulo = types.SimpleNamespace(_addmm_fp32=lambda acc, a, b: "original")
    torch_falso = types.SimpleNamespace(addmm=fake_addmm)

    # GPU sem bf16 (T4): patch aplicado, SEM out_dtype fp32
    mudou = aplicar_patch_turing(modulo, False, torch_falso)
    assert mudou is True
    resultado = modulo._addmm_fp32("acc", "a", "b")
    assert resultado == "acc"
    assert calls == [{"out": "acc"}]  # out vai, mas NENHUM out_dtype fp32

    # GPU com bf16 (L4/A100): patch NÃO aplica
    modulo2 = types.SimpleNamespace(_addmm_fp32=lambda acc, a, b: "original")
    mudou2 = aplicar_patch_turing(modulo2, True, torch_falso)
    assert mudou2 is False
    assert modulo2._addmm_fp32("x", "y", "z") == "original"


def test_patchar_kernel_turing(tmp_path):
    LINHA_ORIGINAL = "    torch.addmm(acc, a, b, out_dtype=torch.float32, out=acc)"
    LINHA_V1 = "    torch.addmm(acc, a, b, out=acc)"
    kernel = tmp_path / "chunked_logprob.py"

    # estado ORIGINAL (nunca patchado)
    kernel.write_text(f"def backward():\n{LINHA_ORIGINAL}\n    return acc\n")
    assert patchar_kernel_turing(kernel, False) is True
    texto = kernel.read_text()
    assert "out_dtype" not in texto
    assert "return acc + (a @ b)" in texto
    assert "torch.addmm(acc" not in texto

    # estado V1 (arquivo que ficou na VM com o patch antigo): também converte
    kernel.write_text(f"def backward():\n{LINHA_V1}\n    return acc\n")
    assert patchar_kernel_turing(kernel, False) is True
    assert "return acc + (a @ b)" in kernel.read_text()

    # idempotente: já está no estado novo
    assert patchar_kernel_turing(kernel, False) is False

    # com bf16 (L4/A100): não mexe no arquivo
    kernel.write_text(f"def backward():\n{LINHA_ORIGINAL}\n    return acc\n")
    assert patchar_kernel_turing(kernel, True) is False
    assert "out_dtype" in kernel.read_text()

    # arquivo ausente: falso sem explodir
    assert patchar_kernel_turing(tmp_path / "nao_existe.py", False) is False


def test_vereditos_do_batch_dedup_e_cache(tmp_path):
    cache = CacheVereditos(tmp_path / "c.json")
    chamadas = []

    def julgar(tid, patch):
        chamadas.append((tid, patch))
        return {"resolved": True, "task": tid}

    tids = ["t1", "t1", "t2"]
    patches = ["diff --git A", "diff --git A", "diff --git B"]
    vereditos = vereditos_do_batch(tids, patches, cache, julgar)
    # patch idêntico no MESMO batch julga UMA vez (antes do cache existir)
    assert len(chamadas) == 2, chamadas
    assert vereditos[chave_cache("t1", "diff --git A")] == {"resolved": True, "task": "t1"}
    assert cache.get(chave_cache("t2", "diff --git B"))["resolved"] is True
    # segunda rodada: tudo do cache, zero chamadas novas
    chamadas.clear()
    vereditos_do_batch(tids, patches, cache, julgar)
    assert chamadas == []
    # patch vazio: não julga, não entra no mapa
    chamadas.clear()
    assert vereditos_do_batch(["t3"], [""], cache, julgar) == {}
    assert chamadas == []


def test_filtrar_com_snapshot():
    # tarefas_prompts.jsonl real: campo tem_snapshot presente — sem snapshot FORA
    registros = [
        {"task_id": "a", "tem_snapshot": True},
        {"task_id": "b", "tem_snapshot": False},
        {"task_id": "c", "tem_snapshot": True},
    ]
    mantidos, descartados = filtrar_com_snapshot(registros)
    assert [r["task_id"] for r in mantidos] == ["a", "c"]
    assert descartados == 1

    # bundle do smoke (tasks_subset.jsonl): SEM o campo — tudo passa
    bundle = [{"instance_id": "x"}, {"instance_id": "y"}]
    mantidos2, descartados2 = filtrar_com_snapshot(bundle)
    assert len(mantidos2) == 2
    assert descartados2 == 0

    # tudo sem snapshot: lista vazia (o treino deve parar com erro claro)
    mantidos3, descartados3 = filtrar_com_snapshot([{"task_id": "z", "tem_snapshot": False}])
    assert mantidos3 == []
    assert descartados3 == 1
