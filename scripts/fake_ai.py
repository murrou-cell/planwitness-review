#!/usr/bin/env python3
"""A stand-in for the Anthropic API that replays saved findings. It tests the wiring, not any judgment.

  scripts/fake_ai.py findings.json [--port 8099]      then set ANTHROPIC_BASE_URL=http://127.0.0.1:8099
"""
import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def turns(findings):
    """The tool calls of a model that answers with these findings."""
    yield [("get_changes", {})]
    for finding in findings:
        yield [("get_docs", {"change": finding["change"]})]
        # The saved file uses the stored name; the tool's argument is verdict_for_change.
        finding["verdict_for_change"] = finding.pop("verdict")
        yield [("submit_finding", finding)]
    yield []


def server(findings_file, port=0):
    """A server for one review; run it with serve_forever()."""
    replies = turns(json.loads(Path(findings_file).read_text()))

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            calls = next(replies, [])
            content = [{"type": "tool_use", "id": f"call{i}", "name": name, "input": arguments}
                       for i, (name, arguments) in enumerate(calls)] or [{"type": "text", "text": "done"}]
            body = json.dumps({"id": "msg", "type": "message", "role": "assistant", "model": "fake",
                               "content": content, "stop_reason": "tool_use" if calls else "end_turn",
                               "usage": {"input_tokens": 1, "output_tokens": 1}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def start(findings_file):
    """The same server in the background, on a free port."""
    running = server(findings_file)
    threading.Thread(target=running.serve_forever, daemon=True).start()
    return running


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("findings")
    parser.add_argument("--port", type=int, default=8099)
    args = parser.parse_args()
    server(args.findings, args.port).serve_forever()
