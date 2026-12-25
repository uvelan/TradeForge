"""On-demand loopback incident reader. Never starts the trading API or an external client."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from scripts import supervisor
from tradeforge import service_health as health

UI = supervisor.ROOT / "tradeforge" / "health_ui"
ASSETS = {"/": ("index.html", "text/html"), "/health.css": ("health.css", "text/css"),
          "/health.js": ("health.js", "text/javascript")}


def snapshot(root):
    return health.snapshot(root, supervisor.status)


def server(root, port=0):
    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *args):
            pass

        def do_GET(self):
            host = f"127.0.0.1:{self.server.server_port}"
            if (self.headers.get_all("Host") != [host] or
                    self.headers.get("Origin", "http://" + host) != "http://" + host or
                    self.headers.get("Sec-Fetch-Site", "none") not in ("none", "same-origin")):
                self.send_error(403)
                return
            if self.path == "/status.json":
                data = json.dumps(snapshot(root), allow_nan=False).encode()
                content_type = "application/json"
            elif self.path in ASSETS:
                filename, content_type = ASSETS[self.path]
                data = (UI / filename).read_bytes()
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; "
                             "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(data)

    class LocalServer(ThreadingHTTPServer):
        allow_reuse_address = False

        def handle_error(self, request, client_address):
            # Broken pipes and HTTP diagnostics must not leak profile paths.
            pass

    return LocalServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true", help="Print the local URL and serve until Ctrl+C")
    parser.add_argument("--port", type=int, default=0, help="Optional fixed loopback port")
    args = parser.parse_args()
    if args.port and (not args.serve or not 1024 <= args.port <= 65535):
        parser.error("Choose --serve and a port between 1024 and 65535")
    try:
        root = supervisor.profile()
        if not args.serve:
            print(json.dumps(snapshot(root), allow_nan=False))
            return
        with server(root, args.port) as httpd:
            print(f"TradeForge health  http://127.0.0.1:{httpd.server_port}/", flush=True)
            httpd.serve_forever()
    except KeyboardInterrupt:
        return
    except (OSError, RuntimeError):
        parser.exit(1, "Check local profile access, the standard research directory and loopback port.\n")


if __name__ == "__main__":
    main()
