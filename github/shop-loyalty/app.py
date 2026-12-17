"""Demo loyalty service: shows and adds customer points."""
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

from diskcache import Index

balances = Index(os.environ["STATE_DIR"])


class Points(BaseHTTPRequestHandler):
    def do_GET(self):
        customer = self.path.strip("/")
        self.send_response(200)
        self.end_headers()
        self.wfile.write(str(balances.get(customer, 0)).encode())

    def do_POST(self):
        customer = self.path.strip("/")
        added = int(self.rfile.read(int(self.headers["Content-Length"])))
        with balances.transact():
            balances[customer] = balances.get(customer, 0) + added
        self.send_response(204)
        self.end_headers()


if __name__ == "__main__":
    HTTPServer(("", 8081), Points).serve_forever()
