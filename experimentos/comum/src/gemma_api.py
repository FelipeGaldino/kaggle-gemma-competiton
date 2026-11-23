#!/usr/bin/env python3
"""Cliente da API do Google AI Studio para o Gemma 4, com retry automatico.

Usa o endpoint COMPATIVEL COM OPENAI do AI Studio (chat/completions), o mesmo
protocolo que o harness swegemma fala via LiteLLM. A chave vem do .env da raiz
(variavel key_studio). Gratuito no free tier; o unico sintoma de congestao e
HTTP 503/429, tratado aqui com backoff exponencial.

Uso em codigo:
    from gemma_api import GemmaAPI
    api = GemmaAPI()
    r = api.chat([{"role": "user", "content": "ola"}])
    print(r["texto"])       # resposta final (sem o pensamento)
    print(r["pensamento"])  # raciocinio do modo thinking, se houver

CLI:
    ./.venv/bin/python experimentos/comum/src/gemma_api.py "sua pergunta"
    ./.venv/bin/python experimentos/comum/src/gemma_api.py --stats "sua pergunta"
"""

from __future__ import annotations

import json
import os
import random
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

def _achar_raiz() -> Path:
    p = Path(__file__).resolve()
    for pai in (p, *p.parents):
        if (pai / "config.py").exists():
            return pai
    raise RuntimeError("raiz do projeto (config.py) nao encontrada")


ROOT = _achar_raiz()
BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
MODELO_PADRAO = "gemma-4-31b-it"

# parametros de amostragem recomendados pelo model card do Gemma 4
TEMPERATURA = 1.0
TOP_P = 0.95

# status que valem retry (congestao / limite de taxa do free tier)
STATUS_RETRY = {429, 500, 502, 503, 504}

_THOUGHT = re.compile(r"<thought>(.*?)</thought>\s*", re.DOTALL)


def carregar_env(caminho: Path | None = None) -> dict[str, str]:
    """Le o .env da raiz e devolve as variaveis (sem sobrescrever as ja exportadas)."""
    caminho = caminho or (ROOT / ".env")
    vals: dict[str, str] = {}
    if not caminho.exists():
        return vals
    for linha in caminho.read_text().splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, _, valor = linha.partition("=")
        valor = valor.strip().strip('"').strip("'")
        vals[chave.strip()] = valor
        os.environ.setdefault(chave.strip(), valor)
    return vals


class GemmaAPI:
    """Cliente minimo do AI Studio com retry, separacao de thinking e uso de tokens."""

    def __init__(
        self,
        api_key: str | None = None,
        modelo: str = MODELO_PADRAO,
        base_url: str = BASE_URL,
        max_tentativas: int = 6,
        espera_base: float = 2.0,
        timeout: int = 180,
    ):
        self.api_key = api_key or carregar_env().get("key_studio") or os.environ.get("key_studio")
        if not self.api_key:
            raise SystemExit("Chave nao encontrada: defina key_studio no .env da raiz.")
        self.modelo = modelo
        self.base_url = base_url.rstrip("/")
        self.max_tentativas = max_tentativas
        self.espera_base = espera_base
        self.timeout = timeout
        # contadores acumulados da sessao
        self.tokens_entrada = 0
        self.tokens_saida = 0
        self.chamadas = 0
        self.retries = 0

    # ------------------------------------------------------------------ #
    def chat(
        self,
        mensagens: list[dict],
        temperatura: float = TEMPERATURA,
        top_p: float = TOP_P,
        max_tokens: int | None = None,
        system: str | None = None,
    ) -> dict:
        """Uma conversa completa. Devolve dict com texto, pensamento, usage e raw."""
        corpo: dict = {"model": self.modelo, "messages": mensagens, "temperature": temperatura, "top_p": top_p}
        if system:
            corpo["messages"] = [{"role": "system", "content": system}, *mensagens]
        if max_tokens:
            corpo["max_tokens"] = max_tokens
        raw = self._post_com_retry(f"{self.base_url}/chat/completions", corpo)
        escolha = raw["choices"][0]["message"]
        conteudo = escolha.get("content") or ""
        pensamento = ""
        m = _THOUGHT.search(conteudo)
        if m:
            pensamento = m.group(1).strip()
            conteudo = _THOUGHT.sub("", conteudo, count=1).strip()
        uso = raw.get("usage", {})
        self.tokens_entrada += uso.get("prompt_tokens", 0)
        self.tokens_saida += uso.get("completion_tokens", 0)
        return {
            "texto": conteudo,
            "pensamento": pensamento,
            "usage": uso,
            "raw": raw,
        }

    def gerar(self, prompt: str, **kwargs) -> dict:
        """Atalho para prompt unico."""
        return self.chat([{"role": "user", "content": prompt}], **kwargs)

    # ------------------------------------------------------------------ #
    def _post_com_retry(self, url: str, corpo: dict) -> dict:
        """POST com backoff exponencial em 429/5xx e erros de rede."""
        payload = json.dumps(corpo).encode()
        ultimo_erro = ""
        for tent in range(1, self.max_tentativas + 1):
            req = urllib.request.Request(
                url,
                data=payload,
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    self.chamadas += 1
                    return json.loads(resp.read().decode())
            except urllib.error.HTTPError as e:
                ultimo_erro = f"HTTP {e.code}: {e.read().decode()[:300]}"
                if e.code not in STATUS_RETRY:
                    raise RuntimeError(f"Falha nao recuperavel na API ({ultimo_erro})") from e
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                ultimo_erro = f"rede: {e}"
            if tent < self.max_tentativas:
                espera = min(self.espera_base * 2 ** (tent - 1), 30.0)
                espera *= 0.5 + random.random()  # jitter para dessincronizar clientes
                self.retries += 1
                print(f"    [gemma_api] tentativa {tent} falhou ({ultimo_erro.splitlines()[0][:80]}); "
                      f"aguardando {espera:.1f}s...")
                time.sleep(espera)
        raise RuntimeError(f"API indisponivel apos {self.max_tentativas} tentativas: {ultimo_erro}")


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Teste rapido do Gemma 4 via AI Studio")
    parser.add_argument("pergunta", help="pergunta para o modelo")
    parser.add_argument("--modelo", default=MODELO_PADRAO)
    parser.add_argument("--stats", action="store_true", help="mostra uso de tokens da sessao")
    args = parser.parse_args()

    api = GemmaAPI(modelo=args.modelo)
    r = api.gerar(args.pergunta)
    if r["pensamento"]:
        print("--- pensamento ---")
        print(r["pensamento"][:500])
        print("--- resposta ---")
    print(r["texto"])
    if args.stats:
        print(f"\n[chamadas={api.chamadas} retries={api.retries} "
              f"tokens entrada={api.tokens_entrada} saida={api.tokens_saida}]")


if __name__ == "__main__":
    main()
