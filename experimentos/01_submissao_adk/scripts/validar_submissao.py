#!/usr/bin/env python3
"""Valida a submissao com o compilador OFICIAL da competicao (harness/).

Roda exatamente o que o scorer roda antes de servir o modelo:
  1. validate_directory()            estrutura, extensoes, tamanho, raiz
  2. validate_single_declared_model() um unico modelo em toda a arvore
  3. compile_submission()             compila a arvore ADK de verdade

Uso: .venv/bin/python experimentos/01_submissao_adk/scripts/validar_submissao.py [pasta]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

# pacotes oficiais extraidos do wheelhouse da competicao
HARNESS = Path(__file__).resolve().parents[3] / "experimentos" / "comum" / "harness"
sys.path.insert(0, str(HARNESS))

from config import SUBMISSION, MODELO

from adk_submission import ModelRegistry, ToolRegistry
from adk_submission.compiler import compile_submission
from adk_submission.discovery import validate_directory


def registrar_modelo() -> ModelRegistry:
    reg = ModelRegistry()
    reg.register(MODELO, f"openai/{MODELO}")
    return reg


def registrar_ferramentas() -> ToolRegistry:
    # stubs com as mesmas assinaturas/nomes das 9 ferramentas oficiais;
    # aqui so validamos a compilacao, nao executamos o agente
    def _stub(*args, **kwargs):
        return ""

    nomes = [
        "run_command", "read_file", "write_file", "edit_file",
        "submit_patch", "get_status",
        "get_code_neighbors", "search_similar_code", "get_code_subgraph",
    ]
    reg = ToolRegistry()
    for n in nomes:
        reg.register(n, _stub)
    return reg


def main() -> None:
    pasta = Path(sys.argv[1]) if len(sys.argv) > 1 else SUBMISSION
    print(f"validando: {pasta}")

    cat = validate_directory(pasta)
    print(f"1. validate_directory OK ({len(cat.yaml_files)} yamls catalogados)")

    from swegemma.models.discovery import validate_single_declared_model
    modelo = validate_single_declared_model(pasta)
    print(f"2. validate_single_declared_model OK ({modelo})")

    agente = compile_submission(
        pasta,
        tool_registry=registrar_ferramentas(),
        model_registry=registrar_modelo(),
    )
    sub = getattr(agente, "sub_agents", [])
    print(f"3. compile_submission OK (agente raiz: {agente.name}, "
          f"sub-agentes: {len(sub)})")
    print("SUBMISSAO VALIDA")


if __name__ == "__main__":
    main()
