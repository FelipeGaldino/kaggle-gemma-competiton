#!/usr/bin/env python3
"""Treino QLoRA (SFT) do Gemma 4 31B para o agente SWE — roda no Kaggle (GPU).

Entrada: dataset JSONL de trajetorias verificadas (src/trajetorias_para_sft.py)
e/ou exemplos de edicao do patch ouro (src/preparar_dataset_lora.py).
Saida: adapters/main_lora/{adapter_config.json,adapter_model.safetensors}
       (formato aceito pela competicao: rank <= 128, zip < 3 GiB)

Como rodar no Kaggle (notebook com GPU L4/T4 e o dataset do modelo montado):
    !pip install -q -U trl peft bitsandbytes accelerate transformers datasets
    !python lora_treino.py --sft /kaggle/working/sft_trajetorias.jsonl \
        --saida /kaggle/working/adapters/main_lora --rank 64 --epocas 1

Teste rapido local (sem GPU nao treina; valida o carregamento do dataset):
    python lora_treino.py --sft dataset.jsonl --smoke
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

# --------------------------------------------------------------------------- #
# Schema das 5 ferramentas ativas da submissao ADK (sem read_file)
# --------------------------------------------------------------------------- #
FERRAMENTAS = [
    {"type": "function", "function": {
        "name": "run_command",
        "description": "Executa um comando de shell no workspace (offline).",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string"}}, "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "edit_file",
        "description": "Substitui old_string por new_string (ancora exata).",
        "parameters": {"type": "object", "properties": {
            "filepath": {"type": "string"},
            "old_string": {"type": "string"},
            "new_string": {"type": "string"}},
            "required": ["filepath", "old_string", "new_string"]}}},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "Cria ou sobrescreve um arquivo com o conteudo dado.",
        "parameters": {"type": "object", "properties": {
            "filepath": {"type": "string"},
            "content": {"type": "string"}},
            "required": ["filepath", "content"]}}},
    {"type": "function", "function": {
        "name": "get_status",
        "description": "Mostra o status do workspace e o tamanho do patch.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "submit_patch",
        "description": "Submete o patch atual e encerra a tarefa (gratuito).",
        "parameters": {"type": "object", "properties": {}}}},
]


def _tem_config(d: str) -> bool:
    return os.path.exists(os.path.join(d, "config.json"))


def achar_modelo() -> str:
    """Localiza o checkpoint do Gemma 4 nos inputs do Kaggle (ou usa env)."""
    env = os.environ.get("MODELO_GEMMA")
    if env and os.path.isdir(env):
        return env
    padroes = [
        "/kaggle/input/models/google/gemma-4/transformers/*/*",
        "/kaggle/input/models/google/gemma-4/transformers/*",
        "/kaggle/input/**/gemma-4-31b*",
        "/kaggle/input/**/gemma-4*",
    ]
    candidatos = []
    for p in padroes:
        for d in glob.glob(p, recursive=True):
            if not os.path.isdir(d):
                continue
            candidatos.append(d)
            # a montagem pode ser a pasta do modelo (com a versao dentro)
            for sub in glob.glob(os.path.join(d, "*")):
                if os.path.isdir(sub):
                    candidatos.append(sub)
    # so vale diretorio com config.json de verdade
    candidatos = [d for d in candidatos if _tem_config(d)]
    # prefere o QAT nao quantizado com pesos presentes
    def prioridade(d: str) -> tuple:
        nome = d.lower()
        tem_pesos = any(glob.glob(os.path.join(d, "*.safetensors")))
        return (
            0 if tem_pesos else 1,
            0 if "unquantized" in nome else 1,
            0 if "31b" in nome else 1,
            0 if "qat" in nome else 1,
            len(d),
        )
    candidatos.sort(key=prioridade)
    if not candidatos:
        sys.exit("modelo nao encontrado; defina MODELO_GEMMA=/caminho/do/checkpoint")
    return candidatos[0]


def achar_tokenizer(modelo_id: str) -> str:
    """Diretorio com tokenizer.json (o checkpoint QAT pode nao trazer o fast tokenizer)."""
    import glob
    if os.path.exists(os.path.join(modelo_id, "tokenizer.json")):
        return modelo_id
    for p in glob.glob("/kaggle/input/**/tokenizer.json", recursive=True):
        return os.path.dirname(p)
    return modelo_id


def carregar_dataset(caminho: str) -> list[dict]:
    dados = []
    with open(caminho) as f:
        for linha in f:
            if linha.strip():
                dados.append(json.loads(linha))
    return dados


def para_texto(exemplo: dict, tokenizer) -> str:
    """Renderiza a conversa completa com o chat template do modelo + ferramentas."""
    return tokenizer.apply_chat_template(
        exemplo["messages"], tools=FERRAMENTAS, tokenize=False,
        add_generation_prompt=False)


def amostras_assistente(exemplo: dict, tokenizer, max_seq: int = 8192) -> list[dict]:
    """Gera (prompt, completion) por turno do assistente para loss mascarada.

    Metodo do prefixo: renderiza a conversa ate o turno e checa se o render do
    prefixo + generation prompt e prefixo literal do render do turno.
    O prompt e reduzido pela ESQUERDA (mantem o fim, perto da resposta) para o
    par inteiro caber em max_seq sem cortar a completion.
    """
    msgs = exemplo["messages"]
    amostras = []
    for i, m in enumerate(msgs):
        if m.get("role") != "assistant":
            continue
        try:
            completo = tokenizer.apply_chat_template(
                msgs[: i + 1], tools=FERRAMENTAS, tokenize=False,
                add_generation_prompt=False)
            prefixo = tokenizer.apply_chat_template(
                msgs[:i], tools=FERRAMENTAS, tokenize=False,
                add_generation_prompt=True)
        except Exception:
            continue
        if not completo.startswith(prefixo):
            continue
        completion = completo[len(prefixo):]
        if not completion.strip():
            continue
        # orcamento de tokens: completion + reserva
        ids_completion = tokenizer(completion, add_special_tokens=False)["input_ids"]
        sobra = max_seq - len(ids_completion) - 64
        if sobra < 64:
            continue  # completion sozinha nao cabe
        ids_prefixo = tokenizer(prefixo, add_special_tokens=False)["input_ids"]
        if len(ids_prefixo) > sobra:
            ids_prefixo = ids_prefixo[-sobra:]  # corta o inicio, preserva o fim
            prefixo = tokenizer.decode(ids_prefixo, skip_special_tokens=False)
        amostras.append({"prompt": prefixo, "completion": completion})
    return amostras


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sft", required=True, help="JSONL de trajetorias (messages)")
    ap.add_argument("--edicoes", help="JSONL opcional do patch ouro (messages)")
    ap.add_argument("--saida", default="/kaggle/working/adapters/main_lora")
    ap.add_argument("--modelo", default=None)
    ap.add_argument("--rank", type=int, default=64, help="<= 128 (regra da competicao)")
    ap.add_argument("--alpha", type=int, default=128)
    ap.add_argument("--epocas", type=int, default=1)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--max-seq", type=int, default=8192)
    ap.add_argument("--smoke", action="store_true", help="so valida o dataset")
    ap.add_argument("--sem-mascara", action="store_true",
                    help="desliga completion_only_loss (necessario em GPU com compute < 8.0, ex. T4)")
    ap.add_argument("--pular-diagnostico", action="store_true",
                    help="pula o forward manual de diagnostico (evita OOM de logits)")
    args = ap.parse_args()

    if args.rank > 128:
        sys.exit("rank > 128 nao e aceito pela competicao")

    exemplos = carregar_dataset(args.sft)
    if args.edicoes:
        exemplos += carregar_dataset(args.edicoes)
    print(f"exemplos: {len(exemplos)}")
    if not exemplos:
        sys.exit("dataset vazio")

    # estatistica rapida (funciona sem GPU)
    turnos = [sum(1 for m in e["messages"] if m["role"] == "assistant") for e in exemplos]
    tools = sum(len(m.get("tool_calls") or []) for e in exemplos for m in e["messages"])
    print(f"turnos do agente: min={min(turnos)} max={max(turnos)} | tool calls: {tools}")

    if args.smoke:
        # valida o template se o tokenizer estiver disponivel
        try:
            from transformers import AutoTokenizer  # noqa: F401
            modelo = args.modelo or achar_modelo()
            tok = AutoTokenizer.from_pretrained(modelo)
            texto = para_texto(exemplos[0], tok)
            print(f"template ok: {len(texto)} chars; inicio:\n{texto[:400]}")
            amostras = amostras_assistente(exemplos[0], tok)
            print(f"amostras prompt/completion do exemplo 0: {len(amostras)}")
            if amostras:
                print(f"  completion[0] ({len(amostras[0]['completion'])} chars): "
                      f"{amostras[0]['completion'][:200]!r}")
        except Exception as e:  # noqa: BLE001
            print(f"(sem tokenizer para validar template: {e})")
        return

    # ------------------------- treino (exige GPU) ------------------------- #
    import torch
    from datasets import Dataset
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer, Trainer, TrainingArguments

    modelo_id = args.modelo or achar_modelo()
    print(f"modelo base: {modelo_id}")

    tok_dir = achar_tokenizer(modelo_id)
    print(f"tokenizer: {tok_dir}")
    tok = AutoTokenizer.from_pretrained(tok_dir)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    # T4 (compute 7.5) nao suporta bf16; usa fp16. Ampere+ usa bf16.
    cap = torch.cuda.get_device_capability(0) if torch.cuda.is_available() else (0, 0)
    dtype_treino = torch.bfloat16 if cap[0] >= 8 else torch.float16
    print(f"GPU compute {cap} -> dtype {dtype_treino}")

    # quantizacao 4-bit so se bitsandbytes >= 0.46.1 (o wheelhouse nao tem bnb);
    # caso contrario, carrega inteiro em bf16 (o L4 x4 tem 96 GB e aguenta o 31B)
    quant = None
    ja_quantizado = False
    try:
        _cfg = json.load(open(os.path.join(modelo_id, "config.json")))
        ja_quantizado = bool(_cfg.get("quantization_config"))
    except Exception:
        pass
    if ja_quantizado:
        print("modelo ja vem quantizado (compressed-tensors); pulando bitsandbytes")
    try:
        if ja_quantizado:
            raise ImportError("modelo ja quantizado")
        import bitsandbytes as bnb_mod
        from transformers import BitsAndBytesConfig
        _ver = tuple(int(x) for x in re.split(r"[^\d]+", getattr(bnb_mod, "__version__", "0"))[:2])
        if _ver >= (0, 46):
            quant = BitsAndBytesConfig(
                load_in_4bit=True, bnb_4bit_quant_type="nf4",
                bnb_4bit_compute_dtype=dtype_treino, bnb_4bit_use_double_quant=True)
            print("quantizacao: 4-bit nf4 (bitsandbytes", bnb_mod.__version__, ")")
        else:
            print(f"bitsandbytes velho ({getattr(bnb_mod, '__version__', '?')}) -> bf16 integral")
    except ImportError:
        print("bitsandbytes ausente -> pesos completos em", dtype_treino)
    # com mais de 1 GPU (ex.: T4 x2), divide o modelo por igual entre elas
    max_mem = None
    if torch.cuda.device_count() > 1:
        max_mem = {}
        for _i in range(torch.cuda.device_count()):
            _gb = int(torch.cuda.get_device_properties(_i).total_memory / 1e9 * 0.72)
            max_mem[_i] = f"{_gb}GiB"
        max_mem["cpu"] = "40GiB"
        print(f"GPUs: {torch.cuda.device_count()} | max_memory: {max_mem}")
    kwargs_carga = {"quantization_config": quant} if quant is not None else {}
    modelo = AutoModelForCausalLM.from_pretrained(
        modelo_id, device_map="auto",
        max_memory=max_mem, offload_folder="/kaggle/working/offload", low_cpu_mem_usage=True,
        torch_dtype=dtype_treino, **kwargs_carga)
    # congela a base e liga gradient checkpointing (receita classica do QLoRA:
    # enable_input_require_grads vem DEPOIS do get_peft_model, senao os
    # gradientes nao chegam aos parametros treinaveis)
    modelo.gradient_checkpointing_enable()
    for _nome, _param in modelo.named_parameters():
        _param.requires_grad = False

    lora = LoraConfig(
        r=args.rank, lora_alpha=args.alpha, lora_dropout=0.05, bias="none",
        task_type="CAUSAL_LM",
        # o Gemma 4 QAT envolve as projecoes em Gemma4ClippableLinear; o modulo
        # interno `.linear` e Linear4bit (suportado pelo PEFT)
        # so o language model (Linear4bit); evita os wrappers Gemma4ClippableLinear
        # do vision tower, que o PEFT nao consegue envolver
        target_modules=r".*language_model.*\.(q_proj|k_proj|v_proj|o_proj|gate_proj|up_proj|down_proj)$")
    if hasattr(modelo, "config"):
        modelo.config.use_cache = False
    modelo = get_peft_model(modelo, lora)
    modelo.enable_input_require_grads()
    modelo.print_trainable_parameters()

    # dataset tokenizado com labels mascarados no prompt (loss so no assistente)
    exemplos_pc = []
    for e in exemplos:
        exemplos_pc += amostras_assistente(e, tok, max_seq=args.max_seq)
    print(f"amostras prompt/completion: {len(exemplos_pc)}")
    if not exemplos_pc:
        sys.exit("nenhuma amostra valida (template nao casou) — verifique a versao do transformers")

    linhas = []
    for a in exemplos_pc:
        ids_p = tok(a["prompt"], add_special_tokens=False)["input_ids"]
        ids_c = tok(a["completion"], add_special_tokens=False)["input_ids"]
        ids = ids_p + ids_c
        labels = [-100] * len(ids_p) + ids_c
        linhas.append({"input_ids": ids, "labels": labels,
                       "attention_mask": [1] * len(ids)})
    ds = Dataset.from_list(linhas)

    def colar(batch):
        maxlen = max(len(x["input_ids"]) for x in batch)
        pad = tok.pad_token_id or 0
        return {
            "input_ids": torch.tensor(
                [x["input_ids"] + [pad] * (maxlen - len(x["input_ids"])) for x in batch]),
            "labels": torch.tensor(
                [x["labels"] + [-100] * (maxlen - len(x["labels"])) for x in batch]),
            "attention_mask": torch.tensor(
                [x["attention_mask"] + [0] * (maxlen - len(x["attention_mask"])) for x in batch]),
        }

    args_tr = TrainingArguments(
        output_dir=args.saida + "_treino",
        num_train_epochs=args.epocas,
        per_device_train_batch_size=1,
        gradient_accumulation_steps=8,
        gradient_checkpointing=True,
        optim="paged_adamw_8bit",
        learning_rate=args.lr,
        logging_steps=1,
        save_strategy="no",
        fp16=(dtype_treino == torch.float16),
        bf16=(dtype_treino == torch.bfloat16),
        report_to="none",
    )
    trainer = Trainer(model=modelo, args=args_tr, train_dataset=ds,
                      data_collator=colar)

    # ---------------- diagnostico: um passo manual ----------------
    if not args.pular_diagnostico:
        print("=== DIAGNOSTICO ===")
        lote = colar([ds[0]])
        lote = {k: v.to(modelo.device) for k, v in lote.items()}
        saida = modelo(**lote)
        perda = saida.loss
        print(f"loss={perda.item():.4f} | requires_grad={perda.requires_grad}")
        perda.backward()
        com_grad = sum(1 for p in modelo.parameters() if p.grad is not None)
        print(f"parametros com grad apos backward: {com_grad}")
        modelo.zero_grad(set_to_none=True)
        print("=== FIM DO DIAGNOSTICO ===")
    else:
        print("diagnostico pulado")

    trainer.train()
    trainer.save_model(args.saida)
    print(f"adapter salvo em {args.saida}")
    print("lembrete: copie para a submissao com src/ativar_lora.py <pasta>")


if __name__ == "__main__":
    main()
