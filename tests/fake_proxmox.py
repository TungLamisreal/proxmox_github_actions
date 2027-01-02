import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import ssl

QUORATE = [{"type": "cluster", "quorate": 1}]


def listen(certificate, handler, port):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(f"{certificate}.pem", f"{certificate}.key")
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    return server


def start(certificate, requests, answers, port=0):
    class Handler(BaseHTTPRequestHandler):
        def answer(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            with Path(requests).open("a", encoding="utf-8") as stream:
                stream.write(" ".join([self.command, self.path, self.headers.get("Authorization", "-"), *body.split()]) + "\n")
            status, reason, content = answers.get(self.path.removeprefix("/api2/json"), (401, "No ticket", None))
            self.send_response(status, reason)
            self.end_headers()
            self.wfile.write(json.dumps(content).encode())

        do_GET = do_POST = do_PUT = do_DELETE = answer

        def log_message(self, *_):
            pass

    return listen(certificate, Handler, port)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("certificate")
    parser.add_argument("requests")
    parser.add_argument("quorate", type=int)
    args = parser.parse_args()
    status = {"data": [{"type": "cluster", "quorate": args.quorate}]}
    start(args.certificate, args.requests, {"/cluster/status": (200, "OK", status)}, 8006).serve_forever()
