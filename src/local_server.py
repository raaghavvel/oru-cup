from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

SRC_DIR = str(Path(__file__).resolve().parent)
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from handlers.api import dispatch_request  # noqa: E402
from shared.service import OruCupService  # noqa: E402
from shared.store import InMemoryStore  # noqa: E402


def seed_demo_data(service: OruCupService) -> None:
    """Populate clearly labelled sample residents and posts for local testing."""
    service.login_user({"phone": "+919800000001", "name": "Lakshmi Paati", "flat": "A-102"})
    service.login_user({"phone": "+919800000002", "name": "Karthik", "flat": "B-204"})
    service.login_user({"phone": "+919800000003", "name": "Priya", "flat": "C-301"})

    # Give Karthik a couple more cups so priority ordering is easy to observe
    service.store.adjust_user_cups("+919800000002", 2)

    service.create_post(
        "+919800000001",
        {"type": "request", "item": "Eggs", "quantity": "2", "urgent": False, "notes": "Sample: rainy evening"},
    )
    service.create_post(
        "+919800000003",
        {"type": "request", "item": "Baby milk powder", "quantity": "1 tin", "urgent": True, "notes": "Sample: urgent"},
    )
    service.create_post(
        "+919800000002",
        {"type": "offer", "item": "Sweet Pongal", "quantity": "6 portions", "urgent": False},
    )


def make_handler(service: OruCupService) -> type[BaseHTTPRequestHandler]:
    class OruCupRequestHandler(BaseHTTPRequestHandler):
        def _handle(self) -> None:
            parsed = urlparse(self.path)
            raw_qs = parse_qs(parsed.query)
            query_params = {k: v[0] for k, v in raw_qs.items() if v}
            headers = {k: v for k, v in self.headers.items()}

            content_length = int(self.headers.get("Content-Length", "0") or "0")
            body: dict[str, Any] = {}
            if content_length > 0:
                raw_bytes = self.rfile.read(content_length)
                try:
                    loaded = json.loads(raw_bytes.decode("utf-8"))
                    if not isinstance(loaded, dict):
                        raise ValueError("JSON body must be an object.")
                    body = loaded
                except Exception:
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    self.wfile.write(
                        json.dumps({"error": "validation error", "message": "Invalid JSON body."}).encode("utf-8")
                    )
                    return

            res = dispatch_request(
                method=self.command,
                path=parsed.path,
                query_params=query_params,
                headers=headers,
                body=body,
                service=service,
            )

            self.send_response(res["statusCode"])
            for k, v in res.get("headers", {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(res["body"].encode("utf-8"))

        def do_GET(self) -> None:  # noqa: N802
            self._handle()

        def do_POST(self) -> None:  # noqa: N802
            self._handle()

        def do_OPTIONS(self) -> None:  # noqa: N802
            self._handle()

        def log_message(self, format: str, *args: Any) -> None:
            print(f"[OruCup] {self.address_string()} - {format % args}")

    return OruCupRequestHandler


def run_server(host: str = "127.0.0.1", port: int = 8000, seed: bool = True) -> None:
    store = InMemoryStore()
    service = OruCupService(store)
    if seed:
        seed_demo_data(service)
        print("Loaded demo residents (+919800000001, +919800000002, +919800000003) and sample posts.")

    server = ThreadingHTTPServer((host, port), make_handler(service))
    print(f"Oru Cup local server listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down local server...")
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Oru Cup local dev server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-seed", action="store_true", help="Start with an empty store")
    args = parser.parse_args()
    run_server(host=args.host, port=args.port, seed=not args.no_seed)
