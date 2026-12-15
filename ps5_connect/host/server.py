"""Small read-only host service for PS5 Connect's first Home Assistant app."""

from __future__ import annotations

import html
import ipaddress
import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import ddp

VERSION = "0.1.0"
OPTIONS = Path(os.environ.get("PS5_CONNECT_OPTIONS", "/data/options.json"))
CAPABILITIES = {
    "ddp_status": True,
    "ddp_discovery": True,
    "remote_play": False,
    "bluetooth": False,
    "power": False,
}
LOGGER = logging.getLogger("ps5_connect.host")


def configured_ip(path: Path = OPTIONS) -> str | None:
    try:
        options = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    candidate = options.get("console_ip", "")
    try:
        address = ipaddress.IPv4Address(candidate)
    except (ipaddress.AddressValueError, TypeError):
        return None
    if not address.is_private or address.is_loopback or address.is_multicast or address.is_unspecified:
        return None
    return str(address)


def snapshot(path: Path = OPTIONS) -> dict:
    ip = configured_ip(path)
    return {
        "ok": True,
        "version": VERSION,
        "console_ip": ip,
        "console_state": ddp.state(ip) if ip else "not_configured",
        "capabilities": CAPABILITIES,
    }


def page(title: str, content: str) -> bytes:
    return (
        "<!doctype html><html lang=\"es\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{html.escape(title)}</title>"
        "<style>body{font:16px system-ui;margin:auto;max-width:720px;padding:24px;"
        "background:#0a1124;color:#f3f6ff}main{background:#18243d;border:1px solid #32496b;"
        "border-radius:18px;padding:24px}a{color:#9fd0ff}h1{margin-top:0}"
        ".status{font-size:1.4rem;font-weight:700}li{margin:.7rem 0}</style>"
        "</head><body><main><h1>PS5 Connect</h1>"
        f"{content}</main></body></html>"
    ).encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "PS5Connect/0.1"
    sys_version = ""

    def log_message(self, format: str, *args: object) -> None:
        LOGGER.info("%s %s", self.client_address[0], format % args)

    def send_bytes(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if content_type.startswith("text/html"):
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, data: dict, code: int = 200) -> None:
        self.send_bytes(code, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                        "application/json; charset=utf-8")

    def do_GET(self) -> None:
        if getattr(self.server, "ingress", False) and self.client_address[0] not in (
                "172.30.32.2", "127.0.0.1", "::1"):
            self.send_json({"ok": False, "error": "ingress_only"}, 403)
            return
        route = self.path.split("?", 1)[0]
        if route == "/health":
            self.send_json({"ok": True, "service": "ps5_connect_host", "version": VERSION})
        elif route == "/api/state":
            self.send_json(snapshot())
        elif route == "/api/discover":
            self.send_json({"ok": True, "consoles": ddp.discover(), "capabilities": CAPABILITIES})
        elif route in ("/", "/index.html"):
            current = snapshot()
            status = html.escape(current["console_state"])
            ip = html.escape(current["console_ip"] or "sin configurar")
            content = (
                f"<p>Consola: {ip}</p><p class=\"status\">Estado DDP: {status}</p>"
                "<p>Esta versión muestra estado y descubre consolas. "
                "El asistente, encendido y mando Bluetooth siguen en desarrollo.</p>"
                "<p><a href=\"discover\">Buscar consolas en la red local</a></p>"
            )
            self.send_bytes(200, page("PS5 Connect", content), "text/html; charset=utf-8")
        elif route == "/discover":
            consoles = ddp.discover()
            items = "".join(
                f"<li>{html.escape(item['name'] or 'PS5')} — "
                f"{html.escape(item['ip'])} ({html.escape(item['state'])})</li>"
                for item in consoles
            ) or "<li>No se detectó una consola.</li>"
            self.send_bytes(200, page("Consolas", "<h2>Consolas detectadas</h2>"
                                       f"<ul>{items}</ul><a href=\"./\">Volver</a>"),
                            "text/html; charset=utf-8")
        else:
            self.send_json({"ok": False, "error": "not_found"}, 404)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    api_port = int(os.environ.get("PS5_CONNECT_API_PORT", "8724"))
    ingress_port = int(os.environ.get("INGRESS_PORT", "0"))
    api = ThreadingHTTPServer(("127.0.0.1", api_port), Handler)
    api.ingress = False
    if ingress_port:
        ingress = ThreadingHTTPServer(("0.0.0.0", ingress_port), Handler)
        ingress.ingress = True
        threading.Thread(target=api.serve_forever, daemon=True).start()
        LOGGER.info("API on 127.0.0.1:%s; ingress on port %s", api_port, ingress_port)
        ingress.serve_forever(poll_interval=0.5)
    else:
        LOGGER.info("API on 127.0.0.1:%s (no ingress port)", api_port)
        api.serve_forever(poll_interval=0.5)


if __name__ == "__main__":
    main()
