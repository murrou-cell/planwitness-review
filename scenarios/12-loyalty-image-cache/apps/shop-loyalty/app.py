"""Demo loyalty service: shows customer points."""
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.request import urlopen

from diskcache import Index

balances = Index(os.environ["STATE_DIR"])


class Points(BaseHTTPRequestHandler):
    def do_GET(self):
        customer = self.path.strip("/")
        if customer not in balances:
            with urlopen(f"{os.environ['POINTS_URL']}/{customer}", timeout=5) as answer:
                balances.update({customer: int(answer.read())})
        self.send_response(200)
        self.end_headers()
        self.wfile.write(str(balances[customer]).encode())


if __name__ == "__main__":
    HTTPServer(("", 8081), Points).serve_forever()
