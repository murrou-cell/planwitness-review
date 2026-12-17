"""Demo shop API: every request reads from the orders database."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

import boto3
import psycopg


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
        body = self.rfile.read(int(self.headers["Content-Length"]))
        boto3.client("s3").put_object(Bucket="shop-receipts", Key=self.path.strip("/"), Body=body)
        self.send_response(204)
        self.end_headers()


if __name__ == "__main__":
    HTTPServer(("", 8080), Orders).serve_forever()
