#!/usr/bin/env python3
"""Treino GRPO com DoRA sobre o base QAT da competicao (experimento 07, fase F3).

DEVE rodar numa maquina com GPU (RunPad/Kaggle), NAO no Mac. Requer:
  pip install trl peft transformers datasets torch   (versoes em docs/DECISOES.md)

Recompensa: reward_de_veredito (src/reward.py) — o juiz verificar_patch roda
DENTRO do treino (1 chamada por rollout). Custa ~1-2 min/rollout: planejar
batch x epocas com esse custo em mente (docs/DECISOES.md tem a conta).

Guarda: exige --aceito para iniciar (treino e caro e irreversivel em quota).

Uso (exemplo RunPod, 1x L4 24GB, QLoRA/DoRA 4-bit):
  python3 scripts/treinar_grpo.py \
    --modelo google/gemma-4-31b-it-qat-w4a16-ct \
    --dados experimentos/07_rlvr/dados/tarefas_prompts.jsonl \
    --saida experimentos/07_rlvr/adapters/lora_v7_run1 \
    --rank 16 --passos 150 --aceito
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "experimentos" / "07_rlvr" / "src"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modelo", default="google/gemma-4-31b-it-qat-w4a16-ct")
    parser.add_argument("--dados", default=str(RAIZ / "experimentos/07_rlvr/dados/tarefas_prompts.jsonl"))
    parser.add_argument("--saida", default=str(RAIZ / "experimentos/07_rlvr/adapters/lora_v7_run1"))
    parser.add_argument("--rank", type=int, default=16, help="rank do DoRA (8-16 por docs/DECISOES.md)")
    parser.add_argument("--alfa", type=int, default=16)
    parser.add_argument("--rollouts", type=int, default=8, help="rollouts por prompt (G do GRPO)")
    parser.add_argument("--passos", type=int, default=150)
    parser.add_argument("--lr", type=float, default=1e-5)
    parser.add_argument("--4bit", dest="quant4", action="store_true", help="QLoRA (base em 4-bit, -69%% VRAM)")
    parser.add_argument("--aceito", action="store_true", help="confirma: quero gastar GPU de verdade")
    args = parser.parse_args()

    if not args.aceito:
        sys.exit("GUARDA: treino e caro. Releia os custos em docs/DECISOES.md e rode de novo com --aceito.")

    try:
        import torch
        from datasets import Dataset
        from peft import LoraConfig
        from trl import GRPOConfig, GRPOTrainer
    except ImportError as e:
        sys.exit(f"dependencia ausente ({e}); veja docs/DECISOES.md § ambiente")

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "experimentos" / "comum" / "src"))
    sys.path.insert(0, str(RAIZ / "experimentos" / "07_rlvr" / "src"))
    from reward import reward_de_veredito, veredito_de_patch  # noqa: E402

    # ---- dataset: prompt por linha ----
    registros = [json.loads(l) for l in Path(args.dados).read_text().splitlines()]
    dataset = Dataset.from_list([{"prompt": r["prompt"], "task_id": r["task_id"]} for r in registros])

    # ---- reward: o juiz, com caminho do snapshot resolvido por task_id ----
    testes = RAIZ / "data-tests"

    def reward_func(prompts=None, completions=None, task_id=None, **_):
        rewards = []
        for tid, completion in zip(task_id, completions):
            patch = extrair_patch(completion)
            if not patch.strip():
                rewards.append(0.0)
                continue
            test_patch = _test_patch_de(tid)
            veredito = veredito_de_patch(testes / "snapshots" / f"{tid}.tgz", test_patch, patch)
            nota = reward_de_veredito(veredito, patch_bytes=len(patch))
            rewards.append(0.0 if nota is None else nota)
        return rewards

    # extrai o diff do texto final do agente (imita o submit_patch: git diff HEAD)
    def extrair_patch(texto: str) -> str:
        import re
        m = re.search(r"(diff --git.*?)(?:\n\n|$)", texto, flags=re.S)
        return m.group(1) if m else ""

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

    # ---- configuracao DoRA (paper ICML 2026: DoRA > LoRA sob RLVR) ----
    peft_config = LoraConfig(
        r=args.rank,
        lora_alpha=args.alfa,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        use_dora=True,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )

    config = GRPOConfig(
        output_dir=str(Path(args.saida) / "checkpoint"),
        num_generations=args.rollouts,
        max_steps=args.passos,
        learning_rate=args.lr,
        per_device_train_batch_size=max(2, args.rollouts // 2),
        gradient_checkpointing=True,
        bf16=True,
        logging_steps=5,
        save_steps=25,
        report_to=[],
    )

    trainer = GRPOTrainer(
        model=args.modelo,
        reward_funcs=[reward_func],
        args=config,
        train_dataset=dataset,
        peft_config=peft_config,
    )
    trainer.train()
    trainer.save_model(str(Path(args.saida) / "adapter_final"))
    print(f"adapter salvo em {args.saida}/adapter_final — empacote com scripts/empacotar_adapter.py")


if __name__ == "__main__":
    main()
