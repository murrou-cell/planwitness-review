#!/usr/bin/env python3
"""Try PlanWitness on your laptop, with no cloud account, bucket, registry or model key.

  scripts/demo.py

It makes the plans of one test change (database encryption) against a local AWS mock, then runs a real review in which
a replay server stands in for the model and returns saved answers. So it shows the whole path: the plans, the
tools, the proof checks and the report, but not the judgment of any model. For that, use your own model:

  scripts/review.py --repos out/02-db-encryption/github --plans out/02-db-encryption/plans \\
      --before out/before --deploy shop-deploy --provider anthropic      (or openai, or the default claude-code)

Needs terraform, python 3 with .venv and requirements.txt, and internet (the Terraform provider and the docs).
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASE = "02-db-encryption"
sys.path.insert(0, str(ROOT / "scripts"))
import fake_ai  # noqa: E402
import review  # noqa: E402
import score  # noqa: E402


def main():
    if not (ROOT / "out" / CASE / "plans").exists():
        print(f"Making the test plans for {CASE} (a few minutes the first time)...", flush=True)
        subprocess.run([sys.executable, str(ROOT / "scripts" / "run.py"), CASE], check=True)
    server = fake_ai.start(ROOT / "examples" / f"{CASE}-findings.json")
    os.environ["ANTHROPIC_API_KEY"] = "replay"
    os.environ["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{server.server_port}"
    try:
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            score.prepare(CASE, folder, False)
            print(review.ask_ai(folder, ["shop-deploy"], score.DOC_SITES, "anthropic", None))
    finally:
        server.shutdown()
    print("\nThis report came from saved answers. It checks the wiring, not a model.")


if __name__ == "__main__":
    main()
