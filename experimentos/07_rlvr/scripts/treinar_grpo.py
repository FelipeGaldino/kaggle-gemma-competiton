#!/usr/bin/env python3
"""Treino GRPO com PEFT sobre o base da competicao (experimento 07, fase F3).

Roda em GPU (Colab L4/T4, RunPod), NAO no Mac. A recompensa e o juiz
(comum/src/verificar_patch.py via reward.py) com CACHE EM DISCO por hash do
patch — patch identico nao re-julga — e julgamento em 2 threads (o juiz e
subprocess; threads bastam). Retomada: re-executar com a mesma --saida
continua do ultimo checkpoint-*.

Layouts suportados (sys.path inclui a pasta do proprio script e ../src):
  repo:   experimentos/07_rlvr/scripts/treinar_grpo.py  (+ ../src)
  bundle: flat no Colab — todos os .py na MESMA pasta do script

Uso (smoke no Colab, T4, 12b):
  python treinar_grpo.py --modelo google/gemma-4-12b-it \
    --dados /content/smoke/tasks_subset.jsonl --testes /content/smoke \
    --saida /content/drive/MyDrive/rlvr_smoke/run1 --passos 20 \
    --rollouts 4 --micro-batch 2 --peft lora --4bit --aceito

Uso (treino real, L4/A100, 31B QAT):
  python treinar_grpo.py --modelo google/gemma-4-31b-it-qat-w4a16-ct \
    --dados tarefas_prompts.jsonl --passos 50 --rollouts 8 --micro-batch 4 \
    --peft lora --4bit --max-completion 2048 --aceito
  # --peft lora e OBRIGATORIO: o serving do Kaggle e vLLM 0.19.1 modificado e
  # o vLLM recusa adapter DoRA ("vLLM does not yet support DoRA") — docs/DECISOES.md D8.
  # use um --saida NOVO: retomar checkpoints do smoke antigo (era reward 0) contamina o treino.
"""
from __future__ import annotations

import argparse
import inspect
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
PROPRIO = Path(__file__).resolve().parent
sys.path.insert(0, str(PROPRIO))
sys.path.insert(0, str(PROPRIO.parent / "src"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modelo", default="google/gemma-4-31b-it-qat-w4a16-ct")
    parser.add_argument("--dados", default=str(RAIZ / "experimentos/07_rlvr/dados/tarefas_prompts.jsonl"))
    parser.add_argument("--saida", default=str(RAIZ / "experimentos/07_rlvr/adapters/lora_v7_run1"))
    parser.add_argument("--testes", default=str(RAIZ / "data-tests"), help="pasta com tasks.jsonl + snapshots/")
    parser.add_argument("--rank", type=int, default=16, help="rank do PEFT (8-16 por docs/DECISOES.md)")
    parser.add_argument("--alfa", type=int, default=16)
    parser.add_argument("--rollouts", type=int, default=4, help="rollouts por prompt (G do GRPO)")
    parser.add_argument("--micro-batch", type=int, default=2, help="batch por passo de GPU (ajustado ate dividir rollouts)")
    parser.add_argument("--passos", type=int, default=150)
    parser.add_argument("--lr", type=float, default=1e-5)
    parser.add_argument("--max-prompt", type=int, default=2048)
    parser.add_argument("--max-completion", type=int, default=1024)
    parser.add_argument("--peft", choices=["dora", "lora"], default="dora", help="DoRA e o alvo (paper ICML 2026); lora e fallback no 4-bit")
    parser.add_argument("--4bit", dest="quant4", action="store_true", help="QLoRA (base em 4-bit NF4)")
    parser.add_argument("--cache", help="cache de vereditos (default: <saida.parent>/cache_vereditos.json)")
    parser.add_argument("--aceito", action="store_true", help="confirma: quero gastar GPU de verdade")
    args = parser.parse_args()

    if not args.aceito:
        sys.exit("GUARDA: treino e caro. Releia os custos em docs/DECISOES.md e rode de novo com --aceito.")

    try:
        import torch
    except ImportError as e:
        sys.exit(f"dependencia ausente ({e}); pip install torch")

    from treino_utils import patchar_kernel_turing, selecionar_precisao, tem_bf16_real  # noqa: E402
    capability = torch.cuda.get_device_capability() if torch.cuda.is_available() else None
    precisao = selecionar_precisao(tem_bf16_real(capability))

    # T4/Turing (cc<8): o kernel de log-prob do trl 1.x usa addmm bf16->fp32,
    # que só existe em Ampere+. Patch NO ARQUIVO (antes de importar trl):
    # sem out_dtype, acumula em bf16 — suportado em Turing.
    import sysconfig

    patchar_kernel_turing(
        Path(sysconfig.get_paths()["purelib"]) / "trl" / "kernels" / "chunked_logprob.py",
        precisao["bf16"],
    )

    try:
        import transformers
        from datasets import Dataset
        from peft import LoraConfig
        from trl import GRPOConfig, GRPOTrainer
    except ImportError as e:
        sys.exit(f"dependencia ausente ({e}); pip install 'trl>=1.16' 'peft>=0.14' bitsandbytes datasets")

    # O check de tie_weights do transformers 5 materializa 2 copias bf16 do
    # embedding (vocab ~262k = 1.31 GiB cada) so para comparar via torch.equal
    # e OOMA na L4 com o 31B QAT (~22GiB em uso na carga). Para o Gemma a
    # igualdade e garantida pelo checkpoint (config tie_word_embeddings=True,
    # uma unica tensor) — pular o check economiza o pico E evita duplicar o
    # embedding na VRAM (lm_head passa a compartilhar storage).
    def _tied_iguais(*_a, **_k):
        return True

    import transformers.distributed.sharding_utils as _shard

    _shard._tied_params_are_equal = _tied_iguais
    import transformers.modeling_utils as _mm

    if hasattr(_mm, "_tied_params_are_equal"):
        _mm._tied_params_are_equal = _tied_iguais

    from reward import reward_de_veredito, veredito_de_patch  # noqa: E402
    from treino_utils import (  # noqa: E402
        CacheVereditos,
        batch_plan,
        chave_cache,
        extrair_patch,
        filtrar_com_snapshot,
        id_da_tarefa,
        kws_validos,
        montar_mensagens,
        selecionar_precisao,
        texto_de_completion,
        vereditos_do_batch,
    )

    testes = Path(args.testes)
    cache = CacheVereditos(Path(args.cache) if args.cache else Path(args.saida).parent / "cache_vereditos.json")

    # ---- dataset: prompt por linha (aceita tarefas_prompts.jsonl e tasks_subset.jsonl) ----
    registros = [json.loads(l) for l in Path(args.dados).read_text().splitlines()]
    registros, sem_snapshot = filtrar_com_snapshot(registros)
    if sem_snapshot:
        print(f"AVISO: {sem_snapshot} registros sem snapshot ficam FORA do treino "
              "(o juiz precisa de snapshots/<id>.tgz; ausente crasharia o treino).")
    if not registros:
        sys.exit("nenhuma tarefa julgável nos dados; gere snapshots antes de treinar")
    dataset = Dataset.from_list([
        {
            "prompt": montar_mensagens(r.get("prompt") or r.get("problem_statement", "")),
            "task_id": id_da_tarefa(r),
        }
        for r in registros
    ])

    _cache_test_patch: dict[str, str] = {}

    def _test_patch_de(task_id: str) -> str:
        if task_id not in _cache_test_patch:
            for linha in (testes / "tasks.jsonl").read_text().splitlines():
                d = json.loads(linha)
                if d["instance_id"] == task_id:
                    _cache_test_patch[task_id] = d.get("test_patch", "")
                    break
            _cache_test_patch.setdefault(task_id, "")
        return _cache_test_patch[task_id]

    def _julgar(tid: str, patch: str) -> dict:
        snap = testes / "snapshots" / f"{tid}.tgz"
        if not snap.exists():
            # erro de infra e não de patch: reward None -> amostra não ensina;
            # sem esta guarda o FileNotFoundError crasharia o treino inteiro
            return {"erro": "snapshot ausente"}
        return veredito_de_patch(snap, _test_patch_de(tid), patch)

    # ---- reward: o juiz, com cache em disco, dedup por patch e 2 threads ----
    def reward_func(prompts=None, completions=None, task_id=None, **_):
        tids = list(task_id)
        patches = [extrair_patch(texto_de_completion(c)) for c in completions]
        vereditos = vereditos_do_batch(tids, patches, cache, _julgar, workers=2)
        rewards = []
        for tid, p in zip(tids, patches):
            if not p.strip():
                rewards.append(0.0)
                continue
            nota = reward_de_veredito(vereditos.get(chave_cache(tid, p)), patch_bytes=len(p),
                                      recompensa_formato=True)
            rewards.append(0.0 if nota is None else nota)
        # diagnostico: cada batch grava as completions e imprime a media — sem
        # isso um treino de reward toda zero passa despercebido (smoke L4 26/11)
        pasta_amostra = Path(args.saida) / "amostras"
        pasta_amostra.mkdir(parents=True, exist_ok=True)
        with (pasta_amostra / "completos.jsonl").open("a") as f:
            for tid, c in zip(tids, completions):
                f.write(json.dumps({"task_id": tid, "texto": texto_de_completion(c)[:1500]},
                                   ensure_ascii=False) + "\n")
        print(f"[reward] n={len(rewards)} media={sum(rewards) / len(rewards):.3f} "
              f"vazios={sum(1 for p in patches if not p.strip())} cache={len(cache)}", flush=True)
        return rewards

    # ---- configuracao PEFT (DoRA por padrao: paper ICML 2026) ----
    # regex restrita ao language_model: os q_proj/k_proj/... da TORRE DE VISAO
    # do Gemma4 vem embrulhados em Gemma4ClippableLinear (nao nn.Linear) e o
    # PEFT recusa — e a visao nao participa da tarefa de qualquer forma
    peft_config = LoraConfig(
        r=args.rank,
        lora_alpha=args.alfa,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        use_dora=(args.peft == "dora"),
        target_modules=r".*language_model.*\.(q_proj|k_proj|v_proj|o_proj|gate_proj|up_proj|down_proj)$",
    )

    micro, accum = batch_plan(args.rollouts, args.micro_batch)
    # transformers >= 5 renomeou torch_dtype -> dtype; e em T4 (sem bf16) o
    # dtype precisa ser OBJETO torch.float16 (string pode ser ignorada)
    chave_dtype = "dtype" if int(transformers.__version__.split(".")[0]) >= 5 else "torch_dtype"
    valor_dtype = "auto" if precisao["bf16"] else torch.float16
    # SEM device_map/accelerate: o hook de descompressao do compressed-tensors
    # (ct_decompress_hook) tenta converter estruturas do accelerate no 1º
    # forward e asserta 'offload.device == meta' — com carga direta (CPU->GPU)
    # nao ha nada a converter. low_cpu_mem_usage evita copia integral em RAM.
    init_kwargs: dict = {chave_dtype: valor_dtype, "low_cpu_mem_usage": True}
    if args.quant4:
        # QLoRA bnb (checkpoint bf16): quantiza na carga direto no GPU. Mapa
        # auto com CAP de VRAM: sem cap, a geracao do 31b (KV de 2 seqs de
        # ~4.6k tokens + transientes de dequant) estoura os 22GB da L4 — o cap
        # forcara o accelerate a offloadar embed (~2.1GB bf16) e o excedente
        # para CPU, deixando headroom para o KV cache.
        total = torch.cuda.get_device_properties(0).total_memory if torch.cuda.is_available() else 0
        init_kwargs["device_map"] = "auto"
        if total:
            init_kwargs["max_memory"] = {0: int(total * 0.72)}
    if args.quant4:
        from transformers import BitsAndBytesConfig

        init_kwargs["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.bfloat16 if precisao["bf16"] else torch.float16,
            # offload de modulo p/ CPU (embed) com bnb: embed fica 32-bit na CPU
            llm_int8_enable_fp32_cpu_offload=True,
        )

    config_kwargs = {
        "output_dir": str(Path(args.saida) / "checkpoint"),
        "num_generations": args.rollouts,
        "per_device_train_batch_size": micro,
        "gradient_accumulation_steps": accum,
        "max_steps": args.passos,
        "learning_rate": args.lr,
        "max_prompt_length": args.max_prompt,
        "max_completion_length": args.max_completion,
        "gradient_checkpointing": True,
        "bf16": precisao["bf16"],
        "fp16": precisao["fp16"] and torch.cuda.is_available(),
        "seed": 42,
        "logging_steps": 5,
        "save_steps": 10,
        "optim": "paged_adamw_8bit",  # estados do otimizador em 8-bit paginados
        "report_to": ["tensorboard"],  # métricas (loss/reward) persistidas no Drive
        "logging_dir": str(Path(args.saida) / "logs"),
        "model_init_kwargs": init_kwargs,
    }
    config = GRPOConfig(**kws_validos(config_kwargs, set(inspect.signature(GRPOConfig.__init__).parameters)))

    # Carrega o modelo AQUI (nao dentro do TRL) para pontar o compressed-tensors:
    # os Linear do language_model no QAT w4a16 NAO tem .weight (peso empacotado,
    # ex.: weight_packed) e o PEFT crasha ao ler metadata do shape. O peft NUNCA
    # le .weight.shape dos nn.Linear (usa in/out_features) — so device/dtype
    # (_get_base_layer_device_and_dtype) e a checagem DTensor. Entao sintetiza
    # um .weight VAZIO no cuda: 0 bytes de VRAM, device/dtype corretos -> os
    # params do LoRA nascem no device certo (fp32) e o forward segue no base
    # empacotado, intacto.
    from transformers import AutoModelForCausalLM

    modelo = AutoModelForCausalLM.from_pretrained(args.modelo, **init_kwargs)
    import re

    padrao_alvo = re.compile(
        r".*language_model.*\.(q_proj|k_proj|v_proj|o_proj|gate_proj|up_proj|down_proj)$")
    n_ponte = 0
    for nome, mod in modelo.named_modules():
        if padrao_alvo.fullmatch(nome) and not hasattr(mod, "weight") and hasattr(mod, "in_features"):
            mod.weight = torch.nn.Parameter(
                torch.empty(0, 0, dtype=torch.float32, device="cuda"),
                requires_grad=False,
            )
            n_ponte += 1
    print(f"ponte compressed-tensors -> PEFT: .weight sintetico em {n_ponte} modulos alvo")
    if torch.cuda.is_available() and not args.quant4:
        modelo.to("cuda")

    trainer = GRPOTrainer(
        model=modelo,
        reward_funcs=[reward_func],
        args=config,
        train_dataset=dataset,
        peft_config=peft_config,
    )

    checkpoints = sorted(
        Path(config.output_dir).glob("checkpoint-*"),
        key=lambda p: int(p.name.rsplit("-", 1)[-1]) if p.name.rsplit("-", 1)[-1].isdigit() else 0,
    )
    trainer.train(resume_from_checkpoint=str(checkpoints[-1]) if checkpoints else None)
    trainer.save_model(str(Path(args.saida) / "adapter_final"))
    print(f"adapter salvo em {args.saida}/adapter_final — empacote com scripts/empacotar_adapter.py")


if __name__ == "__main__":
    main()
