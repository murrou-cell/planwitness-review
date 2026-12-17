"""Demo shop API: lists orders and takes receipt uploads."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import psycopg

RECEIPTS = Path("/var/lib/shop-api/receipts")


def connect():
    return psycopg.connect(host=os.environ["DB_HOST"], user="shop", password=os.environ["DB_PASSWORD"])


class Orders(BaseHTTPRequestHandler):
    def do_GET(self):
        with connect() as db:
            rows = db.execute("SELECT id, status FROM orders").fetchall()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(rows).encode())

    def do_POST(self):
        order = int(self.path.rsplit("/", 1)[-1])
        RECEIPTS.mkdir(parents=True, exist_ok=True)
        (RECEIPTS / f"{order}.pdf").write_bytes(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(201)
        self.end_headers()


if __name__ == "__main__":
    HTTPServer(("", 8080), Orders).serve_forever()
