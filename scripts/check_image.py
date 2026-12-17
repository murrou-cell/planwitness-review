#!/usr/bin/env python3
"""Build the image and run one review in it. A fake API replays the saved answers, so no model is needed.

  scripts/check_image.py        needs Docker on Linux, the out/ test plans and internet for the docs
"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMAGE = "planwitness:dev"
CASE = "02-db-encryption"


def main():
    subprocess.run(["docker", "build", "-q", "-t", IMAGE, str(ROOT)], check=True)
    sys.path.insert(0, str(ROOT / "scripts"))
    import fake_ai
    import score

    server = fake_ai.start(ROOT / "examples" / f"{CASE}-findings.json")
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        score.prepare(CASE, folder, False)
        done = subprocess.run(
            ["docker", "run", "--rm", "--network", "host", "--read-only", "--tmpfs", "/tmp",
             "-v", f"{folder}:/work:ro", "-e", "ANTHROPIC_API_KEY=fake",
             "-e", f"ANTHROPIC_BASE_URL=http://127.0.0.1:{server.server_port}", IMAGE,
             "planwitness-review", "--repos", "/work/github", "--plans", "/work/plans", "--before", "/work/before",
             "--deploy", "shop-deploy", "--docs-site", "docs.aws.amazon.com"],
            capture_output=True, text=True, timeout=300)
    server.shutdown()
    print(done.stdout)
    # Exit 1 and this first line: the review ran in the image and the proof passed the code's checks.
    if done.returncode != 1 or not done.stdout.startswith("Verdict: NOT SAFE"):
        sys.exit(f"image check failed, exit {done.returncode}\n{done.stderr}")
    if "tool submit_finding " not in done.stderr:
        sys.exit(f"image check failed: the log does not show the tool calls\n{done.stderr}")
    print("image check passed")


if __name__ == "__main__":
    main()
