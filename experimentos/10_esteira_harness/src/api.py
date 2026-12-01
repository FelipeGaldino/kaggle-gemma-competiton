#!/usr/bin/env python3
"""API do modelo para a esteira: proxy local em porta LIVRE + pré-voo.

Por que existe (erros de 28/11):
  * o proxy antigo (`proxy_studio.py`) roda em porta FIXA (8143). Dois gates
    abertos juntos se disputaram a porta: uma tarefa em andamento passou a
    falar com o proxy do outro gate e morreu com erro de crédito alheio
    (requests_7505, 15:05).
  * sem pré-voo, o gate das 16:01 gastou ~15 min e 7 tarefas para descobrir
    que o canal estava sem crédito.
  * o harness perde o patch quando a API cai no meio (ver sandbox_fiel).

Este proxy vive numa THREAD do próprio processo da esteira (porta efêmera,
morre junto), registra cada chamada em `api.jsonl` e abre um disjuntor após
3 erros graves (401/402/403: chave, crédito) para não queimar tarefas.

Somente teste local, com a GLM via Z.ai (chave `glm` do `.env` da raiz).
"""

from __future__ import annotations

import json
import random
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

BASE_URL_PADRAO = "https://api.z.ai/api/coding/paas/v4"
MODELO_PADRAO = "glm-5.3-flash"
CAMPOS_REMOVER = ("chat_template_kwargs", "top_k")  # o endpoint recusa estes campos
STATUS_RETRY = {429, 500, 502, 503, 504}
STATUS_GRAVE = {401, 402, 403}


def carregar_env(caminho: Path) -> dict[str, str]:
    """Lê `CHAVE=VALOR` do .env; o ambiente exportado sempre ganha."""
    vals: dict[str, str] = {}
    if not caminho.exists():
        return vals
    for linha in caminho.read_text().splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, _, valor = linha.partition("=")
        chave, valor = chave.strip(), valor.strip().strip('"').strip("'")
        if chave and chave not in vals:
            vals[chave] = valor
    return vals


def chave_glm(env: dict[str, str]) -> str:
    import os

    for nome in ("glm", "GLM_API_KEY", "ZAI_API_KEY"):
        valor = os.environ.get(nome) or env.get(nome)
        if valor:
            return valor
    raise SystemExit("chave da GLM ausente: defina `glm` no .env da raiz do repo.")


def _post(url: str, chave: str, corpo: dict, timeout: int = 300) -> tuple[int, bytes]:
    req = urllib.request.Request(
        url.rstrip("/") + "/chat/completions",
        data=json.dumps(corpo).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {chave}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def preflight(base_url: str, chave: str, modelo: str, max_tokens: int = 16384) -> dict[str, Any]:
    """Uma chamada REAL antes de qualquer tarefa, com o MESMO max_tokens da
    submissão — é assim que um canal sem crédito aparece em segundos."""
    t0 = time.time()
    status, corpo = _post(base_url, chave, {
        "model": modelo, "temperature": 0, "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
    }, timeout=120)
    saida: dict[str, Any] = {"ok": 200 <= status < 300, "status": status,
                             "modelo": modelo, "base_url": base_url,
                             "max_tokens": max_tokens, "segundos": round(time.time() - t0, 1)}
    try:
        dados = json.loads(corpo)
    except ValueError:
        dados = {}
    if saida["ok"]:
        saida["usage"] = dados.get("usage")
    else:
        msg = (dados.get("error") or {}).get("message") if isinstance(dados.get("error"), dict) else None
        saida["erro"] = (msg or corpo.decode(errors="replace"))[:300]
    return saida


class _Manipulador(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    dono: "ProxyAPI" = None  # type: ignore[assignment]

    def log_message(self, fmt: str, *args: Any) -> None:  # sem log no stdout
        pass

    def do_GET(self) -> None:  # /v1/models — alguns clientes perguntam
        corpo = json.dumps({"object": "list", "data": [
            {"id": self.dono.modelo, "object": "model", "owned_by": "esteira"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def do_POST(self) -> None:
        bruto = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))
        try:
            dados = json.loads(bruto) if bruto else {}
        except json.JSONDecodeError:
            dados = {}
        for campo in CAMPOS_REMOVER:
            dados.pop(campo, None)
        dados["model"] = self.dono.modelo
        self.dono.encaminhar(self, json.dumps(dados).encode(), stream=bool(dados.get("stream")))


class ProxyAPI:
    """Proxy OpenAI-compatível em porta efêmera, com log por chamada e disjuntor."""

    def __init__(self, base_url: str, chave: str, modelo: str = MODELO_PADRAO,
                 log: Path | None = None, max_tentativas: int = 6,
                 erros_graves_max: int = 3) -> None:
        self.base_url = base_url.rstrip("/")
        self.chave = chave
        self.modelo = modelo
        self.max_tentativas = max_tentativas
        self.erros_graves_max = erros_graves_max
        self.log = log
        self.porta = 0
        self.base = ""
        self.tarefa_atual = ""
        self.registros: list[dict[str, Any]] = []
        self.erros_graves = 0
        self._lock = threading.Lock()
        self._servidor: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        if log is not None:
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text("")

    # ----------------------------------------------------------- ciclo de vida
    def __enter__(self) -> "ProxyAPI":
        manipulador = type("Manipulador", (_Manipulador,), {"dono": self})
        self._servidor = ThreadingHTTPServer(("127.0.0.1", 0), manipulador)
        self._servidor.daemon_threads = True
        self.porta = self._servidor.server_address[1]
        self.base = f"http://127.0.0.1:{self.porta}/v1"
        self._thread = threading.Thread(target=self._servidor.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        if self._servidor is not None:
            self._servidor.shutdown()
            self._servidor.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)

    @property
    def disjuntor_aberto(self) -> bool:
        return self.erros_graves >= self.erros_graves_max

    # ------------------------------------------------------------------ proxy
    def encaminhar(self, h: BaseHTTPRequestHandler, carga: bytes, stream: bool) -> None:
        t0 = time.time()
        tentativa, espera = 0, 2.0
        while True:
            tentativa += 1
            with self._lock:
                aberto = self.disjuntor_aberto
            if aberto:
                self._responder(h, 402, {"error": {"message": "disjuntor aberto: erros graves consecutivos na API",
                                                   "code": "disjuntor"}})
                return
            req = urllib.request.Request(
                self.base_url + "/chat/completions", data=carga,
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.chave}"},
                method="POST")
            try:
                with urllib.request.urlopen(req, timeout=300) as resp:
                    if stream:
                        self._repassar_stream(h, resp, t0, tentativa)
                    else:
                        corpo = resp.read()
                        self._repassar(h, resp.status, corpo, t0, tentativa)
                    with self._lock:
                        self.erros_graves = 0
                    return
            except urllib.error.HTTPError as exc:
                codigo, corpo = exc.code, exc.read()
                if codigo in STATUS_GRAVE:
                    with self._lock:
                        self.erros_graves += 1
                if codigo in STATUS_RETRY and tentativa < self.max_tentativas:
                    time.sleep(espera * (0.5 + random.random()))
                    espera = min(espera * 2, 30.0)
                    continue
                self._repassar(h, codigo, corpo, t0, tentativa)
                return
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if tentativa < self.max_tentativas:
                    time.sleep(espera * (0.5 + random.random()))
                    espera = min(espera * 2, 30.0)
                    continue
                self._responder(h, 502, {"error": {"message": f"rede: {exc}", "code": 502}}, t0, tentativa)
                return

    def _repassar_stream(self, h: BaseHTTPRequestHandler, resp: Any, t0: float, tentativa: int) -> None:
        """Repassa SSE em chunks e guarda o corpo para achar o `usage` final."""
        acumulado = bytearray()
        h.send_response(resp.status)
        for cab, val in resp.getheaders():
            if cab.lower() == "content-type":
                h.send_header(cab, val)
        h.send_header("Transfer-Encoding", "chunked")
        h.end_headers()
        try:
            while True:
                pedaco = resp.read(1024)
                if not pedaco:
                    break
                acumulado.extend(pedaco)
                h.wfile.write(f"{len(pedaco):x}\r\n".encode() + pedaco + b"\r\n")
                h.wfile.flush()
            h.wfile.write(b"0\r\n\r\n")
        except (BrokenPipeError, ConnectionResetError):
            pass  # o cliente (LiteLLM) cancelou o stream
        self._registrar(resp.status, t0, tentativa, bytes(acumulado))

    def _repassar(self, h: BaseHTTPRequestHandler, status: int, corpo: bytes,
                  t0: float, tentativa: int) -> None:
        h.send_response(status)
        h.send_header("Content-Type", "application/json")
        h.send_header("Content-Length", str(len(corpo)))
        h.end_headers()
        try:
            h.wfile.write(corpo)
        except (BrokenPipeError, ConnectionResetError):
            pass
        self._registrar(status, t0, tentativa, corpo)

    def _responder(self, h: BaseHTTPRequestHandler, codigo: int, carga: dict[str, Any],
                   t0: float | None = None, tentativa: int = 0) -> None:
        self._repassar(h, codigo, json.dumps(carga).encode(), t0 or time.time(), tentativa)

    # ------------------------------------------------------------------- log
    def _registrar(self, status: int, t0: float, tentativa: int, corpo: bytes) -> None:
        uso: dict[str, Any] = {}
        erro = ""
        try:
            if corpo.lstrip().startswith(b"{"):
                dados = json.loads(corpo)
                uso = dados.get("usage") or {}
                if not (200 <= status < 300):
                    err = dados.get("error")
                    erro = (err.get("message") if isinstance(err, dict) else str(err))[:200]
            else:  # SSE: o usage vem no ultimo chunk
                for linha in corpo.splitlines():
                    if linha.startswith(b"data: ") and b'"usage"' in linha:
                        pedaco = json.loads(line[6:] or b"{}")
                        if pedaco.get("usage"):
                            uso = pedaco["usage"]
        except Exception:  # noqa: BLE001 — o log nunca pode derrubar a chamada
            pass
        registro = {"t": round(t0, 3), "tarefa": self.tarefa_atual, "status": status,
                    "latencia_s": round(time.time() - t0, 1), "tentativa": tentativa,
                    "prompt_tokens": uso.get("prompt_tokens"), "completion_tokens": uso.get("completion_tokens"),
                    "erro": erro}
        with self._lock:
            self.registros.append(registro)
            if self.log is not None:
                with self.log.open("a") as arq:
                    arq.write(json.dumps(registro, ensure_ascii=False) + "\n")
