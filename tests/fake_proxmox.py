import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import ssl


def start(certificate, requests, port=0):
    class Handler(BaseHTTPRequestHandler):
        def answer(self):
            with Path(requests).open("a", encoding="utf-8") as stream:
                stream.write(f"{self.command} {self.path} {self.headers.get('Authorization', '-')}\n")
            known = self.path in ("/", "/api2/json/nodes")
            self.send_response(200 if known else 401)
            self.end_headers()
            self.wfile.write(b'{"data": []}')

        do_GET = do_POST = do_PUT = do_DELETE = answer

        def log_message(self, *_):
            pass

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(f"{certificate}.pem", f"{certificate}.key")
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("certificate")
    parser.add_argument("requests")
    args = parser.parse_args()
    start(args.certificate, args.requests, 8006).serve_forever()
