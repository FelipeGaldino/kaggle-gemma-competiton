#!/usr/bin/env python3
"""Proxy local compativel com OpenAI na frente do Google AI Studio (Gemma 4).

O harness swegemma (via LiteLLM) envia campos que o endpoint OpenAI-compativel
do AI Studio rejeita com HTTP 400: `chat_template_kwargs` (defaults do scorer)
e `top_k`. Este proxy remove esses campos, injeta a chave real do .env e
encaminha para generativelanguage.googleapis.com, com retry em 429/5xx.
Suporta streaming SSE (o agente ADK usa stream=True).

Uso:
    ./.venv/bin/python experimentos/03_opencode/scripts/proxy_studio.py --porta 8138

Depois aponte o models.yaml para http://localhost:8138/v1 (o avaliar_local.py
faz isso automaticamente).
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experimentos" / "comum" / "src"))
from gemma_api import carregar_env  # noqa: E402

DESTINOS = {
    "studio": "https://generativelanguage.googleapis.com/v1beta",
    "openrouter": "https://openrouter.ai/api/v1",
    "zai": "https://api.z.ai/api/coding/paas/v4",
}
DESTINO = DESTINOS["studio"]
MODELO_REESCRITO = None  # quando o destino exige outro id de modelo
# campos que o AI Studio nao aceita no payload OpenAI-compativel
CAMPOS_REMOVER = {"chat_template_kwargs", "top_k"}
STATUS_RETRY = {429, 500, 502, 503, 504}
MAX_TENTATIVAS = 10

# ------- controle de cota (ligado no studio; desligado no openrouter) ------------
JANELA_S = 60.0
TPM_SEGURO = 13_000     # teto real e 16K; margem para o estimate nao furar
RPM_SEGURO = 6          # teto real e 30; o que manda e o TPM
COTA_LIGADA = True

_lock = threading.Lock()
_janela_inicio = 0.0
_tokens_janela = 0
_pedidos_janela = 0


def _estimar_tokens(payload: bytes | None) -> int:
    """Estimativa grosseira de tokens de entrada pelo tamanho do corpo."""
    if not payload:
        return 50
    return max(50, len(payload) // 4)


def _esperar_janela(estimativa: int) -> None:
    """Bloqueia ate caber na janela atual de cota (serializado). Sem cota, nao espera."""
    global _janela_inicio, _tokens_janela, _pedidos_janela
    if not COTA_LIGADA:
        return
    # payload gigante nao pode travar a janela para sempre: limita a estimativa
    estimativa = min(estimativa, TPM_SEGURO)
    with _lock:
        agora = time.time()
        if agora - _janela_inicio >= JANELA_S:
            _janela_inicio = agora
            _tokens_janela = 0
            _pedidos_janela = 0
        while _tokens_janela + estimativa > TPM_SEGURO or _pedidos_janela + 1 > RPM_SEGURO:
            espera = JANELA_S - (agora - _janela_inicio) + 1.0
            print(f"[proxy] cota da janela cheia ({_tokens_janela} tk, {_pedidos_janela} req); "
                  f"aguardando {espera:.0f}s")
            _lock.release()
            time.sleep(max(espera, 2.0))
            _lock.acquire()
            agora = time.time()
            if agora - _janela_inicio >= JANELA_S:
                _janela_inicio = agora
                _tokens_janela = 0
                _pedidos_janela = 0
        _tokens_janela += estimativa
        _pedidos_janela += 1


def _corrigir_tokens(payload: bytes | None, corpo_resposta: bytes | None) -> None:
    """Apos a resposta, substitui o estimate pelo uso real (quando disponivel)."""
    global _tokens_janela
    try:
        if corpo_resposta and payload:
            d = json.loads(corpo_resposta)
            real = int(d.get("usage", {}).get("total_tokens", 0))
            if real:
                est = _estimar_tokens(payload)
                with _lock:
                    _tokens_janela = max(0, _tokens_janela - est + real)
    except Exception:
        pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    api_key = ""
    upstream = DESTINO

    def log_message(self, fmt, *args):  # log enxuto no stdout
        print(f"[proxy] {args[0] if args else ''} {args[1] if len(args) > 1 else ''}")

    # ------------------------------------------------------------------ #
    def do_GET(self):
        self._encaminhar(stream=False)

    def do_POST(self):
        corpo = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        try:
            dados = json.loads(corpo) if corpo else {}
        except json.JSONDecodeError:
            dados = {}
        stream = bool(dados.get("stream"))
        removidos = []
        for campo in CAMPOS_REMOVER:
            if campo in dados:
                removidos.append(campo)
                dados.pop(campo)
        if MODELO_REESCRITO:
            dados["model"] = MODELO_REESCRITO
        if removidos:
            print(f"[proxy] removidos do payload: {', '.join(removidos)}")
        self._encaminhar(payload=json.dumps(dados).encode(), stream=stream)

    # ------------------------------------------------------------------ #
    def _encaminhar(self, payload: bytes | None = None, stream: bool = False):
        # o cliente fala /v1/... ; o upstream ja inclui /v1beta, entao tira o /v1
        rota = self.path
        if rota.startswith("/v1/"):
            rota = rota[3:]
        url = f"{self.upstream}{rota}"
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"}
        metodo = "POST" if payload is not None else "GET"

        tentativa = 0
        estimativa = _estimar_tokens(payload)
        while True:
            tentativa += 1
            _esperar_janela(estimativa)
            req = urllib.request.Request(url, data=payload, headers=headers, method=metodo)
            try:
                resp = urllib.request.urlopen(req, timeout=300)
                break
            except urllib.error.HTTPError as e:
                corpo_erro = e.read().decode(errors="replace")[:200]
                # stream ja comecado nao tem retry; aqui ainda nao comecou
                if e.code in STATUS_RETRY and tentativa < MAX_TENTATIVAS:
                    espera = min(30.0 * tentativa, 90.0) * (0.5 + random.random())
                    print(f"[proxy] HTTP {e.code} ({corpo_erro[:60]}); retry {tentativa}/{MAX_TENTATIVAS} em {espera:.0f}s")
                    time.sleep(espera)
                    continue
                self._responder_erro(e.code, corpo_erro)
                return
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                if tentativa < MAX_TENTATIVAS:
                    print(f"[proxy] erro de rede ({e}); retry em 5s")
                    time.sleep(5)
                    continue
                self._responder_erro(502, str(e))
                return

        # sucesso: repassar status e corpo
        if not stream:
            corpo_todo = resp.read()
            _corrigir_tokens(payload, corpo_todo)
        self.send_response(resp.status)
        for cab, val in resp.getheaders():
            if cab.lower() in ("content-type",):
                self.send_header(cab, val)
        if stream:
            self.send_header("Transfer-Encoding", "chunked")
        else:
            # sem Content-Length o cliente HTTP/1.1 fica esperando para sempre
            self.send_header("Content-Length", str(len(corpo_todo)))
            self.send_header("Connection", "close")
        self.end_headers()
        try:
            if stream:
                while True:
                    pedaco = resp.read(1024)
                    if not pedaco:
                        break
                    self.wfile.write(f"{len(pedaco):x}\r\n".encode() + pedaco + b"\r\n")
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
            else:
                self.wfile.write(corpo_todo)
                self.close_connection = True
        except (BrokenPipeError, ConnectionResetError):
            pass  # cliente (LiteLLM) cancelou o stream

    def _responder_erro(self, codigo: int, texto: str):
        corpo = json.dumps({"error": {"message": texto, "code": codigo}}).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)


def main() -> None:
    global DESTINO, MODELO_REESCRITO, COTA_LIGADA
    parser = argparse.ArgumentParser(description="Proxy OpenAI -> AI Studio/OpenRouter para o harness")
    parser.add_argument("--porta", type=int, default=8138)
    parser.add_argument("--destino", choices=list(DESTINOS), default="studio",
                        help="studio (cota 16K TPM) ou openrouter (pago por uso, sem cota)")
    args = parser.parse_args()

    env = carregar_env()
    DESTINO = DESTINOS[args.destino]
    if args.destino == "openrouter":
        Handler.api_key = env.get("openrouter") or ""
        MODELO_REESCRITO = "google/gemma-4-31b-it"
        COTA_LIGADA = False
        if not Handler.api_key:
            raise SystemExit("chave openrouter nao encontrada no .env da raiz.")
    elif args.destino == "zai":
        # GLM via API do Z.ai (mesma chave/modelo do placar do swe-kit: glm-5.3-flash)
        import os
        Handler.api_key = env.get("glm") or ""
        MODELO_REESCRITO = os.environ.get("SWE_RUN_ZAI_MODEL", "glm-5.3-flash")
        COTA_LIGADA = False
        if not Handler.api_key:
            raise SystemExit("chave glm nao encontrada no .env da raiz.")
    else:
        Handler.api_key = env.get("key_studio") or ""
        # o opencode manda o apelido "gemma31b"; o AI Studio exige o nome real
        MODELO_REESCRITO = "gemma-4-31b-it"
        if not Handler.api_key:
            raise SystemExit("key_studio nao encontrada no .env da raiz.")

    Handler.upstream = DESTINO
    servidor = ThreadingHTTPServer(("127.0.0.1", args.porta), Handler)
    print(f"[proxy] ouvindo em http://127.0.0.1:{args.porta}/v1 -> {DESTINO}")
    print(f"[proxy] modelo reescrito: {MODELO_REESCRITO} | cota: {'ligada' if COTA_LIGADA else 'desligada'}")
    print(f"[proxy] remove campos: {', '.join(sorted(CAMPOS_REMOVER))}; retry ate {MAX_TENTATIVAS}x")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        servidor.shutdown()


if __name__ == "__main__":
    main()
