"""The loop and both API clients, against a fake API on localhost. No model and no network."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PLAN = {"format_version": "1.2", "resource_changes": [{
    "address": "aws_sqs_queue.jobs", "type": "aws_sqs_queue", "name": "jobs", "mode": "managed",
    "provider_name": "registry.terraform.io/hashicorp/aws",
    "change": {"actions": ["update"], "before": {"delay_seconds": 0}, "after": {"delay_seconds": 5}}}]}
CALLS = [("get_changes", {}), ("read_file", {"path": "app/main.py"}),
         ("read_file", {"path": "../secret.txt"}), ("read_file", {"path": "app/.env"}),
         ("search_code", {"text": "QUEUE"}), ("submit_finding", {"change": "x"})]


def anthropic_reply(calls):
    content = [{"type": "tool_use", "id": f"call{i}", "name": name, "input": arguments}
               for i, (name, arguments) in enumerate(calls)] or [{"type": "text", "text": "Verdict: SAFE"}]
    return {"id": "msg", "type": "message", "role": "assistant", "model": "fake", "content": content,
            "stop_reason": "tool_use" if calls else "end_turn", "usage": {"input_tokens": 1, "output_tokens": 1}}


def openai_reply(calls):
    message = {"role": "assistant", "content": None if calls else "Verdict: SAFE"}
    if calls:
        message["tool_calls"] = [{"id": f"call{i}", "type": "function",
                                  "function": {"name": name, "arguments": json.dumps(arguments)}}
                                 for i, (name, arguments) in enumerate(calls)]
    return {"id": "chat", "object": "chat.completion", "created": 0, "model": "fake",
            "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if calls else "stop"}]}


class Loop(unittest.TestCase):
    def run_agent(self, provider, reply, turns, model="fake"):
        """Run agent.py against a server that answers with turns, one per request."""
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                body = json.dumps(reply(turns[min(len(requests), len(turns)) - 1])).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "plans").mkdir()
            (folder / "plans" / "jobs.json").write_text(json.dumps(PLAN))
            (folder / "github" / "app").mkdir(parents=True)
            (folder / "github" / "app" / "main.py").write_text("QUEUE = 'jobs'\n")
            (folder / "github" / "app" / ".env").write_text("PASSWORD=hunter2\n")
            (folder / "secret.txt").write_text("hunter2\n")
            environment = {"PATH": os.environ["PATH"], "ANTHROPIC_BASE_URL": url, "ANTHROPIC_API_KEY": "test",
                           "OPENAI_BASE_URL": url + "/v1", "OPENAI_API_KEY": "test",
                           "PYTHONDONTWRITEBYTECODE": "1"}
            done = subprocess.run(
                [sys.executable, str(ROOT / "reviewer" / "agent.py"), "--plans", str(folder / "plans"),
                 "--repos", str(folder / "github"), "--provider", provider, "--model", model],
                env=environment, capture_output=True, text=True, timeout=60)
        return done, requests

    def check(self, done, requests, results):
        self.assertEqual(done.returncode, 0, done.stderr)
        # The model wrote "Verdict: SAFE" without proof; the code's verdict is the one printed.
        self.assertTrue(done.stdout.startswith("Verdict: CANNOT TELL"), done.stdout)
        self.assertEqual(len(requests), 2)
        self.assertIn("aws_sqs_queue.jobs", results[0])
        self.assertIn("1: QUEUE = 'jobs'", results[1])
        self.assertIn("no such readable file", results[2])
        self.assertIn("no such readable file", results[3])
        self.assertIn("app/main.py:1", results[4])
        self.assertIn("validation error", results[5])
        self.assertNotIn("hunter2", json.dumps(requests))
        # One line per call on stderr: the arguments, never what a file contains.
        lines = [line for line in done.stderr.splitlines() if line.startswith("tool ")]
        self.assertEqual([line.split()[1] for line in lines], [name for name, _ in CALLS])
        self.assertTrue(lines[1].endswith('{"path": "app/main.py"} -> ok'), lines[1])
        self.assertRegex(lines[5], "-> failed: .*validation error")
        self.assertNotIn("QUEUE = ", done.stderr)

    def test_anthropic(self):
        done, requests = self.run_agent("anthropic", anthropic_reply, [CALLS, []])
        sent = requests[-1]["messages"][-1]["content"] if len(requests) > 1 else []
        self.check(done, requests, [block["content"] for block in sent])

    def test_current_claude_model_gets_the_extra_settings(self):
        done, requests = self.run_agent("anthropic", anthropic_reply, [CALLS, []], "claude-opus-5-5")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(requests[0]["fallbacks"], "default")
        self.assertEqual(requests[0]["output_config"], {"effort": "high"})

    def test_openai(self):
        done, requests = self.run_agent("openai", openai_reply, [CALLS, []])
        sent = requests[-1]["messages"] if requests else []
        self.check(done, requests, [m["content"] for m in sent if m["role"] == "tool"])

    def test_model_without_tools_is_an_error(self):
        done, _ = self.run_agent("openai", openai_reply, [[]])
        self.assertEqual(done.returncode, 2)
        self.assertIn("called no tool", done.stderr)
        self.assertEqual(done.stdout, "")


class LogCall(unittest.TestCase):
    def test_a_rejected_call_says_why_on_one_line(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "reviewer"))
        import agent
        with contextlib.redirect_stderr(io.StringIO()) as log:
            agent.log_call("submit_finding", {}, "rejected: fix names a_b;\nreason is missing", False)
        self.assertEqual(log.getvalue(), "tool submit_finding {} -> rejected: fix names a_b; reason is missing\n")

if __name__ == "__main__":
    unittest.main()
