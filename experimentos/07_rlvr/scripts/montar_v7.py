#!/usr/bin/env python3
"""Monta a variante v7 (experimento 07): v6 + NOSSO adapter GRPO (lora_v7_run1).

Estrutura: copia 06_v6/variantes/v6 -> 07_rlvr/variantes/v7, troca o adapter
oficial pelo nosso, entra o adapters/lora_v7_run1/ e empacota o zip com as
mesmas regras de estrutura do 05.

Uso: ./.venv/bin/python experimentos/07_rlvr/scripts/montar_v7.py
Saida: experimentos/comum/artefatos/submission_v7.zip
"""
import json
import shutil
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from config import ARTEFATOS, LIMITE_ZIP  # noqa: E402

EXPERIMENTO = Path(__file__).resolve().parents[1]
V6 = Path(__file__).resolve().parents[3] / "experimentos" / "06_v6" / "variantes" / "v6"
V7 = EXPERIMENTO / "variantes" / "v7"
ADAPTER = EXPERIMENTO / "adapters" / "lora_v7_run1"
EXTENSOES_OK = {".yaml", ".yml", ".md", ".txt", ".py", ".json", ".safetensors"}

BANNER = """# v7 (experimento 07): v6 + adapter GRPO proprio (lora_v7_run1, rank 16).
# Treino RLVR com reward = juiz fail-to-pass (50 passos, 19 tarefas publicas).
# Adapter treinado no base bf16 e servido no QAT — validado pelo gate A/B.
"""


def validar_estrutura(pasta: Path) -> list[str]:
    problemas = []
    raiz_agent = [p.name for p in pasta.glob("*.y*ml")
                  if p.name in ("agent.yaml", "agent.yml",
                                "root_agent.yaml", "root_agent.yml")]
    if len(raiz_agent) != 1:
        problemas.append(f"esperava exatamente 1 config raiz, achei {raiz_agent}")
    total = 0
    for p in pasta.rglob("*"):
        if p.is_file():
            total += p.stat().st_size
            if p.suffix.lower() not in EXTENSOES_OK:
                problemas.append(f"extensao proibida: {p.relative_to(pasta)}")
    if total >= LIMITE_ZIP:
        problemas.append(f"tamanho total {total/1e9:.2f} GB >= 3 GiB")
    return problemas


def main() -> None:
    if not ADAPTER.is_dir():
        sys.exit(f"adapter empacotado nao encontrado: {ADAPTER} ( rode empacotar_adapter.py )")

    # 1. copia a v6 -> v7 (do zero, idempotente)
    if V7.exists():
        shutil.rmtree(V7)
    shutil.copytree(V6, V7)

    # 2. adapters oficiais saem, o nosso entra
    shutil.rmtree(V7 / "adapters" / "main_lora")
    shutil.rmtree(V7 / "adapters" / "tool_lora")
    destino_adapter = V7 / "adapters" / "lora_v7_run1"
    shutil.copytree(ADAPTER, destino_adapter)

    # 3. agent.yaml + sub_agentes: troca os adapters oficiais pelo nosso
    agent = V7 / "agent.yaml"
    texto = agent.read_text()
    if "adapter: main_lora" not in texto:
        sys.exit("agent.yaml da v6 sem 'adapter: main_lora' — estruturou mudou?")
    texto = texto.replace("adapter: main_lora", "adapter: lora_v7_run1")
    agent.write_text(BANNER + texto)
    for sub in (V7 / "sub_agents").glob("*.yaml"):
        sub_texto = sub.read_text()
        if "adapter: tool_lora" in sub_texto:
            sub.write_text(sub_texto.replace("adapter: tool_lora", "adapter: lora_v7_run1"))

    # 4. conferencia da config do adapter dentro da variante
    cfg = json.loads((destino_adapter / "adapter_config.json").read_text())
    assert cfg["use_dora"] is False, "adapter DoRA nao e servivel no vLLM"
    assert isinstance(cfg["target_modules"], list), "target_modules tem que ser lista p/ vLLM"

    # 5. valida estrutura e zipa
    problemas = validar_estrutura(V7)
    if problemas:
        for p in problemas:
            print(f"PROBLEMA: {p}")
        sys.exit(1)
    saida = ARTEFATOS / "submission_v7.zip"
    if saida.exists():
        saida.unlink()
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(V7.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(V7))
    n = len(zipfile.ZipFile(saida).namelist())
    print(f"ok: {saida}")
    print(f"    {n} arquivos | {saida.stat().st_size/1e6:.0f} MB zipado")
    print(f"    adapter: {destino_adapter} (r={cfg['r']}, alpha={cfg['lora_alpha']})")
    print("proximo: validar com o compilador oficial ->")
    print(f"  ./.venv/bin/python experimentos/01_submissao_adk/scripts/validar_submissao.py {V7}")


if __name__ == "__main__":
    main()
