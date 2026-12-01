"""Servidor local com PWA para criar um atalho na tela inicial do Android.

Uso:
    python -m cna_automation.web_trigger --port 8765 --open-device

O celular abre a URL exibida (com token), e o navegador oferece
"Adicionar à tela inicial". Ao tocar no ícone, a automação é disparada.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import struct
import subprocess
import sys
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
TOKEN = secrets.token_urlsafe(18)

_state: dict[str, object] = {
    "process": None,
    "started_at": None,
    "last_exit": None,
    "log": [],
}
_lock = threading.Lock()

HTML = """<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0c488c">
<link rel="manifest" href="/manifest.webmanifest?token=__TOKEN__">
<link rel="icon" href="/icon-192.png?token=__TOKEN__">
<title>CNA Automação</title>
<style>
  *{box-sizing:border-box;font-family:system-ui,-apple-system,sans-serif}
  body{margin:0;min-height:100vh;background:#0c488c;color:#fff;display:flex;
       flex-direction:column;align-items:center;justify-content:center;padding:24px;
       text-align:center}
  h1{font-size:26px;margin:0 0 8px}
  p{opacity:.85;max-width:34ch;line-height:1.5}
  button{border:0;border-radius:999px;padding:20px 42px;font-size:20px;font-weight:700;
         background:#fff;color:#0c488c;box-shadow:0 8px 24px #0003;cursor:pointer}
  button:disabled{opacity:.55}
  pre{margin-top:24px;background:#0004;border-radius:12px;padding:14px;font-size:12px;
      text-align:left;width:100%;max-width:34ch;max-height:30vh;overflow:auto;white-space:pre-wrap}
  .status{margin-top:14px;font-size:14px;opacity:.9}
  small{margin-top:18px;opacity:.65}
</style>
</head>
<body>
  <h1>CNA Automação</h1>
  <p>Toque para rodar as tarefas configuradas em <b>config/cna_example.yaml</b>.</p>
  <button id="run">▶ Rodar automação</button>
  <div class="status" id="status">Pronto.</div>
  <pre id="log">Nenhuma execução ainda.</pre>
  <small>Menu do navegador → “Adicionar à tela inicial” para virar atalho.</small>
<script>
const TOKEN = "__TOKEN__";
const run = document.getElementById('run');
const status = document.getElementById('status');
const log = document.getElementById('log');

async function refresh(){
  const r = await fetch('/api/status?token=' + TOKEN);
  const s = await r.json();
  status.textContent = s.running ? 'Executando…' :
    (s.last_exit === null ? 'Pronto.' : 'Última execução: código ' + s.last_exit);
  log.textContent = (s.log || []).join('\\n') || 'Nenhuma execução ainda.';
  run.disabled = !!s.running;
}
run.onclick = async () => {
  run.disabled = true; status.textContent = 'Iniciando…';
  await fetch('/api/run?token=' + TOKEN, {method:'POST'});
  setTimeout(refresh, 700);
};
setInterval(refresh, 2500);
refresh();
</script>
</body></html>
"""

MANIFEST = {
    "name": "CNA Automação",
    "short_name": "CNA",
    "description": "Atalho para rodar a automação do CNA",
    "start_url": "/?token=__TOKEN__",
    "scope": "/",
    "display": "standalone",
    "background_color": "#0c488c",
    "theme_color": "#0c488c",
    "icons": [
        {"src": "/icon-192.png?token=__TOKEN__", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
        {"src": "/icon-512.png?token=__TOKEN__", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
    ],
}

SW = """const CACHE = 'cna-v1';
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(['/', '/manifest.webmanifest'])));
  self.skipWaiting();
});
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  if (e.request.url.includes('/api/')) return;
  e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});
"""


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def make_icon(size: int) -> bytes:
    """Ícone simples (losango/anel azul) gerado sem dependências externas."""
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        for x in range(size):
            dx, dy = x + 0.5 - size / 2, y + 0.5 - size / 2
            radius = (dx * dx + dy * dy) ** 0.5
            if radius < size * 0.31:
                px = (255, 255, 255, 255)
            elif radius < size * 0.38:
                px = (19, 122, 214, 255)
            else:
                px = (12, 72, 140, 255)
            rows.extend(px)
    header = struct.pack(">2I5B", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + _png_chunk(b"IEND", b"")
    )


def _authorized(handler: BaseHTTPRequestHandler) -> bool:
    query = parse_qs(urlparse(handler.path).query)
    token = (query.get("token") or [""])[0]
    if not token:
        token = handler.headers.get("X-Token", "")
    return secrets.compare_digest(token, TOKEN)


def _reader(proc: subprocess.Popen[str]) -> None:
    assert proc.stdout is not None
    for line in proc.stdout:
        with _lock:
            log = _state["log"]
            assert isinstance(log, list)
            log.append(line.rstrip())
            del log[:-100]
    proc.wait()
    with _lock:
        _state["last_exit"] = proc.returncode
        _state["process"] = None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: object) -> None:
        print("[web] " + (fmt % args))

    def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if not _authorized(self):
            self._send(b"token invalido", "text/plain", 403)
            return
        path = urlparse(self.path).path
        if path == "/":
            self._send(
                HTML.replace("__TOKEN__", TOKEN).encode(), "text/html; charset=utf-8"
            )
        elif path == "/manifest.webmanifest":
            payload = json.loads(json.dumps(MANIFEST).replace("__TOKEN__", TOKEN))
            self._send(
                json.dumps(payload, ensure_ascii=False).encode(),
                "application/manifest+json",
            )
        elif path == "/sw.js":
            self._send(SW.encode(), "application/javascript")
        elif path in {"/icon-192.png", "/icon-512.png"}:
            size = 192 if "192" in path else 512
            self._send(make_icon(size), "image/png")
        elif path == "/api/status":
            with _lock:
                proc = _state["process"]
                payload = {
                    "running": proc is not None and proc.poll() is None,
                    "last_exit": _state["last_exit"],
                    "log": list(_state["log"]),
                }
            self._send(
                json.dumps(payload, ensure_ascii=False).encode(), "application/json"
            )
        else:
            self._send(b"nao encontrado", "text/plain", 404)

    def do_POST(self) -> None:
        if not _authorized(self) or urlparse(self.path).path != "/api/run":
            self._send(b"token invalido", "text/plain", 403)
            return
        with _lock:
            proc = _state["process"]
            if proc is not None and proc.poll() is None:
                self._send(
                    json.dumps({"started": False, "reason": "ja em execucao"}).encode(),
                    "application/json",
                )
                return
            env = os.environ.copy()
            env.setdefault("PYTHONPATH", str(ROOT))
            command = [sys.executable, "-u", "-m", "cna_automation.cli"]
            config = os.environ.get("CNA_CONFIG", "")
            if config:
                command += ["--config", config]
            command += ["run", "--headless"]
            proc = subprocess.Popen(
                command,
                cwd=str(ROOT),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            _state["process"] = proc
            _state["started_at"] = time.time()
            _state["log"] = []
            threading.Thread(target=_reader, args=(proc,), daemon=True).start()
        self._send(json.dumps({"started": True}).encode(), "application/json")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="PWA-atalho para a automação CNA")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument(
        "--open-device",
        action="store_true",
        help="abre a URL no celular via bridge android-device",
    )
    return p


def main() -> int:
    args = build_parser().parse_args()
    url = f"http://127.0.0.1:{args.port}/?token={TOKEN}"
    print(f"Acesse no celular: {url}")
    print("Depois: menu do navegador → Adicionar à tela inicial.")
    if args.open_device:
        script = Path(os.environ["OPENCODE_CONFIG_HOME"]) / "skills/android-device/android_device.py"
        subprocess.run(
            [sys.executable, str(script), "open-url", "--url", url], check=False
        )
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor encerrado.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
